"""Flashcard and practice-quiz endpoints: shapes from docs/API.md, ownership, hidden answers,
deterministic grading and limits."""
import json

import pytest

from conftest import make_pdf
from fakes import client_error
from study_fixtures import (api, bedrock_runtime, completed_lecture, computational_question,  # noqa: F401
                            conceptual_question, mc_question, processor, quiz_reply, short_question,
                            stored_quiz, tf_question)
from studypartner import storage as keys
from studypartner.study import routes
from studypartner.study.settings import StudySettings
from studypartner.study.store import flashcards_key, flashcards_progress_key, quiz_counter_key, quizzes_prefix
from studypartner.util import today_utc

FLASHCARD_KEYS = {"status", "cards", "generated_at", "model_id", "progress", "error_message"}
CARD_KEYS = {"card_id", "front", "back", "type", "slide_numbers"}
QUIZ_SUMMARY_KEYS = {"quiz_id", "status", "difficulty", "count", "types", "created_at", "attempt_count",
                     "best_score", "error_message", "requested_count"}
QUIZ_KEYS = QUIZ_SUMMARY_KEYS | {"lecture_id", "generated_at", "model_id", "submitted", "questions", "result"}
PUBLIC_QUESTION_KEYS = {"question_id", "type", "prompt", "choices", "slide_numbers", "difficulty"}
HIDDEN_QUESTION_KEYS = {"answer", "explanation", "rubric", "tolerance", "computation"}
RESULT_KEYS = {"quiz_id", "attempt_id", "submitted_at", "score", "self_grade_required", "results"}
SCORE_KEYS = {"correct", "incorrect", "pending", "total", "percent"}
MISSING = "00000000-0000-4000-8000-00000000dead"


def error_of(payload):
    assert set(payload) == {"error"} and set(payload["error"]) == {"code", "message"}
    assert payload["error"]["message"]
    return payload["error"]["code"]


@pytest.fixture
def lecture(pipeline, course):
    """A completed lecture whose flashcards were made at the end of processing: (client, lecture_id)."""
    client, course_id = course
    return client, completed_lecture(pipeline, client, course_id)


@pytest.fixture
def bare_lecture(pipeline, course):
    """A completed lecture without flashcards (like one processed before the feature existed)."""
    client, course_id = course
    return client, completed_lecture(pipeline, client, course_id, flashcards=False)


def scripted_quiz(pipeline, bedrock_runtime, client, lecture_id, questions, **body):
    """Create a quiz whose questions are exactly `questions` (as the model would return them)."""
    bedrock_runtime.quiz_replies.append(quiz_reply(questions))
    status, payload = client.post(f"/lectures/{lecture_id}/quizzes",
                                  {"difficulty": "medium", "count": max(5, len(questions)), **body})
    assert status == 202, payload
    pipeline.drain()
    return payload["quiz_id"]


FIVE_KINDS = [mc_question(1), tf_question(2, answer=False), computational_question(3), short_question(4),
              conceptual_question(5)]


# --- flashcards: reading ----------------------------------------------------------------------

def test_flashcards_of_a_processed_lecture(lecture, cfg):
    client, lecture_id = lecture
    status, view = client.get(f"/lectures/{lecture_id}/flashcards")
    assert status == 200 and set(view) == FLASHCARD_KEYS
    assert view["status"] == "ready" and view["model_id"] == cfg.text_model_id and view["generated_at"].endswith("Z")
    assert view["progress"] == {} and view["error_message"] is None
    assert len(view["cards"]) == 15 and all(set(card) == CARD_KEYS for card in view["cards"])
    assert [card["card_id"] for card in view["cards"]][:2] == ["c01", "c02"]
    assert all(card["type"] in ("concept", "definition", "formula", "application", "comparison")
               for card in view["cards"])
    assert all(card["slide_numbers"] and set(card["slide_numbers"]) <= {1, 2, 3} for card in view["cards"])
    assert "$E = mc^2$" in view["cards"][0]["back"]


def test_flashcards_can_be_generated_for_an_existing_lecture(pipeline, bare_lecture, bedrock_runtime, repo):
    client, lecture_id = bare_lecture
    calls = len(bedrock_runtime.requests)
    status, view = client.get(f"/lectures/{lecture_id}/flashcards")
    assert status == 200 and set(view) == FLASHCARD_KEYS
    assert view == {"status": "not_generated", "cards": [], "generated_at": None, "model_id": "",
                    "progress": {}, "error_message": None}

    status, view = client.post(f"/lectures/{lecture_id}/flashcards")          # no body needed
    assert status == 202 and set(view) == FLASHCARD_KEYS and view["status"] == "generating" and view["cards"] == []
    assert pipeline.lambda_client.pending == [
        {"type": "flashcards", "user_id": client.user["user_id"], "lecture_id": lecture_id}]
    assert len(bedrock_runtime.requests) == calls                             # the API never calls the model

    # Asking again while it runs returns the current state and starts nothing.
    assert client.post(f"/lectures/{lecture_id}/flashcards", {"anything": 1})[0] == 202
    assert client.get(f"/lectures/{lecture_id}/flashcards")[1]["status"] == "generating"
    assert len(pipeline.lambda_client.pending) == 1

    pipeline.drain()
    status, view = client.get(f"/lectures/{lecture_id}/flashcards")
    assert view["status"] == "ready" and len(view["cards"]) == 15
    # ... and once they exist, POST is a no-op that returns them.
    status, again = client.post(f"/lectures/{lecture_id}/flashcards")
    assert status == 200 and again == view and pipeline.lambda_client.pending == []
    assert len(bedrock_runtime.requests) == calls + 1


def test_study_tools_need_a_lecture_whose_pdf_has_arrived(pipeline, course):
    client, course_id = course
    lecture = pipeline.upload(client, course_id, make_pdf(["text"]))
    lecture_id = lecture["lecture_id"]
    assert client.get(f"/lectures/{lecture_id}/flashcards")[1]["status"] == "not_generated"
    status, payload = client.post(f"/lectures/{lecture_id}/flashcards")
    assert status == 409 and error_of(payload) == "lecture_not_ready"
    status, payload = client.post(f"/lectures/{lecture_id}/quizzes", {"difficulty": "easy", "count": 5})
    assert status == 409 and error_of(payload) == "lecture_not_ready"
    assert pipeline.lambda_client.pending == []


def test_a_generation_that_never_finished_can_be_started_again(pipeline, bare_lecture, repo, api):
    client, lecture_id = bare_lecture
    assert client.post(f"/lectures/{lecture_id}/flashcards")[0] == 202
    pipeline.lambda_client.pending.clear()                                   # the job was lost
    repo.update_lecture(client.user["user_id"], lecture_id, {"flashcards_requested_at": "2020-01-01T00:00:00.000Z"})
    status, view = client.get(f"/lectures/{lecture_id}/flashcards")
    assert view["status"] == "failed" and view["error_message"] == routes.FLASHCARDS_STALE_MESSAGE
    status, view = client.post(f"/lectures/{lecture_id}/flashcards")
    assert status == 202 and view["status"] == "generating" and len(pipeline.lambda_client.pending) == 1
    pipeline.drain()
    assert client.get(f"/lectures/{lecture_id}/flashcards")[1]["status"] == "ready"


def test_a_job_that_cannot_be_started_is_reported_and_can_be_retried(pipeline, bare_lecture, s3):
    client, lecture_id = bare_lecture
    pipeline.lambda_client.fail_next.append(client_error("ServiceException", 500, "Invoke"))
    status, payload = client.post(f"/lectures/{lecture_id}/flashcards")
    assert status == 503 and error_of(payload) == "try_again"
    status, view = client.get(f"/lectures/{lecture_id}/flashcards")
    assert view["status"] == "failed" and view["error_message"] == routes.START_FAILED_MESSAGE
    assert client.post(f"/lectures/{lecture_id}/flashcards")[0] == 202

    pipeline.lambda_client.fail_next.append(client_error("ServiceException", 500, "Invoke"))
    status, payload = client.post(f"/lectures/{lecture_id}/quizzes", {"difficulty": "easy", "count": 5})
    assert status == 503 and error_of(payload) == "try_again"
    (quiz,) = client.get(f"/lectures/{lecture_id}/quizzes")[1]["quizzes"]
    assert quiz["status"] == "failed" and quiz["error_message"] == routes.START_FAILED_MESSAGE


# --- flashcards: progress -------------------------------------------------------------------

def test_flashcard_progress_is_saved_per_card(lecture, s3):
    client, lecture_id = lecture
    path = f"/lectures/{lecture_id}/flashcards/progress"
    assert client.call("PUT", path, {"card_id": "c01", "state": "known"}) == (200, {"progress": {"c01": "known"}})
    assert client.call("PUT", path, {"card_id": "c02", "state": "review"})[1] == \
        {"progress": {"c01": "known", "c02": "review"}}
    assert client.call("PUT", path, {"card_id": "c01", "state": "review"})[1]["progress"]["c01"] == "review"
    assert client.call("PUT", path, {"card_id": "c02", "state": None})[1] == {"progress": {"c01": "review"}}
    assert client.call("PUT", path, {"card_id": "c03"})[1] == {"progress": {"c01": "review"}}      # clearing twice is fine
    assert client.get(f"/lectures/{lecture_id}/flashcards")[1]["progress"] == {"c01": "review"}
    stored = s3.json(flashcards_progress_key(client.user["user_id"], lecture_id))
    assert stored["progress"] == {"c01": "review"} and stored["updated_at"].endswith("Z")


@pytest.mark.parametrize("body", [{}, {"state": "known"}, {"card_id": 5, "state": "known"},
                                  {"card_id": "c01", "state": "mastered"}, {"card_id": "c01", "state": True},
                                  {"card_id": "../x", "state": "known"}, {"card_id": "", "state": None}])
def test_flashcard_progress_validation(lecture, body):
    client, lecture_id = lecture
    status, payload = client.call("PUT", f"/lectures/{lecture_id}/flashcards/progress", body)
    assert status == 400 and error_of(payload) == "validation_error"


def test_flashcard_progress_needs_existing_cards(lecture, bare_lecture):
    client, lecture_id = lecture
    status, payload = client.call("PUT", f"/lectures/{lecture_id}/flashcards/progress",
                                  {"card_id": "c99", "state": "known"})
    assert status == 404 and error_of(payload) == "card_not_found"
    status, payload = client.call("PUT", f"/lectures/{bare_lecture[1]}/flashcards/progress",
                                  {"card_id": "c01", "state": "known"})
    assert status == 404 and error_of(payload) == "flashcards_not_ready"
    status, payload = client.call("PUT", f"/lectures/{lecture_id}/flashcards/progress", "{broken")
    assert status == 400 and error_of(payload) == "invalid_json"


def test_two_progress_updates_at_the_same_time_are_both_kept(lecture, s3, storage):
    client, lecture_id = lecture
    path = f"/lectures/{lecture_id}/flashcards/progress"
    client.call("PUT", path, {"card_id": "c01", "state": "known"})
    key = flashcards_progress_key(client.user["user_id"], lecture_id)

    def another_tab_writes_first(put_key):
        if put_key == key:
            document = s3.json(key)
            document["progress"]["c05"] = "review"
            storage.put_json(key, document)

    s3.before_put = another_tab_writes_first
    status, payload = client.call("PUT", path, {"card_id": "c02", "state": "known"})
    assert payload == {"progress": {"c01": "known", "c05": "review", "c02": "known"}}      # conditional write retried


# --- quizzes: creating ------------------------------------------------------------------------

@pytest.mark.parametrize("body", [
    {"difficulty": "extreme", "count": 5}, {"difficulty": 3, "count": 5}, {"difficulty": None, "count": 5},
    {"difficulty": "easy", "count": 4}, {"difficulty": "easy", "count": 21}, {"difficulty": "easy", "count": "10"},
    {"difficulty": "easy", "count": 7.5}, {"difficulty": "easy", "count": True},
    {"difficulty": "easy", "count": 5, "types": []}, {"difficulty": "easy", "count": 5, "types": "multiple_choice"},
    {"difficulty": "easy", "count": 5, "types": ["essay"]}, {"difficulty": "easy", "count": 5, "types": [1]},
])
def test_quiz_request_validation(pipeline, lecture, body):
    client, lecture_id = lecture
    status, payload = client.post(f"/lectures/{lecture_id}/quizzes", body)
    assert status == 400 and error_of(payload) == "validation_error"
    assert pipeline.lambda_client.pending == []
    assert client.get(f"/lectures/{lecture_id}/quizzes")[1] == {"quizzes": []}


def test_quiz_lifecycle_from_request_to_ready(pipeline, lecture, s3):
    client, lecture_id = lecture
    assert client.get(f"/lectures/{lecture_id}/quizzes") == (200, {"quizzes": []})
    status, created = client.post(f"/lectures/{lecture_id}/quizzes",
                                  {"difficulty": "hard", "count": 8, "types": ["true_false", "multiple_choice"]})
    assert status == 202 and set(created) == {"quiz_id", "status"} and created["status"] == "generating"
    quiz_id = created["quiz_id"]

    (summary,) = client.get(f"/lectures/{lecture_id}/quizzes")[1]["quizzes"]
    assert set(summary) == QUIZ_SUMMARY_KEYS
    assert summary == {"quiz_id": quiz_id, "status": "generating", "difficulty": "hard", "count": 8, "requested_count": 8,
                       "types": ["multiple_choice", "true_false"], "created_at": summary["created_at"],
                       "attempt_count": 0, "best_score": None, "error_message": None}
    status, view = client.get(f"/lectures/{lecture_id}/quizzes/{quiz_id}")
    assert status == 200 and set(view) == QUIZ_KEYS
    assert view["status"] == "generating" and view["questions"] == [] and view["result"] is None
    status, payload = client.post(f"/lectures/{lecture_id}/quizzes/{quiz_id}/submit", {"answers": {}})
    assert status == 409 and error_of(payload) == "quiz_not_ready"

    pipeline.drain()
    status, view = client.get(f"/lectures/{lecture_id}/quizzes/{quiz_id}")
    assert view["status"] == "ready" and view["count"] == 8 and len(view["questions"]) == 8
    assert view["submitted"] is False and view["result"] is None and view["lecture_id"] == lecture_id
    assert {q["type"] for q in view["questions"]} == {"multiple_choice", "true_false"}
    assert all(q["difficulty"] == "medium" or q["difficulty"] == "hard" for q in view["questions"])
    assert client.get(f"/lectures/{lecture_id}/quizzes")[1]["quizzes"][0]["status"] == "ready"


def test_defaults_are_medium_ten_questions_of_every_type(pipeline, lecture):
    client, lecture_id = lecture
    status, created = client.post(f"/lectures/{lecture_id}/quizzes", {})
    assert status == 202
    (summary,) = client.get(f"/lectures/{lecture_id}/quizzes")[1]["quizzes"]
    assert summary["difficulty"] == "medium" and summary["count"] == 10
    assert summary["types"] == ["multiple_choice", "true_false", "short_answer", "computational", "conceptual"]
    status, payload = client.post(f"/lectures/{lecture_id}/quizzes")            # a body is required
    assert status == 400 and error_of(payload) == "invalid_json"


def test_quizzes_are_listed_newest_first(pipeline, lecture, s3, storage):
    client, lecture_id = lecture
    ids = [client.post(f"/lectures/{lecture_id}/quizzes", {"difficulty": "easy", "count": 5})[1]["quiz_id"]
           for _ in range(3)]
    for index, quiz_id in enumerate(ids):                                      # give them distinct, known times
        key = quizzes_prefix(client.user["user_id"], lecture_id) + f"{quiz_id}.json"
        document = s3.json(key)
        document["created_at"] = f"2026-03-0{index + 1}T10:00:00.000Z"
        storage.put_json(key, document)
    listed = client.get(f"/lectures/{lecture_id}/quizzes")[1]["quizzes"]
    assert [quiz["quiz_id"] for quiz in listed] == list(reversed(ids))
    # They were "requested" long ago and never finished: shown as failed, not as generating forever.
    assert {quiz["status"] for quiz in listed} == {"failed"} and "took too long" in listed[0]["error_message"]
    assert client.get(f"/lectures/{lecture_id}/quizzes/{ids[0]}")[1]["status"] == "failed"


# --- quizzes: answers stay hidden until submission ------------------------------------------

def test_answers_are_hidden_until_the_quiz_is_submitted(pipeline, lecture, bedrock_runtime, s3):
    client, lecture_id = lecture
    quiz_id = scripted_quiz(pipeline, bedrock_runtime, client, lecture_id, FIVE_KINDS)
    stored = stored_quiz(s3, client, lecture_id, quiz_id)
    assert all("answer" in q and "explanation" in q for q in stored["questions"])        # the server has them

    status, view = client.get(f"/lectures/{lecture_id}/quizzes/{quiz_id}")
    assert [q["type"] for q in view["questions"]] == ["multiple_choice", "true_false", "computational",
                                                      "short_answer", "conceptual"]
    for question in view["questions"]:
        assert set(question) <= PUBLIC_QUESTION_KEYS and not set(question) & HIDDEN_QUESTION_KEYS
        assert ("choices" in question) == (question["type"] == "multiple_choice")
    body = json.dumps(view)
    for secret in ("0.161", "0.95*0.01", "law of demand", "Mentions limited resources", "Bayes' theorem",
                   "Scarcity means wants exceed"):
        assert secret not in body, secret
    (listed,) = client.get(f"/lectures/{lecture_id}/quizzes")[1]["quizzes"]
    assert set(listed) == QUIZ_SUMMARY_KEYS                                      # the list carries no questions at all

    client.post(f"/lectures/{lecture_id}/quizzes/{quiz_id}/submit", {"answers": {}})
    status, view = client.get(f"/lectures/{lecture_id}/quizzes/{quiz_id}")
    assert view["submitted"] is True and set(view["result"]) == RESULT_KEYS
    for question, original in zip(view["questions"], stored["questions"]):
        assert question["answer"] == original["answer"] and question["explanation"] == original["explanation"]
        assert "computation" not in question                                   # internal, never sent
    assert view["questions"][2]["tolerance"] == 0.01 and "rubric" in view["questions"][3]


# --- quizzes: grading -------------------------------------------------------------------------

def test_deterministic_grading_and_self_grading(pipeline, lecture, bedrock_runtime, s3):
    client, lecture_id = lecture
    quiz_id = scripted_quiz(pipeline, bedrock_runtime, client, lecture_id, FIVE_KINDS)
    stored = stored_quiz(s3, client, lecture_id, quiz_id)["questions"]
    right_choice = stored[0]["answer"]
    assert stored[0]["choices"][right_choice] == "Right answer 1"
    base = f"/lectures/{lecture_id}/quizzes/{quiz_id}"

    status, result = client.post(f"{base}/submit", {"answers": {
        "q01": right_choice,                 # multiple choice: exact
        "q02": True,                         # true/false: wrong (the answer is false)
        "q03": 0.162,                        # computational: 0.6 % off, inside the 1 % tolerance
        "q04": "  Wants are bigger than the resources we have.  ",
        "q99": "ignored",                    # unknown question ids are ignored; q05 is left blank
    }})
    assert status == 200 and set(result) == RESULT_KEYS and result["quiz_id"] == quiz_id
    assert set(result["score"]) == SCORE_KEYS
    assert result["score"] == {"correct": 2, "incorrect": 2, "pending": 1, "total": 5, "percent": 40.0}
    assert result["self_grade_required"] is True

    by_id = {entry["question_id"]: entry for entry in result["results"]}
    assert [entry["question_id"] for entry in result["results"]] == ["q01", "q02", "q03", "q04", "q05"]
    assert by_id["q01"]["correct"] is True and by_id["q01"]["correct_answer"] == right_choice
    assert by_id["q02"]["correct"] is False and by_id["q02"]["correct_answer"] is False
    assert by_id["q02"]["your_answer"] is True and "law of demand" in by_id["q02"]["explanation"]
    assert by_id["q03"]["correct"] is True and by_id["q03"]["correct_answer"] == pytest.approx(0.1610169492)
    assert by_id["q03"]["tolerance"] == 0.01 and by_id["q03"]["slide_numbers"] == [2]
    # Short answers are not graded by the server: reference answer, rubric and a flag come back.
    assert by_id["q04"]["correct"] is None and by_id["q04"]["self_grade_required"] is True
    assert by_id["q04"]["your_answer"] == "Wants are bigger than the resources we have."
    assert by_id["q04"]["correct_answer"].startswith("Scarcity means") and "limited resources" in by_id["q04"]["rubric"]
    # A blank answer is simply wrong: there is nothing to self-grade.
    assert by_id["q05"] == {**by_id["q05"], "your_answer": None, "correct": False, "self_grade_required": False}
    assert all(entry["self_grade_required"] is False for key, entry in by_id.items() if key != "q04")
    assert all("computation" not in entry for entry in result["results"])

    # The student marks the short answer as right: PATCH .../submit with {"self_grades": {...}}.
    status, graded = client.patch(f"{base}/submit", {"self_grades": {"q04": True, "q01": False, "q05": True}})
    assert status == 200 and set(graded) == RESULT_KEYS and graded["attempt_id"] == result["attempt_id"]
    assert graded["score"] == {"correct": 3, "incorrect": 2, "pending": 0, "total": 5, "percent": 60.0}
    assert graded["self_grade_required"] is False
    marks = {entry["question_id"]: (entry["correct"], entry["self_graded"]) for entry in graded["results"]}
    assert marks == {"q01": (True, False), "q02": (False, False), "q03": (True, False),      # auto-graded ones cannot
                     "q04": (True, True), "q05": (False, False)}                             # be overruled
    status, changed = client.patch(f"{base}/submit", {"self_grades": {"q04": False}})       # changing your mind
    assert changed["score"]["correct"] == 2 and changed["score"]["percent"] == 40.0

    status, view = client.get(base)
    assert view["result"] == changed and view["attempt_count"] == 1 and view["best_score"] == 40.0
    (summary,) = client.get(f"/lectures/{lecture_id}/quizzes")[1]["quizzes"]
    assert summary["best_score"] == 40.0 and summary["attempt_count"] == 1


@pytest.mark.parametrize("given, expected", [
    (0.1610169492, True), (0.161, True), (0.16, True), (0.1626, True), (0.1595, True),
    ("0.161", True), (" 1.61e-1 ", True),
    (0.1627, False), (0.1593, False), (0.17, False), (16.1, False), (-0.161, False), (0, False),
    ("16.1%", False), ("about 0.161", False), ("0,161", False), ("", False), (None, False),
    (True, False), ([0.161], False), ({"value": 0.161}, False), ("nan", False), ("inf", False),
])
def test_numeric_answers_use_a_relative_tolerance_of_one_percent(pipeline, lecture, bedrock_runtime, given, expected):
    client, lecture_id = lecture
    quiz_id = scripted_quiz(pipeline, bedrock_runtime, client, lecture_id,
                            [computational_question(n) for n in range(1, 6)], types=["computational"])
    status, result = client.post(f"/lectures/{lecture_id}/quizzes/{quiz_id}/submit", {"answers": {"q01": given}})
    assert status == 200 and result["results"][0]["correct"] is expected
    assert result["score"]["correct"] == (1 if expected else 0) and result["score"]["pending"] == 0


def test_choice_and_boolean_answers_must_match_exactly(pipeline, lecture, bedrock_runtime, s3):
    client, lecture_id = lecture
    quiz_id = scripted_quiz(pipeline, bedrock_runtime, client, lecture_id,
                            [mc_question(1), tf_question(2, answer=True), tf_question(3, answer=False),
                             mc_question(4), tf_question(5)])
    stored = stored_quiz(s3, client, lecture_id, quiz_id)["questions"]
    right, other_right = stored[0]["answer"], stored[3]["answer"]
    wrong = (right + 1) % 4

    def grade(answers):
        result = client.post(f"/lectures/{lecture_id}/quizzes/{quiz_id}/submit", {"answers": answers})[1]
        return [entry["correct"] for entry in result["results"]]

    assert grade({"q01": right, "q02": True, "q03": False, "q04": other_right, "q05": True}) == [True] * 5
    assert grade({"q01": wrong, "q02": False, "q03": True, "q04": 7, "q05": "yes"}) == [False] * 5
    assert grade({"q01": str(right), "q02": "true", "q03": "False"})[:3] == [True, True, True]
    # A boolean is not a choice index, and a number is not a boolean.
    assert grade({"q01": True, "q02": 1, "q03": 0, "q04": -1, "q05": None}) == [False] * 5
    assert grade({"q01": float(right), "q04": "A"})[0] is False


def test_a_quiz_can_be_retaken_and_keeps_the_best_score(pipeline, lecture, bedrock_runtime, s3, api):
    client, lecture_id = lecture
    quiz_id = scripted_quiz(pipeline, bedrock_runtime, client, lecture_id,
                            [tf_question(n, answer=True) for n in range(1, 6)], types=["true_false"])
    base = f"/lectures/{lecture_id}/quizzes/{quiz_id}"
    first = client.post(f"{base}/submit", {"answers": {"q01": True, "q02": True}})[1]
    second = client.post(f"{base}/submit", {"answers": {f"q0{n}": True for n in range(1, 6)}})[1]
    third = client.post(f"{base}/submit", {"answers": {"q01": True}})[1]
    assert [r["score"]["percent"] for r in (first, second, third)] == [40.0, 100.0, 20.0]
    assert len({first["attempt_id"], second["attempt_id"], third["attempt_id"]}) == 3
    view = client.get(base)[1]
    assert view["attempt_count"] == 3 and view["best_score"] == 100.0
    assert view["result"]["attempt_id"] == third["attempt_id"]                  # the latest attempt is shown

    api.study_settings = StudySettings(max_attempts_per_quiz=3)
    client.post(f"{base}/submit", {"answers": {}})
    attempts = stored_quiz(s3, client, lecture_id, quiz_id)["attempts"]
    assert len(attempts) == 3 and attempts[0]["attempt_id"] == second["attempt_id"]     # the oldest was dropped


def test_self_grading_rules(pipeline, lecture, bedrock_runtime):
    client, lecture_id = lecture
    quiz_id = scripted_quiz(pipeline, bedrock_runtime, client, lecture_id,
                            [short_question(n) for n in range(1, 4)] + [conceptual_question(4), conceptual_question(5)],
                            types=["short_answer", "conceptual"])
    base = f"/lectures/{lecture_id}/quizzes/{quiz_id}"
    status, payload = client.patch(f"{base}/submit", {"self_grades": {"q01": True}})
    assert status == 409 and error_of(payload) == "quiz_not_submitted"

    first = client.post(f"{base}/submit", {"answers": {"q01": "a", "q02": "b", "q04": "c"}})[1]
    assert first["score"] == {"correct": 0, "incorrect": 2, "pending": 3, "total": 5, "percent": 0.0}
    second = client.post(f"{base}/submit", {"answers": {"q01": "again"}})[1]
    assert second["score"]["pending"] == 1

    for body in ({}, {"self_grades": {}}, {"self_grades": []}, {"self_grades": {"q01": "yes"}},
                 {"self_grades": {"q01": 1}}, {"self_grades": {"q01": None}}):
        status, payload = client.patch(f"{base}/submit", body)
        assert status == 400 and error_of(payload) == "validation_error", body

    # Without attempt_id the latest attempt is graded; an earlier one can be named.
    assert client.patch(f"{base}/submit", {"self_grades": {"q01": True}})[1]["attempt_id"] == second["attempt_id"]
    earlier = client.patch(f"{base}/submit", {"self_grades": {"q01": True, "q02": False, "q04": True},
                                              "attempt_id": first["attempt_id"]})[1]
    assert earlier["attempt_id"] == first["attempt_id"]
    assert earlier["score"] == {"correct": 2, "incorrect": 3, "pending": 0, "total": 5, "percent": 40.0}
    status, payload = client.patch(f"{base}/submit", {"self_grades": {"q01": True}, "attempt_id": MISSING})
    assert status == 404 and error_of(payload) == "attempt_not_found"
    assert client.get(base)[1]["best_score"] == 40.0


@pytest.mark.parametrize("body", [{}, {"answers": None}, {"answers": []}, {"answers": "q01=1"}, {"answer": {}}])
def test_submit_validation(pipeline, lecture, bedrock_runtime, body):
    client, lecture_id = lecture
    quiz_id = scripted_quiz(pipeline, bedrock_runtime, client, lecture_id, FIVE_KINDS)
    status, payload = client.post(f"/lectures/{lecture_id}/quizzes/{quiz_id}/submit", body)
    assert status == 400 and error_of(payload) == "validation_error"
    assert client.get(f"/lectures/{lecture_id}/quizzes/{quiz_id}")[1]["submitted"] is False


def test_very_long_answers_are_trimmed(pipeline, lecture, bedrock_runtime):
    client, lecture_id = lecture
    quiz_id = scripted_quiz(pipeline, bedrock_runtime, client, lecture_id, FIVE_KINDS)
    result = client.post(f"/lectures/{lecture_id}/quizzes/{quiz_id}/submit", {"answers": {"q04": "x" * 9000}})[1]
    assert len(result["results"][3]["your_answer"]) == 4000


# --- limits -----------------------------------------------------------------------------------

def test_at_most_ten_quizzes_can_be_requested_per_day(pipeline, lecture, s3, sign_in, monkeypatch):
    client, lecture_id = lecture
    body = {"difficulty": "easy", "count": 5}
    for _ in range(10):
        assert client.post(f"/lectures/{lecture_id}/quizzes", body)[0] == 202
    status, payload = client.post(f"/lectures/{lecture_id}/quizzes", body)
    assert status == 429 and error_of(payload) == "quiz_limit_reached" and "10" in payload["error"]["message"]
    assert len(pipeline.lambda_client.pending) == 10                             # the 11th started nothing
    assert len(client.get(f"/lectures/{lecture_id}/quizzes")[1]["quizzes"]) == 10
    counter = s3.json(quiz_counter_key(client.user["user_id"], today_utc()))
    assert counter["count"] == 10 and counter["day"] == today_utc()

    # Requests that are rejected for another reason are not counted, existing quizzes stay usable,
    # and the limit is per user and per day.
    assert client.post(f"/lectures/{lecture_id}/quizzes", {"difficulty": "easy", "count": 99})[0] == 400
    assert client.get(f"/lectures/{lecture_id}/quizzes")[0] == 200
    bob = sign_in("bob@example.com")
    assert quiz_counter_key(bob.user["user_id"], today_utc()) not in s3.objects
    monkeypatch.setattr(routes, "today_utc", lambda: "2099-01-01")
    assert client.post(f"/lectures/{lecture_id}/quizzes", body)[0] == 202


def test_the_daily_limit_is_configurable(pipeline, lecture, api):
    client, lecture_id = lecture
    api.study_settings = StudySettings(max_quizzes_per_day=1, quiz_min_questions=2, quiz_max_questions=3)
    assert client.post(f"/lectures/{lecture_id}/quizzes", {"difficulty": "easy", "count": 5})[0] == 400
    assert client.post(f"/lectures/{lecture_id}/quizzes", {"difficulty": "easy", "count": 3})[0] == 202
    assert client.post(f"/lectures/{lecture_id}/quizzes", {"difficulty": "easy", "count": 3})[0] == 429


# --- ownership, sign-in and routing -----------------------------------------------------------

def test_other_users_get_404_everywhere(pipeline, lecture, bedrock_runtime, sign_in, s3):
    alice, lecture_id = lecture
    quiz_id = scripted_quiz(pipeline, bedrock_runtime, alice, lecture_id, FIVE_KINDS)
    alice.call("PUT", f"/lectures/{lecture_id}/flashcards/progress", {"card_id": "c01", "state": "known"})
    before = {key: s3.objects[key]["Body"] for key in s3.keys(keys.lecture_prefix(alice.user["user_id"], lecture_id))}
    pending = list(pipeline.lambda_client.pending)

    bob = sign_in("bob@example.com")
    base = f"/lectures/{lecture_id}"
    attempts = [
        bob.get(f"{base}/flashcards"), bob.post(f"{base}/flashcards"),
        bob.call("PUT", f"{base}/flashcards/progress", {"card_id": "c01", "state": "review"}),
        bob.get(f"{base}/quizzes"), bob.post(f"{base}/quizzes", {"difficulty": "easy", "count": 5}),
        bob.get(f"{base}/quizzes/{quiz_id}"),
        bob.post(f"{base}/quizzes/{quiz_id}/submit", {"answers": {"q01": 0}}),
        bob.patch(f"{base}/quizzes/{quiz_id}/submit", {"self_grades": {"q04": True}}),
    ]
    for status, payload in attempts:
        assert status == 404 and error_of(payload) == "not_found"
        assert "Right answer" not in json.dumps(payload)
    # Nothing of Alice's changed, nothing was started, and Bob's daily quota was not touched.
    after = {key: s3.objects[key]["Body"] for key in s3.keys(keys.lecture_prefix(alice.user["user_id"], lecture_id))}
    assert after == before and pipeline.lambda_client.pending == pending
    assert s3.keys(keys.lecture_prefix(bob.user["user_id"], lecture_id)) == []
    assert quiz_counter_key(bob.user["user_id"], today_utc()) not in s3.objects
    assert alice.get(f"{base}/flashcards")[1]["progress"] == {"c01": "known"}


def test_study_routes_need_a_token(lecture, anonymous):
    _, lecture_id = lecture
    base = f"/lectures/{lecture_id}"
    for method, path in (("GET", f"{base}/flashcards"), ("POST", f"{base}/flashcards"),
                         ("PUT", f"{base}/flashcards/progress"), ("GET", f"{base}/quizzes"),
                         ("POST", f"{base}/quizzes"), ("GET", f"{base}/quizzes/{MISSING}"),
                         ("POST", f"{base}/quizzes/{MISSING}/submit"), ("PATCH", f"{base}/quizzes/{MISSING}/submit")):
        status, payload = anonymous.call(method, path, {"x": 1})
        assert status == 401 and error_of(payload) == "unauthorized", (method, path)


def test_unknown_ids_and_methods(lecture):
    client, lecture_id = lecture
    base = f"/lectures/{lecture_id}"
    for path in (f"/lectures/{MISSING}/flashcards", f"/lectures/{MISSING}/quizzes",
                 f"/lectures/{MISSING}/quizzes/{MISSING}"):
        status, payload = client.get(path)
        assert status == 404 and error_of(payload) == "not_found"
    status, payload = client.get(f"{base}/quizzes/{MISSING}")
    assert status == 404 and error_of(payload) == "quiz_not_found"
    status, payload = client.post(f"{base}/quizzes/{MISSING}/submit", {"answers": {}})
    assert status == 404 and error_of(payload) == "quiz_not_found"
    assert client.get(f"{base}/quizzes/has spaces")[0] == 404
    for method, path in (("DELETE", f"{base}/flashcards"), ("PATCH", f"{base}/flashcards/progress"),
                         ("GET", f"{base}/flashcards/progress"), ("PUT", f"{base}/quizzes"),
                         ("DELETE", f"{base}/quizzes/{MISSING}"), ("GET", f"{base}/quizzes/{MISSING}/submit")):
        status, payload = client.call(method, path, {"x": 1})
        assert status == 405 and error_of(payload) == "method_not_allowed", (method, path)
    assert client.get(f"{base}/flashcards/")[0] == 200                           # trailing slash, like other routes


def test_deleting_the_lecture_deletes_its_cards_progress_and_quizzes(pipeline, lecture, bedrock_runtime, s3):
    client, lecture_id = lecture
    quiz_id = scripted_quiz(pipeline, bedrock_runtime, client, lecture_id, FIVE_KINDS)
    client.call("PUT", f"/lectures/{lecture_id}/flashcards/progress", {"card_id": "c01", "state": "known"})
    prefix = keys.lecture_prefix(client.user["user_id"], lecture_id)
    names = {key[len(prefix):] for key in s3.keys(prefix)}
    assert {"flashcards.json", "flashcards_progress.json", f"quizzes/{quiz_id}.json"} <= names
    assert flashcards_key(client.user["user_id"], lecture_id) in s3.objects
    assert client.delete(f"/lectures/{lecture_id}") == (204, "")
    assert s3.keys(prefix) == []
    assert client.get(f"/lectures/{lecture_id}/flashcards")[0] == 404


def test_the_api_starts_jobs_on_the_processing_function(cfg, storage, repo, auth):
    """Without an injected invoker the API builds one for PROCESS_FUNCTION_NAME (lazily, on first use)."""
    from studypartner.handlers.api import Api
    from studypartner.invoker import LambdaInvoker

    fresh = Api(cfg, storage, repo, auth)
    assert fresh.invoker is None and isinstance(fresh._settings, StudySettings)
    sent = []

    class Recorder:
        def invoke(self, **kwargs):
            sent.append(kwargs)
            return {"StatusCode": 202}

    fresh.invoker = LambdaInvoker(cfg.process_function_name, client=Recorder())
    fresh._start_job({"type": "flashcards", "user_id": "u", "lecture_id": "l"})
    assert sent[0]["FunctionName"] == "test-process" and sent[0]["InvocationType"] == "Event"
