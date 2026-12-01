"""Flashcards and quizzes asked for BEFORE the lecture has finished processing.

Nothing can be written yet, so the request is stored as "queued" and the
processing function starts it the moment the lecture is completed.
"""
import pytest

from conftest import make_pdf
from fakes import client_error
from study_fixtures import api, bedrock_runtime, processor, stored_quiz  # noqa: F401
from studypartner import storage as keys
from studypartner.study import quiz as quiz_logic
from studypartner.study.settings import StudySettings
from studypartner.study.store import quiz_key

QUIZ = {"difficulty": "easy", "count": 5}
FLASHCARD_KEYS = {"status", "cards", "generated_at", "model_id", "progress", "error_message"}


def error_of(payload):
    assert set(payload) == {"error"} and set(payload["error"]) == {"code", "message"}
    return payload["error"]["code"]


@pytest.fixture
def processing(pipeline, course):
    """A lecture whose processing has started but not finished: (client, lecture_id)."""
    client, course_id = course
    lecture_id = pipeline.upload(client, course_id, make_pdf(["text", "math", "text"]), title="Queues")["lecture_id"]
    pipeline.start(client, lecture_id)
    assert client.get(f"/lectures/{lecture_id}")[1]["status"] == "processing"
    return client, lecture_id


@pytest.fixture
def waiting(pipeline, course, repo):
    """A lecture that waits in line behind two others: (client, lecture_id)."""
    client, course_id = course
    ids = []
    for pages in (1, 2, 3):
        ids.append(pipeline.upload(client, course_id, make_pdf(["text"] * pages), title=f"Chapter {pages}")["lecture_id"])
        repo.update_lecture(client.user["user_id"], ids[-1], {"created_at": f"2026-01-01T00:00:0{pages}.000Z"})
        pipeline.start(client, ids[-1])
    assert client.get(f"/lectures/{ids[2]}")[1]["status"] == "queued"
    return client, ids[2]


def quizzes(client, lecture_id):
    return client.get(f"/lectures/{lecture_id}/quizzes")[1]["quizzes"]


def job_messages(pipeline, kind):
    return [message for message in pipeline.lambda_client.pending if message["type"] == kind]


# --- quizzes -------------------------------------------------------------------------------

def test_a_quiz_asked_for_during_processing_waits_and_is_written_when_the_lecture_is_done(
        pipeline, processing, repo, s3, bedrock_runtime):
    client, lecture_id = processing
    user_id = client.user["user_id"]
    status, created = client.post(f"/lectures/{lecture_id}/quizzes", {"difficulty": "hard", "count": 6})
    assert status == 202 and set(created) == {"quiz_id", "status"} and created["status"] == "queued"
    quiz_id = created["quiz_id"]
    assert job_messages(pipeline, "quiz") == [] and bedrock_runtime.quiz_requests() == []     # nothing started
    assert repo.get_lecture(user_id, lecture_id)["quizzes_waiting"] is True

    (summary,) = quizzes(client, lecture_id)
    assert summary["status"] == "queued" and summary["count"] == 6 and summary["error_message"] is None
    status, view = client.get(f"/lectures/{lecture_id}/quizzes/{quiz_id}")
    assert status == 200 and view["status"] == "queued" and view["questions"] == [] and view["result"] is None
    status, payload = client.post(f"/lectures/{lecture_id}/quizzes/{quiz_id}/submit", {"answers": {}})
    assert status == 409 and error_of(payload) == "quiz_not_ready"

    delivered = pipeline.drain()
    # The processing function started the job itself, right after it completed the lecture.
    assert [message["type"] for message in delivered] == ["batch", "finalize", "quiz"]
    assert client.get(f"/lectures/{lecture_id}")[1]["status"] == "completed"
    (summary,) = quizzes(client, lecture_id)
    assert summary["status"] == "ready" and summary["count"] == 6
    stored = stored_quiz(s3, client, lecture_id, quiz_id)
    assert stored["generation_started_at"] >= stored["created_at"] and len(stored["questions"]) == 6


def test_a_quiz_can_be_asked_for_while_the_lecture_still_waits_in_line(pipeline, waiting):
    client, lecture_id = waiting
    status, created = client.post(f"/lectures/{lecture_id}/quizzes", QUIZ)
    assert status == 202 and created["status"] == "queued"
    pipeline.drain()
    assert client.get(f"/lectures/{lecture_id}")[1]["status"] == "completed"
    assert [quiz["status"] for quiz in quizzes(client, lecture_id)] == ["ready"]


def test_several_quizzes_one_after_another_all_succeed(pipeline, processing, bedrock_runtime):
    """No "one at a time" rule: each request is its own quiz and its own job."""
    client, lecture_id = processing
    early = [client.post(f"/lectures/{lecture_id}/quizzes", {"difficulty": level, "count": 5})
             for level in ("easy", "medium", "hard")]
    assert [status for status, _ in early] == [202, 202, 202]
    assert [payload["status"] for _, payload in early] == ["queued"] * 3
    assert [quiz["status"] for quiz in quizzes(client, lecture_id)] == ["queued"] * 3

    pipeline.drain()
    assert sorted(quiz["status"] for quiz in quizzes(client, lecture_id)) == ["ready"] * 3

    # ... and the same on a finished lecture, also while another quiz is still being written.
    late = [client.post(f"/lectures/{lecture_id}/quizzes", QUIZ) for _ in range(3)]
    assert [(status, payload["status"]) for status, payload in late] == [(202, "generating")] * 3
    assert len(job_messages(pipeline, "quiz")) == 3
    pipeline.drain()
    listed = quizzes(client, lecture_id)
    assert len(listed) == 6 and {quiz["status"] for quiz in listed} == {"ready"}
    assert len({quiz["quiz_id"] for quiz in listed}) == 6 and len(bedrock_runtime.quiz_requests()) == 6


def test_waiting_quizzes_count_towards_the_daily_limit(pipeline, processing, api):
    client, lecture_id = processing
    api.study_settings = StudySettings(max_quizzes_per_day=2)
    assert client.post(f"/lectures/{lecture_id}/quizzes", QUIZ)[0] == 202
    assert client.post(f"/lectures/{lecture_id}/quizzes", QUIZ)[0] == 202
    status, payload = client.post(f"/lectures/{lecture_id}/quizzes", QUIZ)
    assert status == 429 and error_of(payload) == "quiz_limit_reached"
    assert len(quizzes(client, lecture_id)) == 2


def test_a_waiting_quiz_is_never_reported_as_stuck(pipeline, processing, s3, storage, api):
    client, lecture_id = processing
    quiz_id = client.post(f"/lectures/{lecture_id}/quizzes", QUIZ)[1]["quiz_id"]
    key = quiz_key(client.user["user_id"], lecture_id, quiz_id)
    document = s3.json(key)
    document["created_at"] = "2020-01-01T00:00:00.000Z"             # the lecture stood in a long line
    storage.put_json(key, document)
    assert quizzes(client, lecture_id)[0]["status"] == "queued"

    pipeline.step()                                                 # batch
    pipeline.step()                                                 # finalize: the quiz starts now
    # "Is it stuck?" is measured from the moment it started, not from when it was asked for.
    assert quizzes(client, lecture_id)[0]["status"] == "generating"
    pipeline.drain()
    assert quizzes(client, lecture_id)[0]["status"] == "ready"


def test_a_quiz_that_waits_for_a_lecture_that_fails_is_shown_as_failed(pipeline, processing, bedrock_runtime):
    client, lecture_id = processing
    quiz_id = client.post(f"/lectures/{lecture_id}/quizzes", QUIZ)[1]["quiz_id"]
    assert client.post(f"/lectures/{lecture_id}/flashcards")[1]["status"] == "queued"
    bedrock_runtime.errors.append(client_error("AccessDeniedException", 403))
    pipeline.drain()
    assert client.get(f"/lectures/{lecture_id}")[1]["status"] == "failed"

    (summary,) = quizzes(client, lecture_id)
    assert summary["status"] == "failed" and summary["error_message"] == quiz_logic.LECTURE_FAILED_MESSAGE
    assert client.get(f"/lectures/{lecture_id}/quizzes/{quiz_id}")[1]["status"] == "failed"
    assert client.get(f"/lectures/{lecture_id}/flashcards")[1]["status"] == "not_generated"
    assert job_messages(pipeline, "quiz") == [] and bedrock_runtime.quiz_requests() == []


def test_study_tools_are_still_refused_for_lectures_that_will_never_finish(pipeline, course, bedrock_runtime):
    client, course_id = course
    never_uploaded = client.post("/lectures/upload", {
        "course_id": course_id, "title": "No file", "filename": "a.pdf", "file_size": 10})[1]["lecture"]["lecture_id"]
    failed = pipeline.upload(client, course_id, b"PK\x03\x04 not a pdf")["lecture_id"]
    pipeline.start(client, failed)
    assert client.get(f"/lectures/{failed}")[1]["status"] == "failed"
    for lecture_id in (never_uploaded, failed):
        status, payload = client.post(f"/lectures/{lecture_id}/flashcards")
        assert status == 409 and error_of(payload) == "lecture_not_ready"
        status, payload = client.post(f"/lectures/{lecture_id}/quizzes", QUIZ)
        assert status == 409 and error_of(payload) == "lecture_not_ready"
        assert quizzes(client, lecture_id) == []
    assert pipeline.lambda_client.pending == []


def test_the_api_starts_a_waiting_quiz_if_the_lecture_finished_without_starting_it(pipeline, processing, s3):
    """The safety net: the processing function died between completing the lecture and starting the quiz."""
    client, lecture_id = processing
    quiz_id = client.post(f"/lectures/{lecture_id}/quizzes", QUIZ)[1]["quiz_id"]
    second = client.post(f"/lectures/{lecture_id}/quizzes", QUIZ)[1]["quiz_id"]
    pipeline.processor.study.start_waiting_quizzes = lambda lecture, send: 0     # it never happened
    pipeline.drain()
    assert client.get(f"/lectures/{lecture_id}")[1]["status"] == "completed"
    assert stored_quiz(s3, client, lecture_id, quiz_id)["status"] == "queued"

    # Opening the quiz, or the list, starts whatever still waits. Exactly once.
    assert client.get(f"/lectures/{lecture_id}/quizzes/{quiz_id}")[1]["status"] == "generating"
    assert [message["quiz_id"] for message in job_messages(pipeline, "quiz")] == [quiz_id]
    assert sorted(quiz["status"] for quiz in quizzes(client, lecture_id)) == ["generating", "generating"]
    assert sorted(message["quiz_id"] for message in job_messages(pipeline, "quiz")) == sorted([quiz_id, second])
    quizzes(client, lecture_id)
    assert len(job_messages(pipeline, "quiz")) == 2
    pipeline.drain()
    assert [quiz["status"] for quiz in quizzes(client, lecture_id)] == ["ready", "ready"]


def test_a_quiz_asked_for_at_the_very_moment_the_lecture_completes_is_not_forgotten(pipeline, processing, repo, s3):
    client, lecture_id = processing
    user_id = client.user["user_id"]
    pipeline.lambda_client.pending.clear()

    def the_lecture_completes_right_now(key):
        if "/quizzes/" in key:                                      # after the API read the lecture as "processing"
            repo.update_lecture(user_id, lecture_id, {"status": "completed"})
        else:
            s3.before_put = the_lecture_completes_right_now

    s3.before_put = the_lecture_completes_right_now
    status, created = client.post(f"/lectures/{lecture_id}/quizzes", QUIZ)
    s3.before_put = None
    # Nobody else would start it any more, so the API did.
    assert status == 202 and created["status"] == "generating"
    assert job_messages(pipeline, "quiz") == [
        {"type": "quiz", "user_id": user_id, "lecture_id": lecture_id, "quiz_id": created["quiz_id"]}]
    assert stored_quiz(s3, client, lecture_id, created["quiz_id"])["status"] == "generating"


def test_a_quiz_job_that_cannot_be_started_keeps_waiting_and_is_started_later(pipeline, processing, s3):
    client, lecture_id = processing
    quiz_id = client.post(f"/lectures/{lecture_id}/quizzes", QUIZ)[1]["quiz_id"]
    pipeline.processor.study.settings = StudySettings(flashcards_on_finalize=False)
    pipeline.step()                                                 # batch
    pipeline.lambda_client.fail_next.append(client_error("ServiceException", 500, "Invoke"))
    pipeline.step()                                                 # finalize: the quiz message is refused
    assert client.get(f"/lectures/{lecture_id}")[1]["status"] == "completed"       # the lecture is fine
    assert stored_quiz(s3, client, lecture_id, quiz_id)["status"] == "queued"
    assert quizzes(client, lecture_id)[0]["status"] == "generating"                # the API started it on this read
    pipeline.drain()
    assert quizzes(client, lecture_id)[0]["status"] == "ready"


# --- flashcards ------------------------------------------------------------------------------

def test_flashcards_asked_for_during_processing_are_queued_and_made_at_the_end(pipeline, processing, repo,
                                                                              bedrock_runtime):
    client, lecture_id = processing
    pipeline.processor.study.settings = StudySettings(flashcards_on_finalize=False)   # only because they were asked for
    assert client.get(f"/lectures/{lecture_id}/flashcards")[1]["status"] == "not_generated"
    status, view = client.post(f"/lectures/{lecture_id}/flashcards")
    assert status == 202 and set(view) == FLASHCARD_KEYS
    assert view["status"] == "queued" and view["cards"] == [] and view["error_message"] is None
    assert client.post(f"/lectures/{lecture_id}/flashcards")[1]["status"] == "queued"          # asking again is fine
    assert client.get(f"/lectures/{lecture_id}/flashcards")[1]["status"] == "queued"
    assert job_messages(pipeline, "flashcards") == [] and bedrock_runtime.flashcard_requests() == []

    pipeline.drain()
    status, view = client.get(f"/lectures/{lecture_id}/flashcards")
    assert view["status"] == "ready" and len(view["cards"]) == 15
    assert len(bedrock_runtime.flashcard_requests()) == 1
    assert repo.get_lecture(client.user["user_id"], lecture_id)["flashcards_status"] == "ready"


def test_without_a_request_the_setting_still_decides(pipeline, processing, bedrock_runtime):
    client, lecture_id = processing
    pipeline.processor.study.settings = StudySettings(flashcards_on_finalize=False)
    pipeline.drain()
    assert client.get(f"/lectures/{lecture_id}/flashcards")[1]["status"] == "not_generated"
    assert bedrock_runtime.flashcard_requests() == []


def test_new_lectures_get_their_cards_anyway_and_an_early_request_does_not_double_them(pipeline, processing,
                                                                                      bedrock_runtime):
    client, lecture_id = processing
    assert client.post(f"/lectures/{lecture_id}/flashcards")[0] == 202
    pipeline.drain()
    assert client.get(f"/lectures/{lecture_id}/flashcards")[1]["status"] == "ready"
    assert len(bedrock_runtime.flashcard_requests()) == 1
    status, view = client.post(f"/lectures/{lecture_id}/flashcards")
    assert status == 200 and view["status"] == "ready" and pipeline.lambda_client.pending == []


def test_the_cards_never_show_queued_for_a_finished_lecture(pipeline, processing, repo, bedrock_runtime):
    client, lecture_id = processing
    assert client.post(f"/lectures/{lecture_id}/flashcards")[1]["status"] == "queued"
    seen = []
    real = pipeline.processor.study.after_lecture_completed

    def look_first(lecture, context=None):
        # The lecture is completed and the cards are not written yet.
        seen.append((client.get(f"/lectures/{lecture_id}")[1]["status"],
                     client.get(f"/lectures/{lecture_id}/flashcards")[1]["status"]))
        return real(lecture, context)

    pipeline.processor.study.after_lecture_completed = look_first
    pipeline.drain()
    assert seen == [("completed", "generating")]


def test_early_requests_for_a_copied_lecture_are_honoured_at_no_ai_cost(pipeline, course, repo, bedrock_runtime, s3):
    client, course_id = course
    user_id = client.user["user_id"]
    data = make_pdf(["text", "math"])
    original = pipeline.process(client, course_id, data, title="Week 1")["lecture_id"]
    busy = [pipeline.upload(client, course_id, make_pdf(["text"] * pages))["lecture_id"] for pages in (3, 4)]
    for lecture_id in busy:
        pipeline.start(client, lecture_id)
    copy = pipeline.upload(client, course_id, data, title="Week 1 again")["lecture_id"]
    pipeline.start(client, copy)
    assert client.get(f"/lectures/{copy}")[1]["status"] == "queued"

    assert client.post(f"/lectures/{copy}/flashcards")[1]["status"] == "queued"
    quiz_id = client.post(f"/lectures/{copy}/quizzes", QUIZ)[1]["quiz_id"]
    cards_written = len(bedrock_runtime.flashcard_requests())
    pipeline.drain()

    record = repo.get_lecture(user_id, copy)
    assert record["status"] == "completed" and record["metrics"]["deduplicated_from"] == original
    view = client.get(f"/lectures/{copy}/flashcards")[1]
    assert view["status"] == "ready" and view["cards"] == client.get(f"/lectures/{original}/flashcards")[1]["cards"]
    # The cards were copied; only the two other lectures paid for their own cards.
    assert len(bedrock_runtime.flashcard_requests()) == cards_written + len(busy)
    assert client.get(f"/lectures/{copy}/quizzes/{quiz_id}")[1]["status"] == "ready"
    assert keys.lecture_key(user_id, copy) in s3.objects
