"""Where flashcards and quizzes live in S3, and the small documents around them.

    users/{user_id}/lectures/{lecture_id}/flashcards.json            {cards, generated_at, model_id}
    users/{user_id}/lectures/{lecture_id}/flashcards_progress.json   {progress: {card_id: "known"|"review"}}
    users/{user_id}/lectures/{lecture_id}/quizzes/{quiz_id}.json     a quiz with answers and attempts
    db/usage/quizzes/{yyyy-mm-dd}/{user_id}.json                     quizzes requested by a user that day

Everything of a lecture sits under the lecture prefix, so deleting the lecture
(or its course) removes it too. Generation state for flashcards is kept on the
lecture record (`flashcards_status`, ...), and study-tool token usage under
`metrics.study_tools`, apart from the lecture's processing metrics.

Updates are read-modify-write with S3 conditional writes (`S3Repo._update`).

Asking early. A student can ask for flashcards or a quiz while the lecture is
still waiting in line or being processed. Nothing can be written yet, so the
request is stored with status "queued" (`flashcards_status` on the lecture
record, `status` in the quiz document, plus `quizzes_waiting` on the lecture
record) and started by the processing function the moment the lecture is
completed.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, Iterable, List, Optional

from .. import storage as keys
from ..repo import S3Repo
from ..storage import PreconditionFailed, S3Storage
from ..util import log_event, now_iso

CARD_STATES = ("known", "review")
# "Asked for, waits until the lecture has finished processing" (flashcards and quizzes).
WAITING = "queued"
# Lecture statuses that still end in "completed" on their own: study tools can be asked for already.
LECTURE_ON_ITS_WAY = ("queued", "processing", "generating_study_guide")


def flashcards_key(user_id: str, lecture_id: str) -> str:
    return keys.lecture_prefix(user_id, lecture_id) + "flashcards.json"


def flashcards_progress_key(user_id: str, lecture_id: str) -> str:
    return keys.lecture_prefix(user_id, lecture_id) + "flashcards_progress.json"


def quizzes_prefix(user_id: str, lecture_id: str) -> str:
    return keys.lecture_prefix(user_id, lecture_id) + "quizzes/"


def quiz_key(user_id: str, lecture_id: str, quiz_id: str) -> str:
    return quizzes_prefix(user_id, lecture_id) + f"{quiz_id}.json"


def quiz_counter_key(user_id: str, day: str) -> str:
    return f"db/usage/quizzes/{day}/{user_id}.json"


class StudyStore:
    def __init__(self, storage: S3Storage, repo: S3Repo):
        self.storage = storage
        self.repo = repo

    # --- flashcards ------------------------------------------------------------
    def get_flashcards(self, user_id: str, lecture_id: str) -> Optional[dict]:
        found = self.storage.get_json(flashcards_key(user_id, lecture_id))
        return found[0] if found and isinstance(found[0], dict) else None

    def put_flashcards(self, user_id: str, lecture_id: str, document: dict) -> None:
        self.storage.put_json(flashcards_key(user_id, lecture_id), document)

    def delete_flashcards(self, user_id: str, lecture_id: str) -> None:
        self.storage.delete(flashcards_key(user_id, lecture_id))

    def copy_flashcards(self, user_id: str, source_lecture_id: str, lecture_id: str) -> bool:
        """Reuse the cards of the lecture this one was deduplicated from. False if it has none."""
        source = flashcards_key(user_id, source_lecture_id)
        if not self.storage.exists(source):
            return False
        self.storage.copy(source, flashcards_key(user_id, lecture_id))
        return True

    def set_flashcards_state(self, user_id: str, lecture_id: str, status: str, *,
                             error: Optional[str] = None, restart: bool = False) -> Optional[dict]:
        """Record generating / ready / failed on the lecture record. None if the lecture is gone."""
        def mutate(doc: dict) -> None:
            if status == "generating" and (restart or doc.get("flashcards_status") != "generating"):
                doc["flashcards_requested_at"] = now_iso()
                doc["flashcards_attempts"] = 0
            doc["flashcards_status"] = status
            doc["flashcards_error"] = error if status == "failed" else None

        return self.repo.update_lecture(user_id, lecture_id, mutate=mutate)

    def bump_flashcards_attempts(self, user_id: str, lecture_id: str) -> int:
        """Count one failed run of the flashcards job (0 if the lecture is gone)."""
        def mutate(doc: dict) -> None:
            doc["flashcards_attempts"] = int(doc.get("flashcards_attempts") or 0) + 1

        saved = self.repo.update_lecture(user_id, lecture_id, mutate=mutate)
        return int(saved["flashcards_attempts"]) if saved else 0

    def get_progress(self, user_id: str, lecture_id: str) -> Dict[str, str]:
        found = self.storage.get_json(flashcards_progress_key(user_id, lecture_id))
        progress = found[0].get("progress") if found and isinstance(found[0], dict) else None
        return {card: state for card, state in (progress or {}).items() if state in CARD_STATES}

    def set_progress(self, user_id: str, lecture_id: str, card_id: str, state: Optional[str]) -> Dict[str, str]:
        """Mark one card known / review, or clear it (state None). Returns the whole map."""
        def mutate(doc: dict) -> None:
            progress = doc.setdefault("progress", {})
            if state is None:
                progress.pop(card_id, None)
            else:
                progress[card_id] = state
            doc["updated_at"] = now_iso()

        saved = self.repo._update(flashcards_progress_key(user_id, lecture_id), mutate,
                                  default=lambda: {"progress": {}})
        return dict((saved or {}).get("progress") or {})

    # --- quizzes ---------------------------------------------------------------
    def create_quiz(self, quiz: dict) -> bool:
        try:
            self.storage.put_json(quiz_key(quiz["user_id"], quiz["lecture_id"], quiz["quiz_id"]), quiz,
                                  if_none_match=True)
            return True
        except PreconditionFailed:
            return False

    def get_quiz(self, user_id: str, lecture_id: str, quiz_id: str) -> Optional[dict]:
        found = self.storage.get_json(quiz_key(user_id, lecture_id, quiz_id))
        return found[0] if found and isinstance(found[0], dict) else None

    def update_quiz(self, user_id: str, lecture_id: str, quiz_id: str,
                    mutate: Callable[[dict], Any]) -> Optional[dict]:
        """Apply `mutate(quiz)` safely. None if the quiz is gone or `mutate` returned False."""
        return self.repo._update(quiz_key(user_id, lecture_id, quiz_id), mutate)

    def list_quizzes(self, user_id: str, lecture_id: str) -> List[dict]:
        quiz_keys = [key for key in self.storage.list_keys(quizzes_prefix(user_id, lecture_id))
                     if key.endswith(".json")]
        return [doc for doc in self.storage.get_json_many(quiz_keys) if isinstance(doc, dict)]

    def start_waiting_quizzes(self, user_id: str, lecture_id: str, send: Callable[[dict], Any],
                              quizzes: Optional[Iterable[dict]] = None) -> int:
        """Start every quiz of a COMPLETED lecture that was asked for while it was processed.

        `send` hands one job message to the processing function. Each quiz is
        moved from "queued" to "generating" with a conditional write first, so
        two callers never start the same quiz twice. Returns how many were started.
        """
        started = 0
        if quizzes is None:
            quizzes = self.list_quizzes(user_id, lecture_id)
        for quiz in quizzes:
            quiz_id = quiz.get("quiz_id")
            if quiz.get("status") != WAITING or not quiz_id:
                continue

            def begin(doc: dict) -> Any:
                if doc.get("status") != WAITING:
                    return False
                # The "is it stuck?" clock of a quiz starts now, not when it was asked for.
                doc.update(status="generating", generation_started_at=now_iso())
                return True

            if self.update_quiz(user_id, lecture_id, quiz_id, begin) is None:
                continue                                    # started by someone else, or deleted
            try:
                send({"type": "quiz", "user_id": user_id, "lecture_id": lecture_id, "quiz_id": quiz_id})
                started += 1
            except Exception as exc:
                def wait_again(doc: dict) -> Any:
                    if doc.get("status") != "generating" or doc.get("job_lease"):
                        return False
                    doc.update(status=WAITING, generation_started_at=None)
                    return True

                # Still waiting: the next time the student looks at the quiz, the API starts it.
                self.update_quiz(user_id, lecture_id, quiz_id, wait_again)
                log_event("study_job_not_started", lecture_id=lecture_id, quiz_id=quiz_id, stage="quiz",
                          error=type(exc).__name__)
        return started

    # --- limits and usage --------------------------------------------------------
    def count_quiz_request(self, user_id: str, day: str, limit: int) -> bool:
        """Count one quiz request for today. False (and nothing counted) when the limit is reached."""
        def mutate(doc: dict) -> Any:
            if int(doc.get("count") or 0) >= limit:
                return False
            doc["count"] = int(doc.get("count") or 0) + 1
            doc["updated_at"] = now_iso()
            return True

        saved = self.repo._update(quiz_counter_key(user_id, day), mutate,
                                  default=lambda: {"day": day, "count": 0})
        return saved is not None

    def add_usage(self, user_id: str, lecture_id: str, kind: str, usage: Dict[str, Any]) -> None:
        """Add one job's tokens, time and cost to the lecture's `metrics.study_tools`.

        `kind` is "flashcards" or "quiz". Kept apart from the processing metrics
        so the text / multimodal / hybrid comparison (SPEC 13) is not distorted
        by how many quizzes a student happened to generate.
        """
        if not usage.get("model_calls") and not usage.get("retries"):
            return

        def mutate(doc: dict) -> None:
            tools = doc.setdefault("metrics", {}).setdefault("study_tools", {})
            tools["input_tokens"] = int(tools.get("input_tokens") or 0) + int(usage.get("input_tokens") or 0)
            tools["output_tokens"] = int(tools.get("output_tokens") or 0) + int(usage.get("output_tokens") or 0)
            tools["model_invocations"] = int(tools.get("model_invocations") or 0) + int(usage.get("model_calls") or 0)
            tools["inference_ms"] = int(tools.get("inference_ms") or 0) + int(usage.get("latency_ms") or 0)
            tools["retries"] = int(tools.get("retries") or 0) + int(usage.get("retries") or 0)
            tools["estimated_cost_usd"] = round(
                float(tools.get("estimated_cost_usd") or 0.0) + float(usage.get("cost_usd") or 0.0), 8)
            counter = f"{kind}_generations"
            tools[counter] = int(tools.get(counter) or 0) + 1

        self.repo.update_lecture(user_id, lecture_id, mutate=mutate)
