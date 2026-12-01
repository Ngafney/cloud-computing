"""The tutor's daily question limit and its metrics, kept in S3.

One small document per user per UTC day:

    users/{user_id}/tutor/usage/{yyyy-mm-dd}.json

It holds the number of questions asked today (the limit, SPEC section 11) and
running totals of latency, tokens and cost (SPEC section 13). It never holds a
question or an answer: conversations are not stored on the server at all.

Updates use S3 conditional writes (through the repo's read-modify-write loop),
so two questions sent at the same moment cannot both take the last free slot.
"""
from __future__ import annotations

from typing import Any, Dict, List

from ..errors import LimitReached
from ..util import now_iso

LIMIT_CODE = "tutor_limit_reached"
MAX_DAYS_REPORTED = 60

_TOTALS = ("input_tokens", "output_tokens", "embedding_tokens", "retrieved_slides",
           "retrieval_ms", "inference_ms")
_COUNTERS = ("images", "unsupported", "semantic", "keyword", "hybrid")
TUTOR_METRIC_COLUMNS = [
    "day", "questions", "input_tokens", "output_tokens", "embedding_tokens", "retrieved_slides",
    "retrieval_ms", "inference_ms", "avg_retrieval_ms", "avg_inference_ms",
    "estimated_cost_usd", "avg_cost_usd", "semantic", "keyword", "hybrid", "images", "unsupported",
]


def usage_prefix(user_id: str) -> str:
    return f"users/{user_id}/tutor/usage/"


def usage_key(user_id: str, day: str) -> str:
    return f"{usage_prefix(user_id)}{day}.json"


def _empty(day: str) -> dict:
    return {"day": day, "reserved": 0, "answered": 0, "estimated_cost_usd": 0.0,
            **{name: 0 for name in _TOTALS + _COUNTERS}}


def limit_message(limit: int) -> str:
    return (f"You have used all {limit} tutor questions for today. "
            "The limit resets at midnight UTC, and your slides and study guides are still available.")


class TutorUsage:
    def __init__(self, repo: Any):
        self._repo = repo

    def used_today(self, user_id: str, day: str) -> int:
        found = self._repo.storage.get_json(usage_key(user_id, day))
        return int(found[0].get("reserved") or 0) if found else 0

    def reserve(self, user_id: str, day: str, limit: int) -> int:
        """Take one of today's question slots. Returns how many are used now.

        Raises LimitReached (429 `tutor_limit_reached`) when none is left.
        The slot is taken BEFORE the model is called, so a burst of requests
        cannot overspend.
        """
        def mutate(doc: dict) -> Any:
            if int(doc.get("reserved") or 0) >= limit:
                return False
            doc["reserved"] = int(doc.get("reserved") or 0) + 1
            doc["updated_at"] = now_iso()
            return True

        saved = self._repo._update(usage_key(user_id, day), mutate, default=lambda: _empty(day))
        if saved is None:
            raise LimitReached(limit_message(limit), code=LIMIT_CODE)
        return int(saved["reserved"])

    def release(self, user_id: str, day: str) -> None:
        """Give a slot back when the question could not be answered (the student is not charged for our errors)."""
        def mutate(doc: dict) -> Any:
            if int(doc.get("reserved") or 0) <= 0:
                return False
            doc["reserved"] = int(doc["reserved"]) - 1
            doc["updated_at"] = now_iso()
            return True

        self._repo._update(usage_key(user_id, day), mutate)

    def record(self, user_id: str, day: str, *, retrieval_mode: str, image_attached: bool,
               supported: bool, estimated_cost_usd: float, **totals: int) -> None:
        """Add one answered question to the day's totals. Numbers only."""
        def mutate(doc: dict) -> None:
            doc["answered"] = int(doc.get("answered") or 0) + 1
            for name in _TOTALS:
                doc[name] = int(doc.get(name) or 0) + int(totals.get(name) or 0)
            doc["estimated_cost_usd"] = round(
                float(doc.get("estimated_cost_usd") or 0.0) + float(estimated_cost_usd), 8)
            if retrieval_mode in ("semantic", "keyword", "hybrid"):
                doc[retrieval_mode] = int(doc.get(retrieval_mode) or 0) + 1
            if image_attached:
                doc["images"] = int(doc.get("images") or 0) + 1
            if not supported:
                doc["unsupported"] = int(doc.get("unsupported") or 0) + 1
            doc["updated_at"] = now_iso()

        self._repo._update(usage_key(user_id, day), mutate, default=lambda: _empty(day))

    def daily_rows(self, user_id: str) -> List[dict]:
        """Daily totals for GET /metrics, newest day first. Days without an answer are left out."""
        storage = self._repo.storage
        day_keys = sorted((key for key in storage.list_keys(usage_prefix(user_id)) if key.endswith(".json")),
                          reverse=True)[:MAX_DAYS_REPORTED]
        rows = [daily_row(doc) for doc in storage.get_json_many(day_keys) if isinstance(doc, dict)]
        return [row for row in rows if row["questions"] > 0]


def daily_row(doc: Dict[str, Any]) -> dict:
    """A stored usage document -> one row of the `tutor` array in GET /metrics."""
    questions = int(doc.get("answered") or 0)
    cost = float(doc.get("estimated_cost_usd") or 0.0)
    row = {"day": str(doc.get("day") or ""), "questions": questions}
    for name in _TOTALS + _COUNTERS:
        row[name] = int(doc.get(name) or 0)
    row["avg_retrieval_ms"] = round(row["retrieval_ms"] / questions) if questions else 0
    row["avg_inference_ms"] = round(row["inference_ms"] / questions) if questions else 0
    row["estimated_cost_usd"] = round(cost, 6)
    row["avg_cost_usd"] = round(cost / questions, 6) if questions else 0.0
    return {column: row[column] for column in TUTOR_METRIC_COLUMNS}
