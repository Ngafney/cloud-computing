"""The processing function's study-tool jobs: flashcards at the end of processing, and
the asynchronous `flashcards` and `quiz` job messages started by the API."""
import json
import time

import pytest

from conftest import Pipeline, make_pdf
from fakes import FakeContext, client_error
from study_fixtures import (CALL_COST, api, bedrock_runtime, completed_lecture,  # noqa: F401
                            mc_question, processor, quiz_reply, stored_quiz)
from studypartner import storage as keys
from studypartner.bedrock import BUDGET_MESSAGE, BedrockClient
from studypartner.config import Config
from studypartner.errors import TransientError
from studypartner.handlers import process as process_module
from studypartner.handlers.process import Processor
from studypartner.invoker import LambdaInvoker
from studypartner.study import generate, jobs
from studypartner.study.jobs import StudyJobs
from studypartner.study.settings import StudySettings
from studypartner.study.store import flashcards_key, quiz_key
from studypartner.util import today_utc

API_METRIC_KEYS = {
    "text_slides", "multimodal_slides", "input_tokens", "output_tokens", "model_invocations",
    "inference_ms", "retries", "estimated_cost_usd", "processing_ms", "model_id", "deduplicated_from",
}


@pytest.fixture
def build(storage, repo, bedrock_runtime, lambda_client, s3):
    """A pipeline with the study tools on and a custom configuration."""
    def _build(settings=None, **overrides) -> Pipeline:
        cfg = Config(data_bucket="test-bucket", process_function_name="test-process", **overrides)
        bedrock = BedrockClient(cfg, repo, client=bedrock_runtime, sleep=lambda s: None, jitter=lambda: 0.0)
        processor = Processor(cfg, storage, repo, bedrock,
                              LambdaInvoker(cfg.process_function_name, client=lambda_client))
        StudyJobs.attach(processor, settings or StudySettings())
        return Pipeline(processor, lambda_client, storage, s3)

    return _build


def record(repo, client, lecture_id):
    return repo.get_lecture(client.user["user_id"], lecture_id)


def cards_of(s3, client, lecture_id):
    return s3.json(flashcards_key(client.user["user_id"], lecture_id))


def flashcards_message(client, lecture_id):
    return {"type": "flashcards", "user_id": client.user["user_id"], "lecture_id": lecture_id}


def new_quiz(client, lecture_id, **body):
    status, payload = client.post(f"/lectures/{lecture_id}/quizzes", {"difficulty": "medium", "count": 5, **body})
    assert status == 202, payload
    return payload["quiz_id"]


# --- flashcards at the end of processing ---------------------------------------------------

def test_new_lectures_get_flashcards_right_after_the_study_guide(pipeline, course, s3, repo, bedrock_runtime,
                                                                 cfg, capsys):
    client, course_id = course
    lecture = pipeline.upload(client, course_id, make_pdf(["text", "math", "text"]), title="Supply and demand")
    lecture_id = lecture["lecture_id"]
    pipeline.start(client, lecture_id)
    assert [m["type"] for m in pipeline.drain()] == ["batch", "finalize"]          # no extra invocation

    document = cards_of(s3, client, lecture_id)
    assert set(document) == {"lecture_id", "cards", "generated_at", "model_id"}
    assert len(document["cards"]) == 15 and document["model_id"] == cfg.text_model_id
    assert {n for c in document["cards"] for n in c["slide_numbers"]} == {1, 2, 3}

    stored = record(repo, client, lecture_id)
    assert stored["status"] == "completed" and stored["lease"] is None
    assert stored["flashcards_status"] == "ready" and stored["flashcards_error"] is None

    # The model calls, in order: three slides, the study guide, then the flashcards.
    assert len(bedrock_runtime.requests) == 5
    assert bedrock_runtime.flashcard_requests() == [bedrock_runtime.requests[-1]]
    assert "# Study Guide: Test lecture" in bedrock_runtime.prompt_text(bedrock_runtime.requests[-1])

    # Study-tool usage is kept apart from the processing metrics (SPEC 13 comparison stays clean) ...
    metrics = stored["metrics"]
    assert metrics["model_invocations"] == 4 and metrics["estimated_cost_usd"] == pytest.approx(4 * CALL_COST)
    assert metrics["study_tools"] == {
        "input_tokens": 1000, "output_tokens": 500, "model_invocations": 1, "retries": 0,
        "inference_ms": metrics["study_tools"]["inference_ms"],
        "estimated_cost_usd": pytest.approx(CALL_COST), "flashcards_generations": 1,
    }
    # ... the API's Lecture object is unchanged, and the daily budget counts every call.
    # (slide awareness adds skipped_slides / incremental_slides to the public metrics)
    assert set(client.get(f"/lectures/{lecture_id}")[1]["metrics"]) == API_METRIC_KEYS | {"skipped_slides", "incremental_slides"}
    assert repo.get_daily_spend(today_utc()) == pytest.approx(5 * CALL_COST)

    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    (written,) = [line for line in lines if line["event"] == "flashcards_written"]
    assert written["cards"] == 15 and written["model_calls"] == 1 and written["copied"] is False
    assert "Why does idea" not in json.dumps(lines)                              # no card text in the logs


def test_processing_is_unchanged_when_the_cards_are_switched_off(build, course, s3, repo, bedrock_runtime):
    client, course_id = course
    pipeline = build(settings=StudySettings(flashcards_on_finalize=False))
    lecture = pipeline.process(client, course_id, make_pdf(["text", "text"]))
    assert record(repo, client, lecture["lecture_id"])["status"] == "completed"
    assert bedrock_runtime.flashcard_requests() == []
    assert flashcards_key(client.user["user_id"], lecture["lecture_id"]) not in s3.objects
    assert client.get(f"/lectures/{lecture['lecture_id']}/flashcards")[1]["status"] == "not_generated"


def test_a_flashcard_failure_never_fails_the_lecture(pipeline, course, s3, repo, bedrock_runtime, cfg, capsys):
    client, course_id = course
    bedrock_runtime.flashcard_replies.extend(["this is not JSON", '{"cards": []}'])
    lecture = pipeline.process(client, course_id, make_pdf(["text", "text"]))
    lecture_id = lecture["lecture_id"]

    stored = record(repo, client, lecture_id)
    assert stored["status"] == "completed" and stored["error_message"] is None and stored["lease"] is None
    assert stored["flashcards_status"] == "failed"
    assert stored["flashcards_error"] == generate.FLASHCARDS_FAILED_MESSAGE
    assert flashcards_key(client.user["user_id"], lecture_id) not in s3.objects
    assert stored["metrics"]["study_tools"]["model_invocations"] == 1 + cfg.json_max_retries
    assert stored["metrics"]["study_tools"]["retries"] == 1
    assert '"event":"flashcards_failed"' in capsys.readouterr().out
    assert client.get(f"/lectures/{lecture_id}/study-guide")[0] == 200            # everything else is there

    status, view = client.get(f"/lectures/{lecture_id}/flashcards")
    assert view["status"] == "failed" and view["cards"] == [] and "try again" in view["error_message"]
    # The student asks again from the Flashcards tab, and this time the model behaves.
    assert client.post(f"/lectures/{lecture_id}/flashcards")[0] == 202
    assert pipeline.drain() == [flashcards_message(client, lecture_id)]
    status, view = client.get(f"/lectures/{lecture_id}/flashcards")
    assert view["status"] == "ready" and len(view["cards"]) == 10 and view["error_message"] is None


def test_the_daily_budget_stops_the_cards_but_not_the_lecture(build, course, repo, bedrock_runtime):
    client, course_id = course
    pipeline = build(daily_budget_usd=3.5 * CALL_COST)                 # enough for 3 slides and the guide
    lecture = pipeline.process(client, course_id, make_pdf(["text", "text", "text"]))
    stored = record(repo, client, lecture["lecture_id"])
    assert stored["status"] == "completed"
    assert stored["flashcards_status"] == "failed" and stored["flashcards_error"] == BUDGET_MESSAGE
    assert bedrock_runtime.flashcard_requests() == [] and "study_tools" not in stored["metrics"]


def test_cards_move_to_their_own_invocation_when_time_is_short(pipeline, course, repo, bedrock_runtime):
    client, course_id = course
    lecture = pipeline.upload(client, course_id, make_pdf(["text", "text"]))
    lecture_id = lecture["lecture_id"]
    pipeline.start(client, lecture_id)
    assert pipeline.step()["type"] == "batch"
    # finalize: plenty of time for the study guide, then only 100 s left (a model call needs more).
    assert pipeline.step(FakeContext(remaining_ms=[300_000, 300_000, 100_000]))["type"] == "finalize"

    stored = record(repo, client, lecture_id)
    assert stored["status"] == "completed" and stored["flashcards_status"] == "generating"
    assert bedrock_runtime.flashcard_requests() == []
    assert client.get(f"/lectures/{lecture_id}/flashcards")[1]["status"] == "generating"
    assert pipeline.lambda_client.pending == [flashcards_message(client, lecture_id)]

    pipeline.step()
    assert record(repo, client, lecture_id)["flashcards_status"] == "ready"
    assert len(bedrock_runtime.flashcard_requests()) == 1 and pipeline.lambda_client.pending == []


def test_a_temporary_model_problem_at_the_end_of_processing_is_retried_separately(pipeline, course, repo,
                                                                                bedrock_runtime, cfg):
    client, course_id = course
    throttled = [client_error("ThrottlingException", 429) for _ in range(1 + cfg.bedrock_max_retries)]
    bedrock_runtime.flashcard_replies.extend(throttled)
    lecture = pipeline.upload(client, course_id, make_pdf(["text", "text"]))
    lecture_id = lecture["lecture_id"]
    pipeline.start(client, lecture_id)
    delivered = [pipeline.step()["type"], pipeline.step()["type"]]
    assert delivered == ["batch", "finalize"]
    stored = record(repo, client, lecture_id)
    assert stored["status"] == "completed" and stored["flashcards_status"] == "generating"
    assert stored["lease"] is None and (stored.get("attempts") or {}) == {}       # finalize itself did not fail
    assert pipeline.drain() == [flashcards_message(client, lecture_id)]
    assert record(repo, client, lecture_id)["flashcards_status"] == "ready"


# --- the "flashcards" job --------------------------------------------------------------------

@pytest.fixture
def lecture_without_cards(pipeline, course):
    client, course_id = course
    return client, completed_lecture(pipeline, client, course_id, flashcards=False)


def test_the_flashcards_job_generates_once(pipeline, lecture_without_cards, s3, repo, bedrock_runtime):
    client, lecture_id = lecture_without_cards
    calls = len(bedrock_runtime.requests)
    message = flashcards_message(client, lecture_id)
    assert pipeline.processor.handle(message, FakeContext()) == {"handled": 1}
    assert len(bedrock_runtime.requests) == calls + 1
    first = cards_of(s3, client, lecture_id)
    assert record(repo, client, lecture_id)["flashcards_status"] == "ready"

    # A duplicate event (Lambda delivers at least once) costs nothing and changes nothing.
    pipeline.processor.handle(message, FakeContext())
    pipeline.processor.handle({**message, "extra": "ignored"}, FakeContext())
    assert len(bedrock_runtime.requests) == calls + 1 and cards_of(s3, client, lecture_id) == first
    assert record(repo, client, lecture_id)["metrics"]["study_tools"]["flashcards_generations"] == 1


def test_the_flashcards_job_gives_up_after_three_failed_runs(pipeline, lecture_without_cards, repo,
                                                             bedrock_runtime, cfg, capsys):
    client, lecture_id = lecture_without_cards
    bedrock_runtime.flashcard_replies.extend([RuntimeError("boom with document text")] * 3)
    message, context = flashcards_message(client, lecture_id), FakeContext(request_id="same-event")
    for attempt in (1, 2):
        with pytest.raises(RuntimeError):                          # Lambda will retry the event
            pipeline.processor.handle(message, context)
        stored = record(repo, client, lecture_id)
        assert stored["flashcards_attempts"] == attempt and stored["flashcards_status"] == "generating"
        assert stored["lease"] is None
    assert pipeline.processor.handle(message, context) == {"handled": 1}          # third failure: stop
    stored = record(repo, client, lecture_id)
    assert stored["flashcards_status"] == "failed" and stored["flashcards_error"] == jobs.RETRIES_MESSAGE
    assert stored["status"] == "completed" and (stored.get("attempts") or {}) == {}
    logged = capsys.readouterr().out
    assert '"stage":"flashcards"' in logged and "boom with document text" not in logged


def test_the_flashcards_job_waits_while_the_lecture_is_busy(pipeline, lecture_without_cards, repo,
                                                           bedrock_runtime, capsys):
    client, lecture_id = lecture_without_cards
    calls = len(bedrock_runtime.requests)
    repo.acquire_lease(client.user["user_id"], lecture_id, "another-invocation", 300)
    with pytest.raises(TransientError):                            # delivered again later by Lambda
        pipeline.processor.handle(flashcards_message(client, lecture_id), FakeContext())
    assert len(bedrock_runtime.requests) == calls and '"event":"lecture_busy"' in capsys.readouterr().out
    assert record(repo, client, lecture_id).get("flashcards_attempts") is None    # waiting is not a failure


def test_flashcards_jobs_for_missing_or_unfinished_lectures_do_nothing(pipeline, course, repo, bedrock_runtime):
    client, course_id = course
    lecture = pipeline.upload(client, course_id, make_pdf(["text"]))
    pipeline.start(client, lecture["lecture_id"])                   # status: processing
    for lecture_id in (lecture["lecture_id"], "00000000-0000-4000-8000-00000000dead"):
        assert pipeline.processor.handle(flashcards_message(client, lecture_id), FakeContext()) == {"handled": 1}
    assert bedrock_runtime.requests == []
    assert record(repo, client, lecture["lecture_id"]).get("flashcards_status") is None
    assert record(repo, client, lecture["lecture_id"])["lease"] is None


def test_a_duplicate_upload_reuses_the_cards_of_the_first_lecture(pipeline, course, s3, repo, bedrock_runtime):
    client, course_id = course
    pdf = make_pdf(["text", "math"])
    first = pipeline.process(client, course_id, pdf, title="Week 1")
    second = pipeline.process(client, course_id, pdf, title="Week 1 again")
    assert record(repo, client, second["lecture_id"])["metrics"]["deduplicated_from"] == first["lecture_id"]
    calls = len(bedrock_runtime.requests)

    assert client.get(f"/lectures/{second['lecture_id']}/flashcards")[1]["status"] == "not_generated"
    assert client.post(f"/lectures/{second['lecture_id']}/flashcards")[0] == 202
    pipeline.drain()
    status, view = client.get(f"/lectures/{second['lecture_id']}/flashcards")
    assert view["status"] == "ready" and view["cards"] == cards_of(s3, client, first["lecture_id"])["cards"]
    assert len(bedrock_runtime.requests) == calls                   # copied: no AI cost
    assert "study_tools" not in record(repo, client, second["lecture_id"])["metrics"]


def test_a_lecture_deleted_while_its_cards_are_written_leaves_nothing_behind(pipeline, lecture_without_cards, s3,
                                                                             monkeypatch):
    client, lecture_id = lecture_without_cards
    prefix = keys.lecture_prefix(client.user["user_id"], lecture_id)
    real = generate.generate_flashcards

    def delete_meanwhile(*args, **kwargs):
        cards = real(*args, **kwargs)
        assert client.delete(f"/lectures/{lecture_id}")[0] == 204
        return cards

    monkeypatch.setattr(generate, "generate_flashcards", delete_meanwhile)
    pipeline.processor.handle(flashcards_message(client, lecture_id), FakeContext())
    assert s3.keys(prefix) == []


# --- the "quiz" job --------------------------------------------------------------------------

@pytest.fixture
def lecture(pipeline, course):
    client, course_id = course
    return client, completed_lecture(pipeline, client, course_id)


def test_a_quiz_is_written_by_the_processing_function(pipeline, lecture, s3, repo, bedrock_runtime, cfg, capsys):
    client, lecture_id = lecture
    calls = len(bedrock_runtime.requests)
    quiz_id = new_quiz(client, lecture_id, difficulty="hard", count=6, types=["multiple_choice", "computational"])
    assert len(bedrock_runtime.requests) == calls                   # the API never calls the model
    (message,) = pipeline.lambda_client.pending
    assert message == {"type": "quiz", "user_id": client.user["user_id"], "lecture_id": lecture_id,
                       "quiz_id": quiz_id}
    assert stored_quiz(s3, client, lecture_id, quiz_id)["status"] == "generating"

    pipeline.step()
    quiz = stored_quiz(s3, client, lecture_id, quiz_id)
    assert quiz["status"] == "ready" and quiz["count"] == 6 and quiz["requested_count"] == 6
    assert quiz["job_lease"] is None and quiz["model_id"] == cfg.text_model_id and quiz["generated_at"]
    assert [q["question_id"] for q in quiz["questions"]] == [f"q{n:02d}" for n in range(1, 7)]
    assert sorted({q["type"] for q in quiz["questions"]}) == ["computational", "multiple_choice"]
    assert all("answer" in q and "explanation" in q for q in quiz["questions"])   # stored with the answers
    (request,) = bedrock_runtime.quiz_requests()
    text = bedrock_runtime.prompt_text(request)
    assert 'at difficulty "hard"' in text and "Allowed question types: multiple_choice, computational." in text
    assert "### Slide 1: Topic 1" in text and "# Study Guide: Test lecture" in text

    tools = record(repo, client, lecture_id)["metrics"]["study_tools"]
    assert tools["quiz_generations"] == 1 and tools["flashcards_generations"] == 1
    assert tools["model_invocations"] == 2 and tools["estimated_cost_usd"] == pytest.approx(2 * CALL_COST)
    assert record(repo, client, lecture_id)["metrics"]["model_invocations"] == 4   # processing metrics untouched
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    (written,) = [line for line in lines if line["event"] == "quiz_written"]
    assert written["questions"] == 6 and written["requested"] == 6 and written["difficulty"] == "hard"
    assert "Which statement about topic" not in json.dumps(lines)   # no question text in the logs

    # A duplicate event changes nothing and costs nothing.
    pipeline.processor.handle(message, FakeContext())
    assert len(bedrock_runtime.quiz_requests()) == 1 and stored_quiz(s3, client, lecture_id, quiz_id) == quiz


def test_only_one_invocation_writes_a_quiz(pipeline, lecture, s3, storage, bedrock_runtime, capsys):
    client, lecture_id = lecture
    quiz_id = new_quiz(client, lecture_id)
    key = quiz_key(client.user["user_id"], lecture_id, quiz_id)
    document = s3.json(key)
    document["job_lease"] = {"owner": "another-invocation", "expires_at": time.time() + 200}
    storage.put_json(key, document)
    with pytest.raises(TransientError):
        pipeline.step()
    assert bedrock_runtime.quiz_requests() == [] and '"event":"quiz_busy"' in capsys.readouterr().out

    document["job_lease"] = {"owner": "crashed-invocation", "expires_at": time.time() - 1}   # an expired lease
    storage.put_json(key, document)
    pipeline.processor.handle(pipeline.invocations[-1], FakeContext())
    assert s3.json(key)["status"] == "ready"


def test_an_unusable_model_reply_fails_the_quiz_not_the_lecture(pipeline, lecture, s3, repo, bedrock_runtime):
    client, lecture_id = lecture
    quiz_id = new_quiz(client, lecture_id)
    bedrock_runtime.quiz_replies.extend(["no json", quiz_reply([mc_question(1, answer="not a choice")])])
    pipeline.step()
    quiz = stored_quiz(s3, client, lecture_id, quiz_id)
    assert quiz["status"] == "failed" and quiz["error_message"] == generate.QUIZ_FAILED_MESSAGE
    assert quiz["questions"] == [] and quiz["job_lease"] is None
    assert record(repo, client, lecture_id)["status"] == "completed"
    status, view = client.get(f"/lectures/{lecture_id}/quizzes/{quiz_id}")
    assert view["status"] == "failed" and view["questions"] == [] and "try again" in view["error_message"].lower()
    assert record(repo, client, lecture_id)["metrics"]["study_tools"]["model_invocations"] == 3   # cards + 2 tries


def test_the_daily_budget_fails_a_quiz_with_a_clear_message(pipeline, lecture, s3, repo, bedrock_runtime, cfg):
    client, lecture_id = lecture
    quiz_id = new_quiz(client, lecture_id)
    repo.add_daily_spend(today_utc(), cfg.daily_budget_usd)
    pipeline.step()
    quiz = stored_quiz(s3, client, lecture_id, quiz_id)
    assert quiz["status"] == "failed" and quiz["error_message"] == BUDGET_MESSAGE
    assert bedrock_runtime.quiz_requests() == []


def test_a_retried_quiz_job_keeps_the_questions_it_already_paid_for(pipeline, lecture, s3, bedrock_runtime):
    client, lecture_id = lecture
    quiz_id = new_quiz(client, lecture_id, count=20, types=["multiple_choice"])
    first_ten = quiz_reply([mc_question(100 + n) for n in range(10)])
    bedrock_runtime.quiz_replies.extend([first_ten, RuntimeError("connection reset")])
    context = FakeContext(request_id="quiz-event")
    with pytest.raises(RuntimeError):
        pipeline.step(context)
    quiz = stored_quiz(s3, client, lecture_id, quiz_id)
    assert quiz["status"] == "generating" and len(quiz["questions"]) == 10
    assert quiz["attempts_failed"] == 1 and quiz["job_lease"] is None
    status, view = client.get(f"/lectures/{lecture_id}/quizzes/{quiz_id}")
    assert view["status"] == "generating" and view["questions"] == []          # nothing leaks while it is unfinished

    pipeline.processor.handle(pipeline.invocations[-1], context)                # Lambda's retry
    quiz = stored_quiz(s3, client, lecture_id, quiz_id)
    assert quiz["status"] == "ready" and quiz["count"] == 20
    assert [q["prompt"] for q in quiz["questions"][:10]] == [f"Which statement about topic {100 + n} is correct?"
                                                           for n in range(10)]
    assert len(bedrock_runtime.quiz_requests()) == 3                             # 10 + failed call + the other 10
    # 10 still missing + a margin of 3 for questions that get thrown away
    assert "Write exactly 13 practice questions" in bedrock_runtime.prompt_text(bedrock_runtime.quiz_requests()[-1])


def test_a_quiz_job_that_keeps_crashing_is_marked_failed(pipeline, lecture, s3, bedrock_runtime, cfg):
    client, lecture_id = lecture
    quiz_id = new_quiz(client, lecture_id)
    bedrock_runtime.quiz_replies.extend([RuntimeError("boom")] * cfg.max_attempts)
    message = pipeline.lambda_client.pending.pop(0)
    for _ in range(cfg.max_attempts - 1):
        with pytest.raises(RuntimeError):
            pipeline.processor.handle(message, FakeContext())
    assert pipeline.processor.handle(message, FakeContext()) == {"handled": 1}
    quiz = stored_quiz(s3, client, lecture_id, quiz_id)
    assert quiz["status"] == "failed" and quiz["error_message"] == jobs.RETRIES_MESSAGE
    assert quiz["attempts_failed"] == cfg.max_attempts


def test_quiz_jobs_for_deleted_quizzes_or_lectures_do_nothing(pipeline, lecture, s3, bedrock_runtime):
    client, lecture_id = lecture
    quiz_id = new_quiz(client, lecture_id)
    message = pipeline.lambda_client.pending.pop(0)
    pipeline.processor.handle({**message, "quiz_id": "00000000-0000-4000-8000-00000000dead"}, FakeContext())
    assert client.delete(f"/lectures/{lecture_id}")[0] == 204
    pipeline.processor.handle(message, FakeContext())
    assert bedrock_runtime.quiz_requests() == []
    assert s3.keys(keys.lecture_prefix(client.user["user_id"], lecture_id)) == []   # nothing was re-created
    assert quiz_key(client.user["user_id"], lecture_id, quiz_id) not in s3.objects


# --- messages and wiring ------------------------------------------------------------------------

@pytest.mark.parametrize("event", [
    {"type": "flashcards", "user_id": "u-1"},
    {"type": "flashcards", "user_id": "../../etc", "lecture_id": "l-1"},
    {"type": "quiz", "user_id": "u-1", "lecture_id": "l-1"},
    {"type": "quiz", "user_id": "u-1", "lecture_id": "l-1", "quiz_id": "a/b"},
    {"type": "tutor", "user_id": "u-1", "lecture_id": "l-1"},
    {"type": ["flashcards"], "user_id": "u-1", "lecture_id": "l-1"},
    "flashcards", None, [],
])
def test_malformed_job_messages_are_ignored(pipeline, bedrock_runtime, event, capsys):
    assert jobs.parse_message(event) is None
    assert pipeline.processor.handle(event, FakeContext()) == {"handled": 0}
    assert bedrock_runtime.requests == [] and '"event":"ignored_event"' in capsys.readouterr().out


def test_job_messages_keep_only_the_expected_fields():
    assert jobs.parse_message({"type": "quiz", "user_id": "u-1", "lecture_id": "l-1", "quiz_id": "q-1",
                               "start": 5, "admin": True}) == \
        {"type": "quiz", "user_id": "u-1", "lecture_id": "l-1", "quiz_id": "q-1"}
    assert jobs.parse_message({"type": "flashcards", "user_id": "u-1", "lecture_id": "l-1", "quiz_id": "x"}) == \
        {"type": "flashcards", "user_id": "u-1", "lecture_id": "l-1"}


def test_study_jobs_are_ignored_while_the_tools_are_switched_off(cfg, storage, repo, bedrock, lambda_client,
                                                                 bedrock_runtime, capsys):
    plain = Processor(cfg, storage, repo, bedrock, LambdaInvoker(cfg.process_function_name, client=lambda_client))
    assert plain.study is None
    assert plain.handle({"type": "flashcards", "user_id": "u-1", "lecture_id": "l-1"}, FakeContext()) == {"handled": 0}
    assert bedrock_runtime.requests == [] and '"reason":"unknown_shape"' in capsys.readouterr().out


def test_the_lambda_wiring_switches_the_study_tools_on(monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.setenv("FLASHCARDS_ON_FINALIZE", "false")
    monkeypatch.setenv("MAX_QUIZZES_PER_DAY", "3")
    built = process_module.build_processor(Config(data_bucket="b", process_function_name="p"))
    assert isinstance(built.study, StudyJobs) and built.study.bedrock is built.bedrock
    assert built.study.settings.flashcards_on_finalize is False and built.study.settings.max_quizzes_per_day == 3
    assert StudySettings.from_env({}) == StudySettings()
    assert StudySettings.from_env({"QUIZ_MAX_OUTPUT_TOKENS": "abc", "FLASHCARDS_MAX": " 20 "}).flashcards_max == 20
