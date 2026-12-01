"""Optional cross-check: the same storage code against moto's S3 emulation.

The rest of the suite uses a small hand-written fake. This file runs the real
boto3 client (request building, error parsing) against moto, to make sure the
fake and the code agree with a fuller S3 implementation. It is skipped when
moto is not installed and never needs AWS.
"""
import json

import pytest

moto = pytest.importorskip("moto")

from conftest import PASSWORD, add_user, make_pdf                    # noqa: E402
from fakes import FakeBedrockRuntime, FakeContext, FakeLambdaClient, http_event   # noqa: E402
from studypartner import storage as keys                             # noqa: E402
from studypartner.auth import AuthService                            # noqa: E402
from studypartner.bedrock import BedrockClient                       # noqa: E402
from studypartner.config import Config                               # noqa: E402
from studypartner.handlers.api import Api                            # noqa: E402
from studypartner.handlers.process import Processor                  # noqa: E402
from studypartner.invoker import LambdaInvoker                       # noqa: E402
from studypartner.repo import S3Repo, empty_metrics                  # noqa: E402
from studypartner.storage import PreconditionFailed, S3Storage       # noqa: E402

BUCKET = "studypartner-data-123456789012"


@pytest.fixture
def storage(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    monkeypatch.delenv("AWS_SESSION_TOKEN", raising=False)
    with moto.mock_aws():
        import boto3

        boto3.client("s3", region_name="us-east-1").create_bucket(Bucket=BUCKET)
        yield S3Storage(BUCKET, "us-east-1")          # the production client configuration


def test_conditional_writes(storage):
    storage.put_json("db/x.json", {"v": 1}, if_none_match=True)
    with pytest.raises(PreconditionFailed):
        storage.put_json("db/x.json", {"v": 2}, if_none_match=True)
    document, etag = storage.get_json("db/x.json")
    assert document == {"v": 1} and etag
    storage.put_json("db/x.json", {"v": 2}, if_match=etag)
    with pytest.raises(PreconditionFailed):
        storage.put_json("db/x.json", {"v": 3}, if_match=etag)
    assert storage.get_json("db/x.json")[0] == {"v": 2}


def test_reads_lists_copies_and_deletes(storage):
    assert storage.get("missing") is None and storage.size("missing") is None and not storage.exists("missing")
    for number in range(1, 4):
        storage.put_json(keys.slide_key("u", "l1", number), {"slide_number": number})
    storage.put_json(keys.lecture_key("u", "l1"), {"lecture_id": "l1"})
    storage.put_json(keys.lecture_key("u", "l2"), {"lecture_id": "l2"})
    storage.put_text(keys.guide_key("u", "l1"), "# Guide ∑")
    assert storage.size(keys.guide_key("u", "l1")) == len("# Guide ∑".encode("utf-8"))
    assert sorted(storage.list_child_names(keys.lectures_prefix("u"))) == ["l1", "l2"]
    assert len(storage.list_keys(keys.slides_prefix("u", "l1"))) == 3
    assert storage.get_json_many([keys.slide_key("u", "l1", 2), "missing"]) == [{"slide_number": 2}, None]
    storage.copy(keys.guide_key("u", "l1"), keys.guide_key("u", "l2"))
    assert storage.get_text(keys.guide_key("u", "l2")) == "# Guide ∑"
    assert storage.delete_prefix(keys.lecture_prefix("u", "l1")) == 5
    assert storage.list_keys(keys.lecture_prefix("u", "l1")) == []
    assert storage.exists(keys.lecture_key("u", "l2"))


def test_repository_round_trip(storage):
    repo = S3Repo(storage, sleep=lambda seconds: None)
    repo.put_lecture({"user_id": "u", "lecture_id": "l", "course_id": "c", "status": "processing",
                      "metrics": empty_metrics("m")})
    repo.add_usage("u", "l", input_tokens=10, output_tokens=5, invocations=1, cost_usd=0.001)
    assert repo.update_lecture("u", "l", {"status": "completed"}, expected_status=("processing",))["status"] == "completed"
    assert repo.update_lecture("u", "l", {"status": "failed"}, expected_status=("processing",)) is None
    assert repo.get_lecture("u", "l")["metrics"]["input_tokens"] == 10
    assert [l["lecture_id"] for l in repo.list_lectures("u")] == ["l"]
    repo.add_daily_spend("2026-01-01", 0.5)
    repo.add_daily_spend("2026-01-01", 0.25)
    assert repo.get_daily_spend("2026-01-01") == pytest.approx(0.75)
    assert repo.create_user({"user_id": "u", "email": "a@example.com", "password_hash": "h"}) is True
    assert repo.create_user({"user_id": "v", "email": "a@example.com", "password_hash": "h"}) is False
    assert repo.get_or_create_secret("one") == "one" and repo.get_or_create_secret("two") == "one"
    assert repo.record_login_failure("a@example.com", 1000, 900) == 1
    repo.clear_login_failures("a@example.com")
    assert repo.get_login_failures("a@example.com") is None


def test_whole_flow_on_moto_s3(storage):
    """Sign in, upload, process and read back, with every S3 call going through boto3."""
    cfg = Config(data_bucket=BUCKET, process_function_name="process")
    repo = S3Repo(storage, sleep=lambda seconds: None)
    api = Api(cfg, storage, repo, AuthService(repo, cfg))
    runtime, lambda_client = FakeBedrockRuntime(), FakeLambdaClient()
    processor = Processor(cfg, storage, repo, BedrockClient(cfg, repo, client=runtime, sleep=lambda s: None),
                          LambdaInvoker("process", client=lambda_client))

    user = add_user(repo, "alice@example.com")
    login = api.handle(http_event("POST", "/auth/login", {"email": "alice@example.com", "password": PASSWORD}))
    token = json.loads(login["body"])["token"]

    def call(method, path, body=None):
        response = api.handle(http_event(method, path, body, token=token))
        return response["statusCode"], json.loads(response["body"]) if response["body"] else None

    status, course = call("POST", "/courses", {"name": "Economics"})
    assert status == 201
    pdf_bytes = make_pdf(["text", "math"])
    status, created = call("POST", "/lectures/upload", {
        "course_id": course["course_id"], "title": "Markets", "filename": "markets.pdf",
        "file_size": len(pdf_bytes)})
    assert status == 201
    lecture_id = created["lecture"]["lecture_id"]
    assert created["upload"]["url"] == f"https://{BUCKET}.s3.us-east-1.amazonaws.com/"
    assert created["upload"]["fields"]["Content-Type"] == "application/pdf"

    key = keys.pdf_key(user["user_id"], lecture_id)
    storage.put(key, pdf_bytes, "application/pdf")
    assert call("GET", f"/lectures/{lecture_id}/status")[1]["status"] == "queued"
    processor.handle({"Records": [{"eventSource": "aws:s3", "eventName": "ObjectCreated:Post",
                                   "s3": {"object": {"key": key}}}]}, FakeContext())
    while lambda_client.pending:
        processor.handle(lambda_client.pending.pop(0), FakeContext())

    status, lecture = call("GET", f"/lectures/{lecture_id}")
    assert lecture["status"] == "completed" and lecture["processed_slides"] == 2
    assert lecture["metrics"]["model_invocations"] == 3
    assert [s["slide_number"] for s in call("GET", f"/lectures/{lecture_id}/slides")[1]["slides"]] == [1, 2]
    assert call("GET", f"/lectures/{lecture_id}/study-guide")[1]["markdown"].startswith("# Study Guide")
    assert call("GET", f"/lectures/{lecture_id}/pdf")[1]["url"].startswith(f"https://{BUCKET}.s3.us-east-1.amazonaws.com/")
    assert call("GET", "/courses")[1]["courses"][0]["lecture_count"] == 1
    assert call("DELETE", f"/courses/{course['course_id']}")[0] == 204
    assert storage.list_keys("users/") == []
