"""The "database": small JSON documents in S3 (see storage.py for the key layout).

DynamoDB is blocked in the lab account, so records live in the data bucket.
Updates use optimistic concurrency: read the document and its ETag, change it,
and write it back with If-Match. If someone else wrote in between, S3 rejects
the write and we simply read again and retry.
"""
from __future__ import annotations

import random
import time
from typing import Any, Callable, Iterable, List, Optional, Set, Tuple

from . import storage as keys
from .errors import TransientError
from .storage import PreconditionFailed, S3Storage
from .util import now_iso

Mutator = Callable[[dict], Any]


def empty_metrics(model_id: str) -> dict:
    """A fresh `LectureMetrics` object (docs/API.md)."""
    return {
        "text_slides": 0,
        "multimodal_slides": 0,
        "skipped_slides": 0,        # title / section / filler slides: a fixed note, no model call
        "incremental_slides": 0,    # animation builds: only what is new was explained
        "input_tokens": 0,
        "output_tokens": 0,
        "model_invocations": 0,
        "inference_ms": 0,
        "retries": 0,
        "estimated_cost_usd": 0.0,
        "processing_ms": None,
        "model_id": model_id,
        "deduplicated_from": None,
    }


class S3Repo:
    RMW_ATTEMPTS = 8

    def __init__(self, storage: S3Storage, sleep: Callable[[float], None] = time.sleep):
        self.storage = storage
        self._sleep = sleep

    # --- optimistic read-modify-write ----------------------------------------
    def _update(self, key: str, mutate: Mutator,
                default: Optional[Callable[[], dict]] = None) -> Optional[dict]:
        """Apply `mutate(doc)` and save. Returns the saved document.

        Returns None when the document does not exist (and no `default` factory
        was given) or when `mutate` returns False (meaning: leave it unchanged).
        """
        for attempt in range(self.RMW_ATTEMPTS):
            found = self.storage.get_json(key)
            if found is None:
                if default is None:
                    return None
                document, etag = default(), None
            else:
                document, etag = found
            if mutate(document) is False:
                return None
            try:
                if etag is None:
                    self.storage.put_json(key, document, if_none_match=True)
                else:
                    self.storage.put_json(key, document, if_match=etag)
                return document
            except PreconditionFailed:
                self._sleep(random.uniform(0.02, 0.08) * (attempt + 1))
        raise TransientError(f"could not save {key.rsplit('/', 1)[-1]}: too many concurrent updates")

    # --- courses -------------------------------------------------------------
    def put_course(self, course: dict) -> None:
        self.storage.put_json(keys.course_key(course["user_id"], course["course_id"]), course)

    def get_course(self, user_id: str, course_id: str) -> Optional[dict]:
        found = self.storage.get_json(keys.course_key(user_id, course_id))
        return found[0] if found else None

    def list_courses(self, user_id: str) -> List[dict]:
        course_keys = [k for k in self.storage.list_keys(keys.courses_prefix(user_id)) if k.endswith(".json")]
        return [doc for doc in self.storage.get_json_many(course_keys) if isinstance(doc, dict)]

    def update_course(self, user_id: str, course_id: str, fields: dict) -> Optional[dict]:
        def mutate(doc: dict) -> None:
            doc.update(fields)
            doc["updated_at"] = now_iso()

        return self._update(keys.course_key(user_id, course_id), mutate)

    def delete_course(self, user_id: str, course_id: str) -> None:
        self.storage.delete(keys.course_key(user_id, course_id))

    # --- lectures ------------------------------------------------------------
    def put_lecture(self, lecture: dict) -> None:
        self.storage.put_json(keys.lecture_key(lecture["user_id"], lecture["lecture_id"]), lecture)

    def get_lecture(self, user_id: str, lecture_id: str) -> Optional[dict]:
        found = self.storage.get_json(keys.lecture_key(user_id, lecture_id))
        return found[0] if found else None

    def list_lectures(self, user_id: str) -> List[dict]:
        lecture_ids = self.storage.list_child_names(keys.lectures_prefix(user_id))
        documents = self.storage.get_json_many(keys.lecture_key(user_id, lid) for lid in lecture_ids)
        return [doc for doc in documents if isinstance(doc, dict)]

    def update_lecture(self, user_id: str, lecture_id: str, fields: Optional[dict] = None, *,
                       expected_status: Optional[Iterable[str]] = None,
                       mutate: Optional[Mutator] = None) -> Optional[dict]:
        """Change a lecture record safely. Returns the saved record.

        Returns None (and writes nothing) if the lecture no longer exists, if its
        status is not one of `expected_status`, or if `mutate` returns False.
        """
        allowed = set(expected_status) if expected_status is not None else None

        def apply(doc: dict) -> Any:
            if allowed is not None and doc.get("status") not in allowed:
                return False
            if fields:
                doc.update(fields)
            if mutate is not None and mutate(doc) is False:
                return False
            doc["updated_at"] = now_iso()
            return True

        return self._update(keys.lecture_key(user_id, lecture_id), apply)

    def add_usage(self, user_id: str, lecture_id: str, *, input_tokens: int = 0, output_tokens: int = 0,
                  invocations: int = 0, inference_ms: int = 0, retries: int = 0,
                  cost_usd: float = 0.0) -> None:
        """Add token/cost/latency numbers to a lecture's metrics."""
        def mutate(doc: dict) -> None:
            metrics = doc.setdefault("metrics", {})
            metrics["input_tokens"] = int(metrics.get("input_tokens") or 0) + int(input_tokens)
            metrics["output_tokens"] = int(metrics.get("output_tokens") or 0) + int(output_tokens)
            metrics["model_invocations"] = int(metrics.get("model_invocations") or 0) + int(invocations)
            metrics["inference_ms"] = int(metrics.get("inference_ms") or 0) + int(inference_ms)
            metrics["retries"] = int(metrics.get("retries") or 0) + int(retries)
            metrics["estimated_cost_usd"] = round(
                float(metrics.get("estimated_cost_usd") or 0.0) + float(cost_usd), 8)

        self.update_lecture(user_id, lecture_id, mutate=mutate)

    def bump_attempts(self, user_id: str, lecture_id: str, stage: str) -> int:
        """Count one failed run of a processing stage. Returns the new count (0 if the lecture is gone)."""
        def mutate(doc: dict) -> None:
            attempts = doc.setdefault("attempts", {})
            attempts[stage] = int(attempts.get(stage) or 0) + 1

        saved = self.update_lecture(user_id, lecture_id, mutate=mutate)
        return int(saved["attempts"][stage]) if saved else 0

    def acquire_lease(self, user_id: str, lecture_id: str, owner: str, ttl_s: float,
                      now: Optional[float] = None) -> Tuple[Optional[dict], bool]:
        """Make `owner` the only worker on this lecture for `ttl_s` seconds.

        Returns (lecture, True) when acquired, (lecture, False) when another
        worker holds an unexpired lease, and (None, False) when the lecture is gone.
        """
        now = time.time() if now is None else now

        def mutate(doc: dict) -> Any:
            lease = doc.get("lease") or {}
            if lease and lease.get("owner") != owner and float(lease.get("expires_at") or 0) > now:
                return False
            doc["lease"] = {"owner": owner, "expires_at": round(now + ttl_s, 3)}
            return True

        saved = self.update_lecture(user_id, lecture_id, mutate=mutate)
        if saved is not None:
            return saved, True
        return self.get_lecture(user_id, lecture_id), False

    def release_lease(self, user_id: str, lecture_id: str, owner: str) -> None:
        def mutate(doc: dict) -> Any:
            if (doc.get("lease") or {}).get("owner") != owner:
                return False
            doc["lease"] = None
            return True

        self.update_lecture(user_id, lecture_id, mutate=mutate)

    # --- processing queue: what the API's safety net started, and when ---------
    def recent_queue_kicks(self, user_id: str, now: float, window_s: float) -> Set[str]:
        """Ids of the lectures the API started (or tried to start) in the last `window_s` seconds."""
        found = self.storage.get_json(keys.queue_kick_key(user_id))
        kicked = found[0].get("kicked") if found and isinstance(found[0], dict) else None
        return {lecture_id for lecture_id, at in (kicked or {}).items() if now - float(at or 0) < window_s}

    def record_queue_kicks(self, user_id: str, lecture_ids: Iterable[str], now: float, window_s: float) -> None:
        lecture_ids = list(lecture_ids)

        def mutate(doc: dict) -> None:
            kept = {lecture_id: at for lecture_id, at in (doc.get("kicked") or {}).items()
                    if now - float(at or 0) < window_s}
            kept.update({lecture_id: round(now, 3) for lecture_id in lecture_ids})
            doc["kicked"] = kept

        self._update(keys.queue_kick_key(user_id), mutate, default=lambda: {"kicked": {}})

    # --- daily spend guard ---------------------------------------------------
    def get_daily_spend(self, day: str) -> float:
        found = self.storage.get_json(keys.db_spend_key(day))
        return float(found[0].get("estimated_cost_usd") or 0.0) if found else 0.0

    def add_daily_spend(self, day: str, cost_usd: float) -> None:
        def mutate(doc: dict) -> None:
            doc["estimated_cost_usd"] = round(float(doc.get("estimated_cost_usd") or 0.0) + float(cost_usd), 8)
            doc["model_invocations"] = int(doc.get("model_invocations") or 0) + 1
            doc["updated_at"] = now_iso()

        self._update(keys.db_spend_key(day), mutate,
                     default=lambda: {"day": day, "estimated_cost_usd": 0.0, "model_invocations": 0})

    # --- sign-in -------------------------------------------------------------
    def get_user(self, email: str) -> Optional[dict]:
        found = self.storage.get_json(keys.db_user_key(email))
        return found[0] if found else None

    def create_user(self, user: dict) -> bool:
        """Create a sign-in profile. Returns False if that e-mail already has one."""
        try:
            self.storage.put_json(keys.db_user_key(user["email"]), user, if_none_match=True)
            return True
        except PreconditionFailed:
            return False

    def save_user(self, user: dict) -> None:
        self.storage.put_json(keys.db_user_key(user["email"]), user)

    def get_login_failures(self, email: str) -> Optional[dict]:
        found = self.storage.get_json(keys.db_loginfail_key(email))
        return found[0] if found else None

    def record_login_failure(self, email: str, now: float, window_s: int) -> int:
        def mutate(doc: dict) -> None:
            if float(doc.get("expires_at") or 0) <= now:
                doc["failed"] = 0
            doc["failed"] = int(doc.get("failed") or 0) + 1
            doc["expires_at"] = int(now + window_s)

        saved = self._update(keys.db_loginfail_key(email), mutate,
                             default=lambda: {"failed": 0, "expires_at": 0})
        return int(saved["failed"]) if saved else 0

    def clear_login_failures(self, email: str) -> None:
        self.storage.delete(keys.db_loginfail_key(email))

    def get_or_create_secret(self, candidate: str) -> str:
        """Return the stored token-signing secret, storing `candidate` if there is none yet."""
        found = self.storage.get_json(keys.DB_AUTH_SECRET_KEY)
        if found:
            return found[0]["secret_b64"]
        try:
            self.storage.put_json(
                keys.DB_AUTH_SECRET_KEY,
                {"secret_b64": candidate, "created_at": now_iso()},
                if_none_match=True,
            )
            return candidate
        except PreconditionFailed:      # another container created it a moment ago
            found = self.storage.get_json(keys.DB_AUTH_SECRET_KEY)
            if not found:
                raise TransientError("could not read the signing secret")
            return found[0]["secret_b64"]
