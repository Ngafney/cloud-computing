"""Processing-function side of the study tools: the model work happens here, never in the API.

Generation can take longer than the API Lambda's 30 s limit, so the API only records a request and
invokes the processing function asynchronously with one of two messages:

    {"type": "flashcards", "user_id", "lecture_id"}
    {"type": "quiz", "user_id", "lecture_id", "quiz_id"}

New lectures also get their flashcards right after the study guide, inside the
`finalize` step (`after_lecture_completed`). A failure there never fails the
lecture: it is recorded as `flashcards_status: "failed"` and the student can
ask again from the Flashcards tab.

Flashcards and quizzes that were asked for while the lecture was still waiting
or being processed are stored as "queued" (study/store.py). They are started
here the moment the lecture is completed: `on_lecture_completing` (inside the
write that completes the lecture), `start_waiting_quizzes` and
`after_lecture_copied`.

Like the rest of the pipeline every job is idempotent and bounded:
  * one worker at a time (the lecture lease for flashcards, a lease inside the
    quiz document for a quiz), so a duplicate event cannot pay twice;
  * existing results are never regenerated;
  * a job that keeps failing is marked `failed` after `Config.max_attempts` runs.
"""
from __future__ import annotations

import time
from typing import Any, Callable, List, Optional, Tuple

from .. import storage as keys
from ..bedrock import BedrockClient
from ..config import Config
from ..errors import ProcessingError, TransientError
from ..repo import S3Repo
from ..storage import S3Storage
from ..util import error_code, is_valid_id, log_event, new_id, now_iso, where_it_failed
from . import generate
from .settings import StudySettings
from .store import WAITING, StudyStore

JOB_TYPES = ("flashcards", "quiz")
RETRIES_MESSAGE = "This could not be generated after several attempts. Please try again later."
LECTURE_UNAVAILABLE_MESSAGE = "This lecture is no longer available, so the quiz could not be written."


def parse_message(event: Any) -> Optional[dict]:
    """A study-tools job message, or None for any other event."""
    if not isinstance(event, dict) or event.get("type") not in JOB_TYPES:
        return None
    if not is_valid_id(event.get("user_id")) or not is_valid_id(event.get("lecture_id")):
        return None
    message = {"type": event["type"], "user_id": event["user_id"], "lecture_id": event["lecture_id"]}
    if event["type"] == "quiz":
        if not is_valid_id(event.get("quiz_id")):
            return None
        message["quiz_id"] = event["quiz_id"]
    return message


class StudyJobs:
    def __init__(self, cfg: Config, storage: S3Storage, repo: S3Repo, bedrock: BedrockClient,
                 settings: Optional[StudySettings] = None):
        self.cfg = cfg
        self.storage = storage
        self.repo = repo
        self.bedrock = bedrock
        self.settings = settings or StudySettings.from_env()
        self.store = StudyStore(storage, repo)

    @classmethod
    def attach(cls, processor: Any, settings: Optional[StudySettings] = None) -> "StudyJobs":
        """Switch the study tools on for a `Processor` (it shares its clients and configuration)."""
        processor.study = cls(processor.cfg, processor.storage, processor.repo, processor.bedrock, settings)
        return processor.study

    # --- entry points ----------------------------------------------------------
    def run(self, message: dict, context: Any = None) -> None:
        if message["type"] == "quiz":
            self._quiz_job(message, context)
        else:
            self._flashcards_job(message, context)

    def after_lecture_completed(self, lecture: dict, context: Any = None) -> Optional[dict]:
        """Make the flashcards of a lecture that has just been completed.

        Called by `Processor._finalize` while it still holds the lecture lease.
        Never raises. Returns a follow-up message when the cards could not be
        made in this invocation (too little time left, or a temporary problem).
        """
        try:
            return self._after_lecture_completed(lecture, context)
        except Exception as exc:
            log_event("stage_error", lecture_id=lecture.get("lecture_id"), stage="flashcards_inline",
                      error=type(exc).__name__, aws_code=error_code(exc), where=where_it_failed(exc))
            return None

    @staticmethod
    def on_lecture_completing(doc: dict) -> None:
        """Called inside the write that marks a lecture `completed` (never raises).

        Flashcards that were asked for early stop waiting in that same write, so
        the Flashcards tab never shows "queued" for a finished lecture.
        """
        if doc.get("flashcards_status") == WAITING:
            doc.update(flashcards_status="generating", flashcards_requested_at=now_iso(),
                       flashcards_error=None, flashcards_attempts=0)

    def start_waiting_quizzes(self, lecture: dict, send: Callable[[dict], Any]) -> int:
        """Start the quizzes that were asked for before this lecture was completed. Never raises."""
        try:
            if not lecture.get("quizzes_waiting"):
                return 0                    # nothing was asked for: no need to list the quiz folder
            return self.store.start_waiting_quizzes(lecture["user_id"], lecture["lecture_id"], send)
        except Exception as exc:
            log_event("stage_error", lecture_id=lecture.get("lecture_id"), stage="waiting_quizzes",
                      error=type(exc).__name__, aws_code=error_code(exc), where=where_it_failed(exc))
            return 0

    def after_lecture_copied(self, lecture: dict, send: Callable[[dict], Any]) -> Optional[dict]:
        """A lecture that reused an earlier upload's results was completed in its `start` step.

        Its flashcards are normally copied only when the student asks. If they
        already asked while it waited in line, return the job message for them;
        waiting quizzes are started too. Never raises.
        """
        self.start_waiting_quizzes(lecture, send)
        if lecture.get("flashcards_status") == "generating":
            return {"type": "flashcards", "user_id": lecture["user_id"], "lecture_id": lecture["lecture_id"]}
        return None

    def _after_lecture_completed(self, lecture: dict, context: Any) -> Optional[dict]:
        # "generating" here means: asked for while the lecture was processed (on_lecture_completing).
        asked_for = lecture.get("flashcards_status") == "generating"
        if not self.settings.flashcards_on_finalize and not asked_for:
            return None
        user_id, lecture_id = lecture["user_id"], lecture["lecture_id"]
        follow_up = {"type": "flashcards", "user_id": user_id, "lecture_id": lecture_id}
        if self._remaining_ms(context) < self.cfg.min_remaining_ms:
            # No model call may be started that could outlive this invocation.
            self.store.set_flashcards_state(user_id, lecture_id, "generating")
            return follow_up
        try:
            self._make_flashcards(lecture, context)
        except ProcessingError as exc:                 # permanent (for example the daily AI budget)
            self._flashcards_failed(user_id, lecture_id, exc.user_message, exc.reason)
        except Exception as exc:                       # maybe temporary: give it its own, retried invocation
            log_event("stage_error", lecture_id=lecture_id, stage="flashcards_inline",
                      error=type(exc).__name__, aws_code=error_code(exc), where=where_it_failed(exc))
            self.store.set_flashcards_state(user_id, lecture_id, "generating")
            return follow_up
        return None

    # --- helpers ---------------------------------------------------------------
    @staticmethod
    def _remaining_ms(context: Any) -> int:
        try:
            return int(context.get_remaining_time_in_millis())
        except Exception:
            return 300_000

    def _deadline(self, context: Any) -> float:
        """time.monotonic() value after which no model call may still be running."""
        return time.monotonic() + max(5.0, self._remaining_ms(context) / 1000.0 - 20.0)

    @staticmethod
    def _owner(context: Any) -> str:
        return str(getattr(context, "aws_request_id", "") or new_id())

    def _material(self, user_id: str, lecture_id: str) -> Tuple[List[dict], str]:
        """The stored slide explanations and the study guide of a lecture."""
        slide_keys = sorted(
            key for key in self.storage.list_keys(keys.slides_prefix(user_id, lecture_id))
            if keys.slide_number_from_key(key) is not None
        )
        slides = [slide for slide in self.storage.get_json_many(slide_keys) if isinstance(slide, dict)]
        return slides, self.storage.get_text(keys.guide_key(user_id, lecture_id)) or ""

    def _record_usage(self, user_id: str, lecture_id: str, kind: str, usage: generate.Usage) -> None:
        # The calls are already paid for: failing to write the numbers down must not lose the result.
        try:
            self.store.add_usage(user_id, lecture_id, kind, usage.as_dict())
        except Exception as exc:
            log_event("usage_record_failed", error=type(exc).__name__, lecture_id=lecture_id, **usage.as_dict())

    # --- flashcards ------------------------------------------------------------
    def _flashcards_job(self, message: dict, context: Any) -> None:
        user_id, lecture_id = message["user_id"], message["lecture_id"]
        lecture = self.repo.get_lecture(user_id, lecture_id)
        if lecture is None or lecture.get("status") != "completed":
            log_event("study_job_skipped", lecture_id=lecture_id, stage="flashcards",
                      reason="lecture_gone" if lecture is None else "lecture_not_completed")
            return
        owner = self._owner(context)
        lecture, acquired = self.repo.acquire_lease(
            user_id, lecture_id, owner, self._remaining_ms(context) / 1000.0 + 5.0)
        if lecture is None:
            return
        if not acquired:
            # Another invocation is working on this lecture, usually `finalize`, which makes the
            # cards itself. Let Lambda deliver this event again: by then it is a cheap no-op.
            log_event("lecture_busy", lecture_id=lecture_id, stage="flashcards")
            raise TransientError("the lecture is busy")
        try:
            try:
                self._make_flashcards(lecture, context)
            finally:
                self.repo.release_lease(user_id, lecture_id, owner)
        except ProcessingError as exc:
            self._flashcards_failed(user_id, lecture_id, exc.user_message, exc.reason)
        except Exception as exc:
            attempts = self.store.bump_flashcards_attempts(user_id, lecture_id)
            log_event("stage_error", lecture_id=lecture_id, stage="flashcards", attempts=attempts,
                      error=type(exc).__name__, aws_code=error_code(exc), where=where_it_failed(exc))
            if attempts == 0:
                return                                  # the lecture was deleted meanwhile
            if attempts >= self.cfg.max_attempts:
                self._flashcards_failed(user_id, lecture_id, RETRIES_MESSAGE, "max_attempts")
                return
            raise

    def _make_flashcards(self, lecture: dict, context: Any) -> None:
        """Generate and store the cards. The caller holds the lecture lease."""
        user_id, lecture_id = lecture["user_id"], lecture["lecture_id"]
        if self.store.get_flashcards(user_id, lecture_id) is not None:      # never pay twice
            if lecture.get("flashcards_status") != "ready":
                self.store.set_flashcards_state(user_id, lecture_id, "ready")
            return
        if self.store.set_flashcards_state(user_id, lecture_id, "generating") is None:
            return                                                          # the lecture was deleted

        # A lecture that reused another lecture's results reuses its cards too (no AI cost).
        source_id = (lecture.get("metrics") or {}).get("deduplicated_from")
        if is_valid_id(source_id) and self.store.copy_flashcards(user_id, source_id, lecture_id):
            self._flashcards_ready(user_id, lecture_id)
            log_event("flashcards_written", lecture_id=lecture_id, copied=True)
            return

        slides, guide = self._material(user_id, lecture_id)
        usage = generate.Usage()
        try:
            cards = generate.generate_flashcards(
                self.bedrock, self.cfg, self.settings, lecture_title=lecture.get("title") or "",
                slides=slides, study_guide=guide, usage=usage, lecture_id=lecture_id,
                deadline=self._deadline(context),
            )
        finally:
            self._record_usage(user_id, lecture_id, "flashcards", usage)
        self.store.put_flashcards(user_id, lecture_id, {
            "lecture_id": lecture_id, "cards": cards, "generated_at": now_iso(),
            "model_id": self.cfg.text_model_id,
        })
        self._flashcards_ready(user_id, lecture_id)
        log_event("flashcards_written", lecture_id=lecture_id, cards=len(cards), copied=False, **usage.as_dict())

    def _flashcards_ready(self, user_id: str, lecture_id: str) -> None:
        if self.store.set_flashcards_state(user_id, lecture_id, "ready") is None:
            # The lecture was deleted while we worked: do not leave its cards behind.
            self.storage.delete_prefix(keys.lecture_prefix(user_id, lecture_id))

    def _flashcards_failed(self, user_id: str, lecture_id: str, message: str, reason: str) -> None:
        if self.store.set_flashcards_state(user_id, lecture_id, "failed", error=message) is not None:
            log_event("flashcards_failed", lecture_id=lecture_id, reason=reason)

    # --- quiz ------------------------------------------------------------------
    def _quiz_job(self, message: dict, context: Any) -> None:
        user_id, lecture_id, quiz_id = message["user_id"], message["lecture_id"], message["quiz_id"]
        owner = self._owner(context)
        now = time.time()
        lease_s = self._remaining_ms(context) / 1000.0 + 5.0

        def claim(doc: dict) -> Any:
            if doc.get("status") != "generating":
                return False
            lease = doc.get("job_lease") or {}
            if lease and lease.get("owner") != owner and float(lease.get("expires_at") or 0) > now:
                return False
            doc["job_lease"] = {"owner": owner, "expires_at": round(now + lease_s, 3)}
            return True

        quiz = self.store.update_quiz(user_id, lecture_id, quiz_id, claim)
        if quiz is None:
            current = self.store.get_quiz(user_id, lecture_id, quiz_id)
            if current is None or current.get("status") != "generating":
                log_event("study_job_skipped", lecture_id=lecture_id, quiz_id=quiz_id, stage="quiz",
                          reason="quiz_gone" if current is None else "already_done")
                return
            log_event("quiz_busy", lecture_id=lecture_id, quiz_id=quiz_id)
            raise TransientError("the quiz is being written by another invocation")

        try:
            self._make_quiz(quiz, context)
        except ProcessingError as exc:
            self._quiz_failed(user_id, lecture_id, quiz_id, exc.user_message, exc.reason)
        except Exception as exc:
            def count(doc: dict) -> Any:
                if doc.get("status") != "generating":
                    return False
                doc["attempts_failed"] = int(doc.get("attempts_failed") or 0) + 1
                doc["job_lease"] = None
                return True

            saved = self.store.update_quiz(user_id, lecture_id, quiz_id, count)
            attempts = int(saved["attempts_failed"]) if saved else 0
            log_event("stage_error", lecture_id=lecture_id, quiz_id=quiz_id, stage="quiz", attempts=attempts,
                      error=type(exc).__name__, aws_code=error_code(exc), where=where_it_failed(exc))
            if attempts == 0:
                return                                  # deleted, or finished by someone else
            if attempts >= self.cfg.max_attempts:
                self._quiz_failed(user_id, lecture_id, quiz_id, RETRIES_MESSAGE, "max_attempts")
                return
            raise

    def _make_quiz(self, quiz: dict, context: Any) -> None:
        user_id, lecture_id, quiz_id = quiz["user_id"], quiz["lecture_id"], quiz["quiz_id"]
        lecture = self.repo.get_lecture(user_id, lecture_id)
        if lecture is None or lecture.get("status") != "completed":
            raise ProcessingError(LECTURE_UNAVAILABLE_MESSAGE, reason="lecture_unavailable")
        slides, guide = self._material(user_id, lecture_id)
        usage = generate.Usage()

        def save_partial(questions: List[dict]) -> None:
            # Keep what is already paid for, so a retried invocation only writes the rest.
            def mutate(doc: dict) -> Any:
                if doc.get("status") != "generating":
                    return False
                doc["questions"] = list(questions)
                return True

            self.store.update_quiz(user_id, lecture_id, quiz_id, mutate)

        try:
            questions = generate.generate_quiz_questions(
                self.bedrock, self.cfg, self.settings, lecture_title=lecture.get("title") or "",
                slides=slides, study_guide=guide, difficulty=quiz.get("difficulty") or "medium",
                count=int(quiz.get("requested_count") or quiz.get("count") or self.settings.quiz_min_questions),
                types=quiz.get("types") or [], usage=usage, existing=quiz.get("questions") or [],
                quiz_id=quiz_id, deadline=self._deadline(context), on_progress=save_partial,
            )
        finally:
            self._record_usage(user_id, lecture_id, "quiz", usage)

        def finish(doc: dict) -> Any:
            if doc.get("status") != "generating":
                return False
            doc.update(status="ready", questions=questions, count=len(questions), generated_at=now_iso(),
                       model_id=self.cfg.text_model_id, error_message=None, job_lease=None)
            return True

        if self.store.update_quiz(user_id, lecture_id, quiz_id, finish) is not None:
            log_event("quiz_written", lecture_id=lecture_id, quiz_id=quiz_id, questions=len(questions),
                      requested=quiz.get("requested_count"), difficulty=quiz.get("difficulty"), **usage.as_dict())

    def _quiz_failed(self, user_id: str, lecture_id: str, quiz_id: str, message: str, reason: str) -> None:
        def mutate(doc: dict) -> Any:
            if doc.get("status") != "generating":
                return False
            doc.update(status="failed", error_message=message, questions=[], job_lease=None)
            return True

        if self.store.update_quiz(user_id, lecture_id, quiz_id, mutate) is not None:
            log_event("quiz_failed", lecture_id=lecture_id, quiz_id=quiz_id, reason=reason)
