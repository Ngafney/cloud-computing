"""S3 as the datastore: key layout, conditional writes and optimistic concurrency."""
import json

import boto3
import pytest

from fakes import FakeS3Client, client_error
from studypartner import storage as keys
from studypartner.errors import TransientError
from studypartner.repo import S3Repo, empty_metrics
from studypartner.storage import PreconditionFailed, S3Storage

USER = "11111111-1111-4111-8111-111111111111"
LECTURE = "22222222-2222-4222-8222-222222222222"


def lecture_doc(lecture_id=LECTURE, **extra):
    doc = {"user_id": USER, "lecture_id": lecture_id, "course_id": "course-1", "status": "processing",
           "metrics": empty_metrics("model-x"), "updated_at": "2026-01-01T00:00:00.000Z"}
    doc.update(extra)
    return doc


# --- key layout ------------------------------------------------------------------

def test_key_layout_matches_the_api_contract():
    assert keys.pdf_key("u", "l") == "users/u/lectures/l/original.pdf"
    assert keys.slide_key("u", "l", 7) == "users/u/lectures/l/slides/007.json"
    assert keys.guide_key("u", "l") == "users/u/lectures/l/study_guide.md"
    assert keys.lecture_key("u", "l") == "users/u/lectures/l/lecture.json"
    assert keys.course_key("u", "c") == "users/u/courses/c.json"
    assert keys.db_user_key("a@b.co") == "db/users/a@b.co.json"
    assert keys.db_spend_key("2026-01-31") == "db/spend/2026-01-31.json"


def test_only_lecture_pdf_keys_are_parsed():
    assert keys.parse_pdf_key(keys.pdf_key(USER, LECTURE)) == (USER, LECTURE)
    for key in ("users/u/lectures/l/slides/001.json", "db/users/original.pdf",
                "users/../lectures/l/original.pdf", "users/u/lectures/l/x/original.pdf", "", None):
        assert keys.parse_pdf_key(key) is None
    assert keys.slide_number_from_key("users/u/lectures/l/slides/012.json") == 12
    assert keys.slide_number_from_key("users/u/lectures/l/lecture.json") is None


# --- conditional writes -----------------------------------------------------------

def test_create_once_refuses_to_overwrite(storage):
    storage.put_json("db/x.json", {"v": 1}, if_none_match=True)
    with pytest.raises(PreconditionFailed):
        storage.put_json("db/x.json", {"v": 2}, if_none_match=True)
    assert storage.get_json("db/x.json")[0] == {"v": 1}


def test_if_match_only_overwrites_the_version_that_was_read(storage):
    storage.put_json("db/x.json", {"v": 1})
    document, etag = storage.get_json("db/x.json")
    storage.put_json("db/x.json", {"v": 2}, if_match=etag)             # nobody interfered
    with pytest.raises(PreconditionFailed):
        storage.put_json("db/x.json", {"v": 3}, if_match=etag)         # stale ETag
    assert storage.get_json("db/x.json")[0] == {"v": 2}


def test_if_match_on_a_deleted_object_is_a_failed_precondition(storage):
    storage.put_json("db/x.json", {"v": 1})
    _, etag = storage.get_json("db/x.json")
    storage.delete("db/x.json")
    with pytest.raises(PreconditionFailed):
        storage.put_json("db/x.json", {"v": 2}, if_match=etag)


def test_conflict_status_409_counts_as_a_failed_precondition(storage, s3):
    def conflict(**kwargs):
        raise client_error("ConditionalRequestConflict", 409, "PutObject")

    s3.put_object = conflict
    with pytest.raises(PreconditionFailed):
        storage.put_json("db/x.json", {}, if_none_match=True)


def test_other_s3_errors_are_not_swallowed(storage, s3):
    def denied(**kwargs):
        raise client_error("AccessDenied", 403, "PutObject")

    s3.put_object = denied
    with pytest.raises(Exception) as error:
        storage.put_json("db/x.json", {}, if_none_match=True)
    assert not isinstance(error.value, PreconditionFailed)


def test_missing_objects_read_as_none(storage):
    assert storage.get("nope") is None and storage.get_json("nope") is None
    assert storage.get_text("nope") is None and storage.size("nope") is None
    assert not storage.exists("nope")
    assert storage.get_json_many(["nope", "nope2"]) == [None, None]


def test_listing_follows_pagination():
    s3 = FakeS3Client(page_size=3)
    storage = S3Storage("bucket", client=s3)
    for number in range(1, 11):
        storage.put_json(keys.slide_key("u", "l", number), {"n": number})
    for lecture_id in ("a", "b", "c", "d"):
        storage.put_json(keys.lecture_key("u", lecture_id), {})
    assert len(storage.list_keys(keys.slides_prefix("u", "l"))) == 10
    assert sorted(storage.list_child_names(keys.lectures_prefix("u"))) == ["a", "b", "c", "d", "l"]
    assert s3.calls.count("list_objects_v2") > 2


def test_delete_prefix_removes_only_that_prefix_and_demands_a_trailing_slash(storage, s3):
    storage.put_json(keys.lecture_key("u", "l1"), {})
    storage.put_json(keys.slide_key("u", "l1", 1), {})
    storage.put_json(keys.lecture_key("u", "l10"), {})                  # shares the text prefix "l1"
    assert storage.delete_prefix(keys.lecture_prefix("u", "l1")) == 2
    assert s3.keys() == [keys.lecture_key("u", "l10")]
    with pytest.raises(ValueError):
        storage.delete_prefix("users/u/lectures/l1")
    with pytest.raises(ValueError):
        storage.delete_prefix("")


def test_copy_and_text_round_trip(storage):
    storage.put_text("a/guide.md", "# Título ∑")
    storage.copy("a/guide.md", "b/guide.md")
    assert storage.get_text("b/guide.md") == "# Título ∑"


# --- presigned URLs ------------------------------------------------------------------

def test_presigned_upload_enforces_size_and_content_type(storage, s3):
    upload = storage.presign_upload("users/u/lectures/l/original.pdf", 25 * 1024 * 1024, 300)
    request = s3.presigned_posts[0]
    assert request["Conditions"] == [["content-length-range", 1, 26214400], {"Content-Type": "application/pdf"}]
    assert request["Fields"] == {"Content-Type": "application/pdf"} and request["ExpiresIn"] == 300
    assert upload["fields"]["Content-Type"] == "application/pdf" and upload["url"].startswith("https://")


def test_real_boto3_presigning_works_offline_and_embeds_the_policy():
    """generate_presigned_post is pure local signing, so the real SDK can be checked without AWS."""
    import base64

    client = boto3.client("s3", region_name="us-east-1", aws_access_key_id="AKIAEXAMPLE",
                          aws_secret_access_key="not-a-real-secret")
    upload = S3Storage("studypartner-data-123", "us-east-1", client=client).presign_upload(
        "users/u/lectures/l/original.pdf", 1024, 300)
    policy = json.loads(base64.b64decode(upload["fields"]["policy"]))
    assert ["content-length-range", 1, 1024] in policy["conditions"]
    assert {"Content-Type": "application/pdf"} in policy["conditions"]
    assert {"key": "users/u/lectures/l/original.pdf"} in policy["conditions"]
    assert upload["fields"]["Content-Type"] == "application/pdf"
    assert upload["fields"]["key"] == "users/u/lectures/l/original.pdf"


def test_default_client_signs_browser_friendly_regional_urls(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIAEXAMPLE")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "not-a-real-secret")
    monkeypatch.delenv("AWS_SESSION_TOKEN", raising=False)
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    storage = S3Storage("studypartner-data-123", "us-east-1")
    upload = storage.presign_upload("users/u/lectures/l/original.pdf", 1024, 300)
    assert upload["url"] == "https://studypartner-data-123.s3.us-east-1.amazonaws.com/"
    assert "x-amz-signature" in upload["fields"]                          # SigV4
    url = storage.presign_download("users/u/lectures/l/original.pdf", 300)
    assert url.startswith("https://studypartner-data-123.s3.us-east-1.amazonaws.com/users/u/lectures/l/original.pdf?")
    assert "X-Amz-Expires=300" in url and "response-content-type=application%2Fpdf" in url


# --- repository: optimistic concurrency --------------------------------------------------

def test_update_lecture_retries_when_someone_else_wrote_first(repo, s3):
    repo.put_lecture(lecture_doc())

    def someone_else_writes(key):
        other = S3Repo(S3Storage("test-bucket", client=s3))
        other.update_lecture(USER, LECTURE, {"title": "set by the other writer"})

    s3.before_put = someone_else_writes
    saved = repo.update_lecture(USER, LECTURE, {"status": "completed"})
    assert saved["status"] == "completed" and saved["title"] == "set by the other writer"
    assert repo.get_lecture(USER, LECTURE)["title"] == "set by the other writer"   # neither write was lost


def test_concurrent_usage_updates_are_all_counted(repo, s3):
    repo.put_lecture(lecture_doc())
    other = S3Repo(S3Storage("test-bucket", client=s3))
    s3.before_put = lambda key: other.add_usage(USER, LECTURE, input_tokens=10, invocations=1, cost_usd=0.001)
    repo.add_usage(USER, LECTURE, input_tokens=5, output_tokens=7, invocations=1, inference_ms=40,
                   retries=2, cost_usd=0.002)
    metrics = repo.get_lecture(USER, LECTURE)["metrics"]
    assert metrics["input_tokens"] == 15 and metrics["output_tokens"] == 7
    assert metrics["model_invocations"] == 2 and metrics["retries"] == 2 and metrics["inference_ms"] == 40
    assert metrics["estimated_cost_usd"] == pytest.approx(0.003)


def test_update_gives_up_after_too_many_conflicts(repo, s3):
    repo.put_lecture(lecture_doc())
    real_put = s3.put_object

    def always_conflict(**kwargs):
        if kwargs.get("IfMatch"):
            raise client_error("PreconditionFailed", 412, "PutObject")
        return real_put(**kwargs)

    s3.put_object = always_conflict
    with pytest.raises(TransientError):
        repo.update_lecture(USER, LECTURE, {"status": "completed"})


def test_update_lecture_respects_status_and_existence(repo):
    assert repo.update_lecture(USER, "missing", {"status": "failed"}) is None
    repo.put_lecture(lecture_doc(status="completed"))
    assert repo.update_lecture(USER, LECTURE, {"status": "failed"}, expected_status=("processing",)) is None
    assert repo.get_lecture(USER, LECTURE)["status"] == "completed"
    assert repo.update_lecture(USER, LECTURE, mutate=lambda doc: False) is None
    saved = repo.update_lecture(USER, LECTURE, {"title": "new"}, expected_status=("completed",))
    assert saved["title"] == "new" and saved["updated_at"] != "2026-01-01T00:00:00.000Z"


def test_usage_on_a_deleted_lecture_does_not_recreate_it(repo, s3):
    repo.add_usage(USER, LECTURE, input_tokens=5, invocations=1)
    assert s3.keys() == []
    assert repo.bump_attempts(USER, LECTURE, "start") == 0


def test_attempts_are_counted_per_stage(repo):
    repo.put_lecture(lecture_doc())
    assert repo.bump_attempts(USER, LECTURE, "batch:1") == 1
    assert repo.bump_attempts(USER, LECTURE, "batch:1") == 2
    assert repo.bump_attempts(USER, LECTURE, "finalize") == 1


def test_lease_allows_one_worker_at_a_time(repo):
    repo.put_lecture(lecture_doc())
    lecture, acquired = repo.acquire_lease(USER, LECTURE, "worker-a", ttl_s=300, now=1000.0)
    assert acquired and lecture["lease"]["owner"] == "worker-a"

    lecture, acquired = repo.acquire_lease(USER, LECTURE, "worker-b", ttl_s=300, now=1100.0)
    assert not acquired and lecture["lease"]["owner"] == "worker-a"       # busy

    _, acquired = repo.acquire_lease(USER, LECTURE, "worker-a", ttl_s=300, now=1100.0)
    assert acquired                                                        # a retry of the same invocation

    _, acquired = repo.acquire_lease(USER, LECTURE, "worker-b", ttl_s=300, now=1500.0)
    assert acquired                                                        # the old lease expired (crash)

    repo.release_lease(USER, LECTURE, "worker-a")                          # not the owner any more: no effect
    assert repo.get_lecture(USER, LECTURE)["lease"]["owner"] == "worker-b"
    repo.release_lease(USER, LECTURE, "worker-b")
    assert repo.get_lecture(USER, LECTURE)["lease"] is None
    assert repo.acquire_lease(USER, "missing", "worker-a", ttl_s=1) == (None, False)


def test_courses_and_lectures_are_listed_per_user(repo):
    repo.put_course({"user_id": USER, "course_id": "c1", "name": "A"})
    repo.put_course({"user_id": USER, "course_id": "c2", "name": "B"})
    repo.put_course({"user_id": "other-user", "course_id": "c3", "name": "C"})
    repo.put_lecture(lecture_doc("l1"))
    repo.put_lecture(lecture_doc("l2"))
    repo.storage.put_json(keys.slide_key(USER, "l1", 1), {"slide_number": 1})   # not a lecture record
    repo.put_lecture(dict(lecture_doc("l3"), user_id="other-user"))
    assert sorted(c["course_id"] for c in repo.list_courses(USER)) == ["c1", "c2"]
    assert sorted(l["lecture_id"] for l in repo.list_lectures(USER)) == ["l1", "l2"]
    assert repo.get_course("other-user", "c1") is None                      # no cross-user access by id
    assert repo.update_course(USER, "c1", {"name": "Renamed"})["name"] == "Renamed"
    assert repo.update_course(USER, "missing", {"name": "x"}) is None
    repo.delete_course(USER, "c1")
    assert [c["course_id"] for c in repo.list_courses(USER)] == ["c2"]


def test_daily_spend_counter(repo, s3):
    assert repo.get_daily_spend("2026-01-31") == 0.0
    repo.add_daily_spend("2026-01-31", 0.25)
    other = S3Repo(S3Storage("test-bucket", client=s3))
    s3.before_put = lambda key: other.add_daily_spend("2026-01-31", 0.5)    # a concurrent processor
    repo.add_daily_spend("2026-01-31", 0.125)
    assert repo.get_daily_spend("2026-01-31") == pytest.approx(0.875)
    assert repo.get_daily_spend("2026-02-01") == 0.0
    assert s3.json("db/spend/2026-01-31.json")["model_invocations"] == 3


def test_first_spend_of_the_day_survives_a_creation_race(repo, s3):
    other = S3Repo(S3Storage("test-bucket", client=s3))
    s3.before_put = lambda key: other.add_daily_spend("2026-03-01", 1.0)
    repo.add_daily_spend("2026-03-01", 2.0)
    assert repo.get_daily_spend("2026-03-01") == pytest.approx(3.0)


def test_users_are_created_once_and_secret_is_stable(repo, s3):
    user = {"user_id": "u1", "email": "a@example.com", "password_hash": "h1"}
    assert repo.create_user(user) is True
    assert repo.create_user(dict(user, user_id="u2", password_hash="h2")) is False      # no overwrite
    assert repo.get_user("a@example.com")["user_id"] == "u1"
    repo.save_user(dict(user, password_hash="h3"))                                       # explicit reset
    assert repo.get_user("a@example.com")["password_hash"] == "h3"
    assert repo.get_user("nobody@example.com") is None

    assert repo.get_or_create_secret("first") == "first"
    assert repo.get_or_create_secret("second") == "first"                                # never replaced
    assert s3.json(keys.DB_AUTH_SECRET_KEY)["secret_b64"] == "first"


def test_secret_creation_race_returns_the_winner(repo, s3):
    other = S3Repo(S3Storage("test-bucket", client=s3))
    s3.before_put = lambda key: other.get_or_create_secret("winner")
    assert repo.get_or_create_secret("loser") == "winner"


def test_login_failure_counter_resets_after_its_window(repo):
    assert repo.get_login_failures("a@example.com") is None
    assert repo.record_login_failure("a@example.com", now=1000, window_s=900) == 1
    assert repo.record_login_failure("a@example.com", now=1100, window_s=900) == 2
    assert repo.get_login_failures("a@example.com") == {"failed": 2, "expires_at": 2000}
    assert repo.record_login_failure("a@example.com", now=2001, window_s=900) == 1       # window passed
    repo.clear_login_failures("a@example.com")
    assert repo.get_login_failures("a@example.com") is None
