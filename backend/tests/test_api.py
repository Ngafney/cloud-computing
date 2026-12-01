"""API routes: shapes from docs/API.md, ownership, limits and error format."""
import csv
import io
import json

import pytest

from fakes import http_event
from studypartner import storage as keys
from studypartner.config import Config
from studypartner.handlers.api import Api
from studypartner.util import now_iso
from studypartner.validation import notice_slide

COURSE_KEYS = {"course_id", "name", "description", "lecture_count", "created_at", "updated_at"}
LECTURE_KEYS = {
    "lecture_id", "course_id", "title", "original_filename", "status", "queue_position", "processing_mode",
    "slide_count", "processed_slides", "error_message", "created_at", "updated_at", "completed_at", "metrics",
}
METRIC_KEYS = {
    "text_slides", "multimodal_slides", "input_tokens", "output_tokens", "model_invocations",
    "inference_ms", "retries", "estimated_cost_usd", "processing_ms", "model_id", "deduplicated_from",
    "skipped_slides", "incremental_slides",
}
MB = 1024 * 1024


def upload_body(default_course_id, /, **overrides):
    body = {"course_id": default_course_id, "title": "Markov Chains", "filename": "lecture_12.pdf",
            "file_size": 2 * MB}
    body.update(overrides)
    return body


def error_of(payload):
    assert set(payload) == {"error"} and set(payload["error"]) == {"code", "message"}
    assert payload["error"]["message"]
    return payload["error"]["code"]


# --- routing and error format -------------------------------------------------------

def test_unknown_routes_and_methods(sign_in):
    client = sign_in()
    status, payload = client.get("/nope")
    assert status == 404 and error_of(payload) == "not_found"
    status, payload = client.call("PUT", "/courses")
    assert status == 405 and error_of(payload) == "method_not_allowed"
    assert client.get("/lectures/has spaces")[0] == 404


def test_paths_are_normalised(sign_in):
    client = sign_in()
    assert client.get("/courses/")[0] == 200
    assert client.get("//courses")[0] == 200                  # "<function url>/" + "/courses"


def test_preflight_needs_no_token(anonymous):
    assert anonymous.call("OPTIONS", "/courses")[0] == 204


def test_invalid_json_bodies(sign_in):
    client = sign_in()
    for body in ("{not json", "[1, 2]", '"text"', ""):
        status, payload = client.post("/courses", body)
        assert status == 400 and error_of(payload) == "invalid_json", body


def test_base64_bodies_are_decoded(sign_in):
    import base64

    client = sign_in()
    event = http_event("POST", "/courses", token=client.token)
    event["body"] = base64.b64encode(json.dumps({"name": "Encoded"}).encode()).decode()
    event["isBase64Encoded"] = True
    response = client.api.handle(event)
    assert response["statusCode"] == 201 and json.loads(response["body"])["name"] == "Encoded"


def test_unexpected_errors_become_a_generic_500(sign_in, repo, capsys):
    client = sign_in()

    def boom(user_id):
        raise RuntimeError("secret internal detail")

    repo.list_courses = boom
    status, payload = client.get("/courses")
    assert status == 500 and error_of(payload) == "internal_error"
    assert "secret internal detail" not in json.dumps(payload)
    logged = capsys.readouterr().out
    assert '"event":"api_error"' in logged and '"error":"RuntimeError"' in logged and "test_api.py:" in logged
    assert "secret internal detail" not in logged          # error messages can hold document text


def test_responses_are_json_and_not_cached(sign_in):
    client = sign_in()
    response = client.api.handle(http_event("GET", "/courses", token=client.token))
    assert response["headers"]["content-type"] == "application/json"
    assert response["headers"]["cache-control"] == "no-store"
    # CORS headers are added by the Lambda Function URL, never by the function (no duplicates).
    assert not any(name.lower().startswith("access-control") for name in response["headers"])


# --- courses -------------------------------------------------------------------------

def test_course_crud(sign_in):
    client = sign_in()
    assert client.get("/courses") == (200, {"courses": []})

    status, course = client.post("/courses", {"name": "  Stochastic   Modeling ", "description": "Fall"})
    assert status == 201 and set(course) == COURSE_KEYS
    assert course["name"] == "Stochastic Modeling" and course["description"] == "Fall"
    assert course["lecture_count"] == 0 and course["created_at"].endswith("Z")

    status, second = client.post("/courses", {"name": "Algebra"})
    assert status == 201 and second["description"] == ""
    status, listing = client.get("/courses")
    assert {c["name"] for c in listing["courses"]} == {"Stochastic Modeling", "Algebra"}

    status, renamed = client.patch(f"/courses/{course['course_id']}", {"name": "Stochastic Models"})
    assert status == 200 and renamed["name"] == "Stochastic Models" and renamed["description"] == "Fall"
    assert renamed["updated_at"] >= course["updated_at"]
    status, cleared = client.patch(f"/courses/{course['course_id']}", {"description": ""})
    assert status == 200 and cleared["description"] == "" and cleared["name"] == "Stochastic Models"

    assert client.delete(f"/courses/{course['course_id']}") == (204, "")
    assert [c["name"] for c in client.get("/courses")[1]["courses"]] == ["Algebra"]
    assert client.delete(f"/courses/{course['course_id']}")[0] == 404


@pytest.mark.parametrize("body", [{}, {"name": ""}, {"name": "   "}, {"name": 5}, {"name": "x" * 101},
                                  {"name": "ok", "description": "d" * 501}, {"name": "ok", "description": 7}])
def test_course_validation(sign_in, body):
    status, payload = sign_in().post("/courses", body)
    assert status == 400 and error_of(payload) == "validation_error"


def test_course_patch_validation(course):
    client, course_id = course
    assert client.patch(f"/courses/{course_id}", {})[0] == 400
    assert client.patch(f"/courses/{course_id}", {"name": ""})[0] == 400
    assert client.patch(f"/courses/{course_id}", {"other": "x"})[0] == 400
    assert client.patch("/courses/does-not-exist", {"name": "x"})[0] == 404


def test_course_limit(storage, repo, auth, sign_in):
    limited = Api(Config(data_bucket="test-bucket", max_courses_per_user=2), storage, repo, auth)
    client = sign_in()
    client.api = limited
    assert client.post("/courses", {"name": "One"})[0] == 201
    assert client.post("/courses", {"name": "Two"})[0] == 201
    status, payload = client.post("/courses", {"name": "Three"})
    assert status == 429 and error_of(payload) == "course_limit_reached"


# --- upload ---------------------------------------------------------------------------

def test_upload_creates_a_lecture_and_a_presigned_post(course, s3, cfg):
    client, course_id = course
    status, payload = client.post("/lectures/upload", upload_body(course_id))
    assert status == 201 and set(payload) == {"lecture", "upload"}
    lecture = payload["lecture"]
    assert set(lecture) == LECTURE_KEYS and set(lecture["metrics"]) == METRIC_KEYS
    assert lecture["status"] == "awaiting_upload" and lecture["processing_mode"] == "multimodal"
    assert lecture["queue_position"] is None
    assert lecture["slide_count"] is None and lecture["processed_slides"] == 0
    assert lecture["error_message"] is None and lecture["completed_at"] is None
    assert lecture["title"] == "Markov Chains" and lecture["original_filename"] == "lecture_12.pdf"
    assert lecture["metrics"]["model_id"] == cfg.bedrock_model_id
    assert lecture["metrics"]["processing_ms"] is None and lecture["metrics"]["estimated_cost_usd"] == 0

    assert set(payload["upload"]) == {"url", "fields"}
    presigned = s3.presigned_posts[0]
    assert presigned["Key"] == keys.pdf_key(client.user["user_id"], lecture["lecture_id"])
    assert presigned["Conditions"] == [["content-length-range", 1, 25 * MB], {"Content-Type": "application/pdf"}]
    assert presigned["ExpiresIn"] == 300
    assert payload["upload"]["fields"]["Content-Type"] == "application/pdf"

    assert client.get("/courses")[1]["courses"][0]["lecture_count"] == 1


def test_upload_options(course):
    client, course_id = course
    status, payload = client.post("/lectures/upload", upload_body(
        course_id, processing_mode="hybrid", title="", filename="C:\\Users\\me\\Week 3 slides.PDF"))
    assert status == 201
    assert payload["lecture"]["processing_mode"] == "hybrid"
    assert payload["lecture"]["original_filename"] == "Week 3 slides.PDF"      # no path, original case
    assert payload["lecture"]["title"] == "Week 3 slides"                        # falls back to the file name


@pytest.mark.parametrize("overrides,status,code", [
    ({"file_size": 25 * MB + 1}, 413, "file_too_large"),
    ({"file_size": 0}, 400, "validation_error"),
    ({"file_size": "big"}, 400, "validation_error"),
    ({"file_size": True}, 400, "validation_error"),
    ({"filename": "slides.pptx"}, 400, "invalid_file_type"),
    ({"filename": "slides.pdf.exe"}, 400, "invalid_file_type"),
    ({"filename": ".pdf"}, 400, "invalid_file_type"),
    ({"filename": ""}, 400, "validation_error"),
    ({"filename": None}, 400, "validation_error"),
    ({"processing_mode": "turbo"}, 400, "validation_error"),
    ({"title": "t" * 201}, 400, "validation_error"),
    ({"course_id": None}, 400, "validation_error"),
    ({"course_id": "11111111-1111-4111-8111-111111111111"}, 404, "not_found"),
    ({"course_id": "../../db/users"}, 404, "not_found"),
])
def test_upload_validation(course, s3, overrides, status, code):
    client, course_id = course
    got_status, payload = client.post("/lectures/upload", upload_body(course_id, **overrides))
    assert (got_status, error_of(payload)) == (status, code)
    assert s3.presigned_posts == []                           # no upload link for a rejected request
    assert s3.keys("users/" + client.user["user_id"] + "/lectures/") == []


def test_file_exactly_at_the_limit_is_accepted(course):
    client, course_id = course
    assert client.post("/lectures/upload", upload_body(course_id, file_size=25 * MB))[0] == 201


def test_lecture_limit_per_user(course, repo, cfg):
    client, course_id = course
    user_id = client.user["user_id"]
    for index in range(cfg.max_lectures_per_user):
        repo.put_lecture({"user_id": user_id, "lecture_id": f"old-{index}", "course_id": course_id,
                          "status": "completed", "created_at": now_iso(), "updated_at": now_iso()})
    status, payload = client.post("/lectures/upload", upload_body(course_id))
    assert status == 429 and error_of(payload) == "lecture_limit_reached"
    assert client.delete("/lectures/old-0")[0] == 204
    assert client.post("/lectures/upload", upload_body(course_id))[0] == 201


def test_uploads_are_never_refused_because_other_lectures_are_being_processed(course, repo, cfg):
    """A whole course's chapters can be dropped at once: the ones without a free slot wait in line."""
    client, course_id = course
    user_id = client.user["user_id"]
    created = []
    for index in range(14):
        status, payload = client.post("/lectures/upload", upload_body(course_id, title=f"Chapter {index + 1}"))
        assert status == 201, payload
        created.append(payload["lecture"]["lecture_id"])
        if index < cfg.max_active_lectures_per_user:       # the first two are already being processed
            repo.update_lecture(user_id, created[-1], {"status": "processing"})
    assert len(client.get(f"/courses/{course_id}/lectures")[1]["lectures"]) == 14


def test_abandoned_uploads_do_not_block_new_ones(course, repo, s3):
    client, course_id = course
    user_id = client.user["user_id"]
    for _ in range(2):
        lecture = client.post("/lectures/upload", upload_body(course_id))[1]["lecture"]
        key = keys.lecture_key(user_id, lecture["lecture_id"])
        document = s3.json(key)
        document["created_at"] = "2020-01-01T00:00:00.000Z"                          # link long expired
        repo.storage.put_json(key, document)
    assert client.post("/lectures/upload", upload_body(course_id))[0] == 201


# --- lecture reads ----------------------------------------------------------------------

@pytest.fixture
def lecture(course):
    client, course_id = course
    payload = client.post("/lectures/upload", upload_body(course_id))[1]
    return client, course_id, payload["lecture"]["lecture_id"]


def test_status_moves_to_queued_once_the_file_is_in_s3(lecture, storage):
    client, _, lecture_id = lecture
    expected = {"status": "awaiting_upload", "slide_count": None, "processed_slides": 0, "error_message": None,
                "queue_position": None}
    assert client.get(f"/lectures/{lecture_id}/status") == (200, expected)
    assert client.get(f"/lectures/{lecture_id}/pdf")[0] == 404                       # nothing uploaded yet

    storage.put(keys.pdf_key(client.user["user_id"], lecture_id), b"%PDF-1.7 ...", "application/pdf")
    assert client.get(f"/lectures/{lecture_id}/status")[1] == {**expected, "status": "queued", "queue_position": 1}
    assert client.get(f"/lectures/{lecture_id}")[1]["status"] == "queued"
    assert client.get(f"/lectures/{lecture_id}")[1]["queue_position"] == 1


def test_pdf_url_is_presigned_for_five_minutes(lecture, storage, s3):
    client, _, lecture_id = lecture
    key = keys.pdf_key(client.user["user_id"], lecture_id)
    storage.put(key, b"%PDF-1.7 ...", "application/pdf")
    status, payload = client.get(f"/lectures/{lecture_id}/pdf")
    assert status == 200 and set(payload) == {"url"} and payload["url"].startswith("https://")
    assert s3.presigned_urls[0]["Params"]["Key"] == key and s3.presigned_urls[0]["ExpiresIn"] == 300


def test_slides_and_study_guide(lecture, storage, repo):
    client, course_id, lecture_id = lecture
    user_id = client.user["user_id"]
    assert client.get(f"/lectures/{lecture_id}/slides") == (200, {"slides": []})
    status, payload = client.get(f"/lectures/{lecture_id}/slides/1")
    assert status == 404 and error_of(payload) == "slide_not_ready"
    status, payload = client.get(f"/lectures/{lecture_id}/study-guide")
    assert status == 404 and error_of(payload) == "study_guide_not_ready"

    # The processor has finished slides 2 and 1 (in that order) and is still working.
    for number in (2, 1):
        storage.put_json(keys.slide_key(user_id, lecture_id, number),
                         notice_slide(number, "multimodal", f"Explanation {number}", ""))
    repo.update_lecture(user_id, lecture_id, {"status": "processing", "slide_count": 3, "processed_slides": 2})
    status, payload = client.get(f"/lectures/{lecture_id}/slides")
    assert [s["slide_number"] for s in payload["slides"]] == [1, 2]
    assert client.get(f"/lectures/{lecture_id}/slides/2")[1]["explanation"] == "Explanation 2"
    assert client.get(f"/lectures/{lecture_id}/slides/3")[0] == 404
    assert client.get(f"/lectures/{lecture_id}/slides/0")[0] == 404
    assert client.get(f"/lectures/{lecture_id}/slides/abc")[0] == 404
    assert client.get(f"/lectures/{lecture_id}/status")[1] == {
        "status": "processing", "slide_count": 3, "processed_slides": 2, "error_message": None,
        "queue_position": None}

    # A guide file alone is not enough: the lecture must be completed.
    storage.put_text(keys.guide_key(user_id, lecture_id), "# Study Guide: Markov Chains\n...")
    assert client.get(f"/lectures/{lecture_id}/study-guide")[0] == 404
    repo.update_lecture(user_id, lecture_id, {
        "status": "completed", "completed_at": now_iso(), "guide_generated_at": "2026-01-02T03:04:05.000Z",
        "guide_model_id": "text-model"})
    assert client.get(f"/lectures/{lecture_id}/study-guide") == (200, {
        "markdown": "# Study Guide: Markov Chains\n...", "generated_at": "2026-01-02T03:04:05.000Z",
        "model_id": "text-model"})


def test_course_lectures_are_listed_alphabetically_with_numbers_as_numbers(course, repo):
    client, course_id = course
    other_course = client.post("/courses", {"name": "Other"})[1]["course_id"]
    user_id = client.user["user_id"]
    for lecture_id, title, created, in_course in (
            ("a", "CH 10 Queues", "2026-01-01", course_id), ("b", "ch 2 Markov chains", "2026-03-01", course_id),
            ("c", "CH 9 Renewal", "2026-02-01", course_id), ("d", "CH 1 Intro", "2026-04-01", other_course),
            ("e", "Appendix", "2026-05-01", course_id), ("f", "CH 2 Markov Chains", "2026-01-15", course_id)):
        repo.put_lecture({"user_id": user_id, "lecture_id": lecture_id, "course_id": in_course, "title": title,
                          "status": "completed", "created_at": created + "T00:00:00.000Z"})
    status, payload = client.get(f"/courses/{course_id}/lectures")
    # "CH 2" before "CH 9" before "CH 10"; case does not matter; equal titles: the older upload first.
    assert status == 200 and [l["lecture_id"] for l in payload["lectures"]] == ["e", "f", "b", "c", "a"]
    assert all(set(l) == LECTURE_KEYS for l in payload["lectures"])
    counts = {c["course_id"]: c["lecture_count"] for c in client.get("/courses")[1]["courses"]}
    assert counts == {course_id: 5, other_course: 1}
    assert client.get("/courses/missing/lectures")[0] == 404


# --- renaming a lecture ---------------------------------------------------------------------

def test_a_lecture_can_be_renamed(lecture, s3):
    client, course_id, lecture_id = lecture
    before = client.get(f"/lectures/{lecture_id}")[1]
    status, renamed = client.patch(f"/lectures/{lecture_id}", {"title": "  CH 3:   Markov   chains  "})
    assert status == 200 and set(renamed) == LECTURE_KEYS
    assert renamed["title"] == "CH 3: Markov chains"                               # trimmed, single spaces
    assert renamed["updated_at"] >= before["updated_at"]
    unchanged = ("lecture_id", "course_id", "original_filename", "status", "processing_mode", "slide_count",
                 "processed_slides", "error_message", "created_at", "completed_at", "metrics", "queue_position")
    assert {key: renamed[key] for key in unchanged} == {key: before[key] for key in unchanged}
    assert client.get(f"/lectures/{lecture_id}")[1]["title"] == "CH 3: Markov chains"
    assert s3.json(keys.lecture_key(client.user["user_id"], lecture_id))["original_filename"] == "lecture_12.pdf"

    # The course list is alphabetical, so a new title can move the lecture.
    other = client.post("/lectures/upload", upload_body(course_id, title="CH 10: Queues"))[1]["lecture"]
    titles = [l["title"] for l in client.get(f"/courses/{course_id}/lectures")[1]["lectures"]]
    assert titles == ["CH 3: Markov chains", "CH 10: Queues"]
    assert client.patch(f"/lectures/{other['lecture_id']}", {"title": "CH 1: Review"})[0] == 200
    titles = [l["title"] for l in client.get(f"/courses/{course_id}/lectures")[1]["lectures"]]
    assert titles == ["CH 1: Review", "CH 3: Markov chains"]


@pytest.mark.parametrize("body", [{}, {"title": ""}, {"title": "   "}, {"title": None}, {"title": 7},
                                  {"title": ["a"]}, {"title": "t" * 201}, {"name": "wrong field"}])
def test_rename_validation(lecture, body):
    client, _, lecture_id = lecture
    status, payload = client.patch(f"/lectures/{lecture_id}", body)
    assert status == 400 and error_of(payload) == "validation_error"
    assert client.get(f"/lectures/{lecture_id}")[1]["title"] == "Markov Chains"    # nothing changed


def test_rename_limits_and_bodies(lecture):
    client, _, lecture_id = lecture
    assert client.patch(f"/lectures/{lecture_id}", {"title": "t" * 200})[1]["title"] == "t" * 200
    assert client.patch(f"/lectures/{lecture_id}", {"title": "x"})[1]["title"] == "x"
    status, payload = client.patch(f"/lectures/{lecture_id}", "{not json")
    assert status == 400 and error_of(payload) == "invalid_json"
    assert client.patch(f"/lectures/{lecture_id}")[0] == 400                        # a body is required
    # Other fields in the body are ignored: only the title can be changed this way.
    status, payload = client.patch(f"/lectures/{lecture_id}", {"title": "Kept", "status": "completed",
                                                              "course_id": "elsewhere", "user_id": "someone"})
    assert status == 200 and payload["status"] == "awaiting_upload" and payload["title"] == "Kept"


def test_only_the_owner_can_rename(lecture, sign_in):
    alice, _, lecture_id = lecture
    bob = sign_in("bob@example.com")
    status, payload = bob.patch(f"/lectures/{lecture_id}", {"title": "Mine now"})
    assert status == 404 and error_of(payload) == "not_found"
    assert bob.patch("/lectures/11111111-1111-4111-8111-111111111111", {"title": "x"})[0] == 404
    assert alice.get(f"/lectures/{lecture_id}")[1]["title"] == "Markov Chains"


@pytest.mark.parametrize("stored", [
    {"status": "awaiting_upload"},
    {"status": "queued", "queued_at": "2026-01-01T00:00:00.000Z"},
    {"status": "processing", "slide_count": 12, "processed_slides": 5, "lease": {"owner": "x", "expires_at": 9e12}},
    {"status": "generating_study_guide", "slide_count": 12, "processed_slides": 12},
    {"status": "completed", "slide_count": 12, "processed_slides": 12, "completed_at": "2026-01-02T00:00:00.000Z"},
    {"status": "failed", "error_message": "It broke.", "slide_count": 12, "processed_slides": 3},
])
def test_renaming_works_in_every_status_and_leaves_the_status_alone(lecture, repo, s3, lambda_client, stored):
    client, _, lecture_id = lecture
    user_id = client.user["user_id"]
    if stored["status"] == "queued":                # two others hold the slots, so it really waits
        for other in ("busy-1", "busy-2"):
            repo.put_lecture({"user_id": user_id, "lecture_id": other, "course_id": "c", "status": "processing",
                              "slide_count": 3, "created_at": now_iso(), "updated_at": now_iso()})
    repo.update_lecture(user_id, lecture_id, stored)
    status, renamed = client.patch(f"/lectures/{lecture_id}", {"title": "A better name"})
    assert status == 200 and renamed["title"] == "A better name" and renamed["status"] == stored["status"]
    assert renamed["queue_position"] == (1 if stored["status"] == "queued" else None)
    document = s3.json(keys.lecture_key(user_id, lecture_id))
    for field, value in stored.items():
        assert document[field] == value, field      # progress, lease and error message are untouched
    assert lambda_client.pending == []              # renaming starts nothing


def test_a_rename_never_overwrites_progress_saved_at_the_same_moment(lecture, repo, s3):
    """lecture.json is written with If-Match: if the processing function saved in between, the rename is redone."""
    client, _, lecture_id = lecture
    user_id = client.user["user_id"]
    key = keys.lecture_key(user_id, lecture_id)
    repo.update_lecture(user_id, lecture_id, {"status": "processing", "slide_count": 10, "processed_slides": 4})
    conditional_puts = []
    real_put = s3.put_object

    def recording_put(**kwargs):
        if kwargs["Key"] == key:
            conditional_puts.append(kwargs.get("IfMatch"))
        return real_put(**kwargs)

    def the_processor_saves_a_slide(put_key):
        assert put_key == key
        def progress(doc):
            doc["processed_slides"] = 5
            doc.setdefault("metrics", {})["input_tokens"] = 1234
        repo.update_lecture(user_id, lecture_id, mutate=progress)

    s3.put_object = recording_put
    s3.before_put = the_processor_saves_a_slide
    status, renamed = client.patch(f"/lectures/{lecture_id}", {"title": "Renamed during processing"})
    s3.put_object = real_put

    assert status == 200 and renamed["title"] == "Renamed during processing"
    assert renamed["processed_slides"] == 5 and renamed["metrics"]["input_tokens"] == 1234     # both writes survived
    document = s3.json(key)
    assert (document["title"], document["processed_slides"], document["status"]) == \
        ("Renamed during processing", 5, "processing")
    # First attempt (lost, 412), the processor's write, then the retry: every one of them conditional.
    assert len(conditional_puts) == 3 and all(conditional_puts)


def test_renaming_a_lecture_that_was_just_deleted_is_a_404(lecture, storage, s3):
    client, _, lecture_id = lecture
    user_id = client.user["user_id"]

    def deleted_meanwhile(key):
        storage.delete_prefix(keys.lecture_prefix(user_id, lecture_id))

    s3.before_put = deleted_meanwhile
    status, payload = client.patch(f"/lectures/{lecture_id}", {"title": "Too late"})
    assert status == 404 and error_of(payload) == "not_found"
    assert s3.keys(keys.lecture_prefix(user_id, lecture_id)) == []                 # and it was not re-created


# --- deletion ---------------------------------------------------------------------------

def test_deleting_a_lecture_removes_the_record_and_every_file(lecture, storage, s3):
    client, _, lecture_id = lecture
    user_id = client.user["user_id"]
    storage.put(keys.pdf_key(user_id, lecture_id), b"%PDF", "application/pdf")
    storage.put_json(keys.slide_key(user_id, lecture_id, 1), {})
    storage.put_text(keys.guide_key(user_id, lecture_id), "# guide")
    assert client.delete(f"/lectures/{lecture_id}") == (204, "")
    assert s3.keys(keys.lecture_prefix(user_id, lecture_id)) == []
    assert client.get(f"/lectures/{lecture_id}")[0] == 404
    assert client.delete(f"/lectures/{lecture_id}")[0] == 404


def test_deleting_a_course_cascades_to_its_lectures_only(course, storage, s3, repo):
    client, course_id = course
    user_id = client.user["user_id"]
    keep_course = client.post("/courses", {"name": "Keep"})[1]["course_id"]
    doomed = client.post("/lectures/upload", upload_body(course_id))[1]["lecture"]["lecture_id"]
    kept = client.post("/lectures/upload", upload_body(keep_course))[1]["lecture"]["lecture_id"]
    for lecture_id in (doomed, kept):
        storage.put(keys.pdf_key(user_id, lecture_id), b"%PDF", "application/pdf")
        storage.put_json(keys.slide_key(user_id, lecture_id, 1), {})

    assert client.delete(f"/courses/{course_id}")[0] == 204
    assert s3.keys(keys.lecture_prefix(user_id, doomed)) == []
    assert len(s3.keys(keys.lecture_prefix(user_id, kept))) == 3
    assert [c["course_id"] for c in client.get("/courses")[1]["courses"]] == [keep_course]
    assert s3.keys("db/users/") != []                                              # sign-in data untouched


# --- ownership --------------------------------------------------------------------------

def test_other_users_get_404_for_everything(lecture, sign_in, storage, repo):
    alice, course_id, lecture_id = lecture
    user_id = alice.user["user_id"]
    storage.put(keys.pdf_key(user_id, lecture_id), b"%PDF", "application/pdf")
    storage.put_json(keys.slide_key(user_id, lecture_id, 1), notice_slide(1, "text", "x", ""))
    storage.put_text(keys.guide_key(user_id, lecture_id), "# guide")
    repo.update_lecture(user_id, lecture_id, {"status": "completed"})

    bob = sign_in("bob@example.com")
    assert bob.user["user_id"] != user_id
    attempts = [
        bob.get(f"/courses/{course_id}/lectures"), bob.patch(f"/courses/{course_id}", {"name": "mine now"}),
        bob.delete(f"/courses/{course_id}"), bob.post("/lectures/upload", upload_body(course_id)),
        bob.get(f"/lectures/{lecture_id}"), bob.get(f"/lectures/{lecture_id}/status"),
        bob.get(f"/lectures/{lecture_id}/pdf"), bob.get(f"/lectures/{lecture_id}/slides"),
        bob.get(f"/lectures/{lecture_id}/slides/1"), bob.get(f"/lectures/{lecture_id}/study-guide"),
        bob.delete(f"/lectures/{lecture_id}"),
    ]
    for status, payload in attempts:
        assert status == 404 and error_of(payload) == "not_found"
    assert bob.get("/courses")[1] == {"courses": []}
    assert bob.get("/metrics")[1] == {"lectures": [], "tutor": []}
    # Nothing of Alice's was changed or removed.
    assert alice.get(f"/lectures/{lecture_id}")[1]["status"] == "completed"
    assert alice.get("/courses")[1]["courses"][0]["name"] == "Stochastic Modeling"
    assert alice.get(f"/lectures/{lecture_id}/slides/1")[0] == 200


# --- stuck lectures (no dead-letter queue) -------------------------------------------------

def test_a_lecture_with_no_progress_for_too_long_is_reported_as_failed(lecture, repo, s3):
    client, _, lecture_id = lecture
    user_id = client.user["user_id"]
    key = keys.lecture_key(user_id, lecture_id)
    document = s3.json(key)
    document.update({"status": "processing", "slide_count": 10, "processed_slides": 4,
                     "updated_at": "2020-01-01T00:00:00.000Z", "lease": {"owner": "x", "expires_at": 1}})
    repo.storage.put_json(key, document)

    status, payload = client.get(f"/lectures/{lecture_id}/status")
    assert payload["status"] == "failed" and "upload it again" in payload["error_message"]
    assert payload["processed_slides"] == 4
    assert s3.json(key)["status"] == "failed" and s3.json(key)["lease"] is None      # stored, not just shown


def test_recent_progress_is_not_stale(lecture, repo):
    client, _, lecture_id = lecture
    repo.update_lecture(client.user["user_id"], lecture_id, {"status": "processing"})
    assert client.get(f"/lectures/{lecture_id}/status")[1]["status"] == "processing"


# --- metrics -----------------------------------------------------------------------------

def test_metrics_json_and_csv(course, repo):
    client, course_id = course
    user_id = client.user["user_id"]
    repo.put_lecture({
        "user_id": user_id, "lecture_id": "lec-1", "course_id": course_id, "title": '=cmd|"calc"',
        "status": "completed", "processing_mode": "hybrid", "slide_count": 12,
        "created_at": "2026-01-01T00:00:00.000Z",
        "metrics": {"text_slides": 7, "multimodal_slides": 5, "input_tokens": 24000, "output_tokens": 9000,
                    "model_invocations": 13, "inference_ms": 61000, "retries": 1,
                    "estimated_cost_usd": 0.0036, "processing_ms": 75000, "model_id": "us.amazon.nova-lite-v1:0",
                    "deduplicated_from": None},
    })
    repo.put_lecture({"user_id": user_id, "lecture_id": "lec-2", "course_id": course_id, "title": "Second, part",
                      "status": "processing", "processing_mode": "text", "slide_count": None,
                      "created_at": "2026-01-02T00:00:00.000Z"})

    status, payload = client.get("/metrics")
    assert status == 200 and [row["lecture_id"] for row in payload["lectures"]] == ["lec-2", "lec-1"]
    row = payload["lectures"][1]
    assert set(row) == METRIC_KEYS | {"lecture_id", "title", "status", "slide_count", "processing_mode"}
    assert row["estimated_cost_usd"] == 0.0036 and row["processing_ms"] == 75000 and row["slide_count"] == 12
    assert payload["lectures"][0]["input_tokens"] == 0 and payload["lectures"][0]["processing_ms"] is None

    response = client.api.handle(http_event("GET", "/metrics.csv", token=client.token))
    assert response["statusCode"] == 200
    assert response["headers"]["content-type"].startswith("text/csv")
    assert "attachment" in response["headers"]["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(response["body"])))
    assert set(rows[0]) == set(row)                                    # the same data as the JSON
    assert [r["lecture_id"] for r in rows] == ["lec-2", "lec-1"]
    assert rows[1]["estimated_cost_usd"] == "0.0036" and rows[1]["model_id"] == "us.amazon.nova-lite-v1:0"
    assert rows[1]["title"] == "'=cmd|\"calc\""                        # cannot run as a spreadsheet formula
    assert rows[0]["title"] == "Second, part" and rows[0]["processing_ms"] == "" and rows[0]["slide_count"] == ""
