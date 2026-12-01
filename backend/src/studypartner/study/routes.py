"""API side of the study tools (docs/API.md, "Flashcards" and "Practice quiz").

`StudyRoutes` is mixed into `handlers.api.Api`, which supplies sign-in,
ownership checks (`_owned_lecture` answers 404 for other users' lectures) and
body parsing. Nothing here calls a model: generation requests are recorded and
handed to the processing function with an asynchronous Lambda invocation.

Flashcards and quizzes can be asked for before the lecture has finished
processing. The request is then stored with status "queued" (study/store.py)
and the processing function starts it when the lecture is completed.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any, List, Optional, Tuple

from ..errors import ApiError, BadRequest, LimitReached, NotFound, TransientError
from ..invoker import LambdaInvoker
from ..util import is_valid_id, log_event, new_id, now_iso, today_utc
from . import quiz as quiz_logic
from .settings import DIFFICULTIES, QUESTION_TYPES, StudySettings
from .store import CARD_STATES, LECTURE_ON_ITS_WAY, WAITING, StudyStore

_ID = r"([A-Za-z0-9-]{1,64})"

# (method, path pattern, handler method name, needs sign-in): same shape as handlers.api._ROUTES
STUDY_ROUTES: List[Tuple[str, "re.Pattern[str]", str, bool]] = [
    ("GET", re.compile(rf"^/lectures/{_ID}/flashcards$"), "get_flashcards", True),
    ("POST", re.compile(rf"^/lectures/{_ID}/flashcards$"), "generate_flashcards", True),
    ("PUT", re.compile(rf"^/lectures/{_ID}/flashcards/progress$"), "put_flashcards_progress", True),
    ("GET", re.compile(rf"^/lectures/{_ID}/quizzes$"), "list_quizzes", True),
    ("POST", re.compile(rf"^/lectures/{_ID}/quizzes$"), "create_quiz", True),
    ("GET", re.compile(rf"^/lectures/{_ID}/quizzes/{_ID}$"), "get_quiz", True),
    ("POST", re.compile(rf"^/lectures/{_ID}/quizzes/{_ID}/submit$"), "submit_quiz", True),
    ("PATCH", re.compile(rf"^/lectures/{_ID}/quizzes/{_ID}/submit$"), "self_grade_quiz", True),
]

FLASHCARDS_STALE_MESSAGE = "Making the flashcards took too long and was stopped. Please try again."
START_FAILED_MESSAGE = "Generation could not be started. Please try again."


class Conflict(ApiError):
    status = 409
    code = "conflict"


def _json(status: int, body: Any) -> dict:
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json", "cache-control": "no-store"},
        "body": json.dumps(body, ensure_ascii=False),
    }


def _seconds_since(iso_time: Any, now: float) -> float:
    try:
        moment = datetime.fromisoformat(str(iso_time).replace("Z", "+00:00"))
    except ValueError:
        return float("inf")
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return now - moment.timestamp()


class StudyRoutes:
    """Flashcard and quiz endpoints. Expects `cfg`, `storage`, `repo`, `_clock`, `_owned_lecture`, `_body`."""

    # Set by tests; created on first use in the Lambda.
    invoker: Any = None
    study_settings: Optional[StudySettings] = None
    _study_store: Optional[StudyStore] = None

    # --- wiring ----------------------------------------------------------------
    @property
    def _settings(self) -> StudySettings:
        if self.study_settings is None:
            self.study_settings = StudySettings.from_env()
        return self.study_settings

    @property
    def _store(self) -> StudyStore:
        if self._study_store is None:
            self._study_store = StudyStore(self.storage, self.repo)
        return self._study_store

    def _start_job(self, message: dict) -> None:
        """Hand a generation job to the processing function (returns immediately)."""
        if self.invoker is None:
            self.invoker = LambdaInvoker(self.cfg.process_function_name, self.cfg.region)
        self.invoker.send(message)

    def _lecture_for_study_tools(self, identity: dict, lecture_id: str) -> dict:
        """A lecture that is completed, or still on its way there (waiting in line or being processed).

        Study tools can be asked for in both cases. Only a lecture that will
        never complete by itself is refused: its upload never arrived, or it failed.
        """
        lecture = self._owned_lecture(identity, lecture_id)
        status = lecture.get("status")
        if status == "completed" or status in LECTURE_ON_ITS_WAY:
            return lecture
        if status == "failed":
            raise Conflict("This lecture could not be processed, so there is nothing to study from yet.",
                           code="lecture_not_ready")
        raise Conflict("The PDF of this lecture has not been uploaded yet.", code="lecture_not_ready")

    # --- flashcards ------------------------------------------------------------
    def _flashcards_view(self, lecture: dict) -> dict:
        user_id, lecture_id = lecture["user_id"], lecture["lecture_id"]
        view = {"status": "not_generated", "cards": [], "generated_at": None, "model_id": "",
                "progress": {}, "error_message": None}
        document = self._store.get_flashcards(user_id, lecture_id)
        if document is not None:
            cards = [card for card in document.get("cards") or [] if isinstance(card, dict)]
            known_ids = {card.get("card_id") for card in cards}
            progress = self._store.get_progress(user_id, lecture_id)
            view.update(status="ready", cards=cards, generated_at=document.get("generated_at"),
                        model_id=document.get("model_id") or "",
                        progress={card: state for card, state in progress.items() if card in known_ids})
            return view
        status = lecture.get("flashcards_status")
        if status == WAITING:
            # Asked for early. It starts by itself when the lecture is completed.
            if lecture.get("status") in LECTURE_ON_ITS_WAY:
                view["status"] = WAITING
        elif status == "generating":
            if self._flashcards_stale(lecture):
                view.update(status="failed", error_message=FLASHCARDS_STALE_MESSAGE)
            else:
                view["status"] = "generating"
        elif status == "failed":
            view.update(status="failed", error_message=lecture.get("flashcards_error") or START_FAILED_MESSAGE)
        return view

    def _flashcards_stale(self, lecture: dict) -> bool:
        age = _seconds_since(lecture.get("flashcards_requested_at"), self._clock())
        return age > self._settings.stale_generation_s

    def get_flashcards(self, identity: dict, event: dict, lecture_id: str) -> dict:
        return _json(200, self._flashcards_view(self._owned_lecture(identity, lecture_id)))

    def generate_flashcards(self, identity: dict, event: dict, lecture_id: str) -> dict:
        """Start generating the cards. Idempotent: an existing or running generation is returned as it is.

        For a lecture that is still waiting or being processed the request is
        only recorded ("queued"); the cards are written when it is completed.
        """
        lecture = self._lecture_for_study_tools(identity, lecture_id)
        user_id = identity["user_id"]
        if lecture.get("status") != "completed":
            seen: dict = {}

            def ask(doc: dict) -> Any:
                seen["status"] = doc.get("status")
                if doc.get("status") not in LECTURE_ON_ITS_WAY or doc.get("flashcards_status") == WAITING:
                    return False
                doc.update(flashcards_status=WAITING, flashcards_requested_at=now_iso(), flashcards_error=None)
                return True

            asked = self.repo.update_lecture(user_id, lecture_id, mutate=ask)
            if seen.get("status") != "completed":
                view = self._flashcards_view(asked or self._owned_lecture(identity, lecture_id))
                return _json(202 if view["status"] == WAITING else 200, view)
            lecture = self._owned_lecture(identity, lecture_id)       # it was completed a moment ago

        view = self._flashcards_view(lecture)
        if view["status"] in ("ready", "generating"):
            return _json(202 if view["status"] == "generating" else 200, view)

        now, stale_s = self._clock(), self._settings.stale_generation_s

        def claim(doc: dict) -> Any:
            running = (doc.get("flashcards_status") == "generating"
                       and _seconds_since(doc.get("flashcards_requested_at"), now) <= stale_s)
            if doc.get("status") != "completed" or running:
                return False                 # someone else started it a moment ago
            doc.update(flashcards_status="generating", flashcards_requested_at=now_iso(),
                       flashcards_error=None, flashcards_attempts=0)
            return True

        claimed = self.repo.update_lecture(user_id, lecture_id, mutate=claim)
        if claimed is not None:
            try:
                self._start_job({"type": "flashcards", "user_id": user_id, "lecture_id": lecture_id})
            except Exception as exc:
                self._store.set_flashcards_state(user_id, lecture_id, "failed", error=START_FAILED_MESSAGE)
                log_event("study_job_not_started", lecture_id=lecture_id, stage="flashcards",
                          error=type(exc).__name__)
                raise TransientError("the flashcards job could not be started") from exc
        latest = claimed or self._owned_lecture(identity, lecture_id)
        view = self._flashcards_view(latest)
        return _json(202 if view["status"] == "generating" else 200, view)

    def put_flashcards_progress(self, identity: dict, event: dict, lecture_id: str) -> dict:
        body = self._body(event)
        card_id, state = body.get("card_id"), body.get("state")
        if not isinstance(card_id, str) or not is_valid_id(card_id):
            raise BadRequest("'card_id' is required.")
        if state is not None and state not in CARD_STATES:
            raise BadRequest("'state' must be \"known\", \"review\" or null.")
        lecture = self._owned_lecture(identity, lecture_id)
        document = self._store.get_flashcards(lecture["user_id"], lecture_id)
        if document is None:
            raise NotFound("This lecture has no flashcards yet.", code="flashcards_not_ready")
        if not any(card.get("card_id") == card_id for card in document.get("cards") or []):
            raise NotFound("This flashcard does not exist.", code="card_not_found")
        progress = self._store.set_progress(lecture["user_id"], lecture_id, card_id, state)
        return _json(200, {"progress": progress})

    # --- quizzes ---------------------------------------------------------------
    def _quiz_request(self, body: dict) -> Tuple[str, int, List[str]]:
        settings = self._settings
        difficulty = body.get("difficulty", "medium")
        if difficulty not in DIFFICULTIES:
            raise BadRequest("'difficulty' must be one of: " + ", ".join(DIFFICULTIES) + ".")
        count = body.get("count", 10)
        low, high = settings.quiz_min_questions, settings.quiz_max_questions
        if isinstance(count, bool) or not isinstance(count, int) or not low <= count <= high:
            raise BadRequest(f"'count' must be a whole number from {low} to {high}.")
        types = body.get("types")
        if types is None:
            return difficulty, count, list(QUESTION_TYPES)
        if not isinstance(types, list) or not types or any(kind not in QUESTION_TYPES for kind in types):
            raise BadRequest("'types' must be a list with one or more of: " + ", ".join(QUESTION_TYPES) + ".")
        return difficulty, count, [kind for kind in QUESTION_TYPES if kind in types]

    def _owned_quiz(self, identity: dict, lecture_id: str, quiz_id: str,
                    lecture: Optional[dict] = None) -> dict:
        lecture = lecture or self._owned_lecture(identity, lecture_id)
        quiz = self._store.get_quiz(lecture["user_id"], lecture_id, quiz_id) if is_valid_id(quiz_id) else None
        if quiz is None:
            raise NotFound("Quiz not found.", code="quiz_not_found")
        return quiz

    def _start_waiting_quizzes(self, lecture: dict, quizzes: Optional[List[dict]] = None) -> int:
        """Start quizzes that still wait although their lecture is completed. Never raises.

        Normally the processing function does this when it completes the
        lecture. This is the safety net for the rare case that it could not.
        """
        try:
            return self._store.start_waiting_quizzes(lecture["user_id"], lecture["lecture_id"],
                                                     self._start_job, quizzes)
        except Exception as exc:
            log_event("study_job_not_started", lecture_id=lecture.get("lecture_id"), stage="waiting_quizzes",
                      error=type(exc).__name__)
            return 0

    def list_quizzes(self, identity: dict, event: dict, lecture_id: str) -> dict:
        lecture = self._owned_lecture(identity, lecture_id)
        quizzes = self._store.list_quizzes(lecture["user_id"], lecture_id)
        if lecture.get("status") == "completed" and any(quiz.get("status") == WAITING for quiz in quizzes):
            if self._start_waiting_quizzes(lecture, quizzes):
                quizzes = self._store.list_quizzes(lecture["user_id"], lecture_id)
        quizzes.sort(key=lambda quiz: quiz.get("created_at") or "", reverse=True)
        now, stale_s = self._clock(), self._settings.stale_generation_s
        return _json(200, {"quizzes": [quiz_logic.quiz_summary(quiz, now, stale_s, lecture.get("status"))
                                       for quiz in quizzes]})

    def create_quiz(self, identity: dict, event: dict, lecture_id: str) -> dict:
        """Ask for a new quiz. Several can be asked for one after another: each is its own job.

        If the lecture has not finished processing, the quiz is stored as
        "queued" and written as soon as the lecture is completed.
        """
        difficulty, count, types = self._quiz_request(self._body(event))
        lecture = self._lecture_for_study_tools(identity, lecture_id)
        waiting = lecture.get("status") != "completed"
        user_id = identity["user_id"]
        limit = self._settings.max_quizzes_per_day
        if not self._store.count_quiz_request(user_id, today_utc(), limit):
            raise LimitReached(
                f"You have reached today's limit of {limit} new quizzes. You can still retake your "
                "earlier quizzes, and the limit resets tomorrow.", code="quiz_limit_reached")
        quiz = {
            "user_id": user_id, "lecture_id": lecture_id, "quiz_id": new_id(),
            "status": WAITING if waiting else "generating",
            "difficulty": difficulty, "count": count, "requested_count": count, "types": types,
            "created_at": now_iso(), "generated_at": None, "model_id": "", "error_message": None,
            "questions": [], "attempts": [], "attempts_failed": 0, "job_lease": None,
        }
        self._store.create_quiz(quiz)
        if waiting:
            return _json(202, {"quiz_id": quiz["quiz_id"], "status": self._quiz_waits(lecture, quiz)})
        try:
            self._start_job({"type": "quiz", "user_id": user_id, "lecture_id": lecture_id,
                             "quiz_id": quiz["quiz_id"]})
        except Exception as exc:
            def fail(doc: dict) -> None:
                doc.update(status="failed", error_message=START_FAILED_MESSAGE)

            self._store.update_quiz(user_id, lecture_id, quiz["quiz_id"], fail)
            log_event("study_job_not_started", lecture_id=lecture_id, quiz_id=quiz["quiz_id"], stage="quiz",
                      error=type(exc).__name__)
            raise TransientError("the quiz job could not be started") from exc
        return _json(202, {"quiz_id": quiz["quiz_id"], "status": "generating"})

    def _quiz_waits(self, lecture: dict, quiz: dict) -> str:
        """Note on the lecture record that a quiz waits for it. Returns the quiz's status afterwards.

        The processing function reads that note in the write that completes the
        lecture. If the lecture was completed in the meantime, nobody would
        start the quiz, so it is started here.
        """
        user_id, lecture_id = lecture["user_id"], lecture["lecture_id"]
        seen: dict = {}

        def note(doc: dict) -> Any:
            seen["status"] = doc.get("status")
            if doc.get("status") not in LECTURE_ON_ITS_WAY or doc.get("quizzes_waiting"):
                return False
            doc["quizzes_waiting"] = True
            return True

        self.repo.update_lecture(user_id, lecture_id, mutate=note)
        if seen.get("status") == "completed" and self._start_waiting_quizzes(lecture, [quiz]):
            return "generating"
        return WAITING

    def get_quiz(self, identity: dict, event: dict, lecture_id: str, quiz_id: str) -> dict:
        lecture = self._owned_lecture(identity, lecture_id)
        quiz = self._owned_quiz(identity, lecture_id, quiz_id, lecture)
        if quiz.get("status") == WAITING and lecture.get("status") == "completed" \
                and self._start_waiting_quizzes(lecture, [quiz]):
            quiz = self._owned_quiz(identity, lecture_id, quiz_id, lecture)
        return _json(200, quiz_logic.quiz_view(quiz, self._clock(), self._settings.stale_generation_s,
                                               lecture.get("status")))

    def submit_quiz(self, identity: dict, event: dict, lecture_id: str, quiz_id: str) -> dict:
        """Grade one attempt and store it. The answers and explanations are revealed from now on."""
        answers = self._body(event).get("answers")
        if not isinstance(answers, dict):
            raise BadRequest("'answers' must be an object: {question_id: answer}.")
        quiz = self._owned_quiz(identity, lecture_id, quiz_id)
        self._require_ready(quiz)
        attempt = quiz_logic.grade_attempt(quiz, answers, self._settings.numeric_tolerance)
        keep = self._settings.max_attempts_per_quiz

        def store(doc: dict) -> Any:
            if doc.get("status") != "ready":
                return False
            doc["attempts"] = ((doc.get("attempts") or []) + [attempt])[-keep:]
            return True

        saved = self._store.update_quiz(quiz["user_id"], lecture_id, quiz_id, store)
        if saved is None:
            raise NotFound("Quiz not found.", code="quiz_not_found")
        return _json(200, quiz_logic.result_view(saved, attempt))

    def self_grade_quiz(self, identity: dict, event: dict, lecture_id: str, quiz_id: str) -> dict:
        """Record the student's own marks for short-answer and conceptual questions of an attempt."""
        body = self._body(event)
        self_grades, attempt_id = body.get("self_grades"), body.get("attempt_id")
        if not isinstance(self_grades, dict) or not self_grades \
                or any(not isinstance(mark, bool) for mark in self_grades.values()):
            raise BadRequest("'self_grades' must be an object: {question_id: true or false}.")
        quiz = self._owned_quiz(identity, lecture_id, quiz_id)
        self._require_ready(quiz)
        if not quiz.get("attempts"):
            raise Conflict("Submit the quiz before grading your own answers.", code="quiz_not_submitted")
        graded: dict = {}

        def apply(doc: dict) -> Any:
            attempts = doc.get("attempts") or []
            wanted = [a for a in attempts if a.get("attempt_id") == attempt_id] if attempt_id else attempts[-1:]
            if not wanted:
                return False
            quiz_logic.apply_self_grades(doc, wanted[0], self_grades)
            graded.clear()
            graded.update(wanted[0])
            return True

        saved = self._store.update_quiz(quiz["user_id"], lecture_id, quiz_id, apply)
        if saved is None:
            raise NotFound("That attempt does not exist.", code="attempt_not_found")
        return _json(200, quiz_logic.result_view(saved, graded))

    def _require_ready(self, quiz: dict) -> None:
        status = quiz_logic.status_of(quiz, self._clock(), self._settings.stale_generation_s)
        if status != "ready":
            raise Conflict("This quiz is not ready yet." if status in ("generating", WAITING)
                           else "This quiz could not be generated. Please create a new one.",
                           code="quiz_not_ready")
