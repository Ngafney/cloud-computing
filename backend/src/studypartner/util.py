"""Small helpers: time, ids, AWS error codes and structured logging."""
from __future__ import annotations

import json
import os
import re
import traceback
import unicodedata
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

ID_RE = re.compile(r"^[A-Za-z0-9-]{1,64}$")


def now_iso() -> str:
    """Current time as an ISO-8601 UTC string, e.g. 2026-01-31T12:00:00.123Z."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def epoch_to_iso(epoch_seconds: float) -> str:
    moment = datetime.fromtimestamp(epoch_seconds, timezone.utc)
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def today_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def ms_between(start_iso: Optional[str], end_iso: Optional[str]) -> Optional[int]:
    if not start_iso or not end_iso:
        return None
    try:
        start = datetime.fromisoformat(start_iso.replace("Z", "+00:00"))
        end = datetime.fromisoformat(end_iso.replace("Z", "+00:00"))
    except ValueError:
        return None
    return max(0, int((end - start).total_seconds() * 1000))


def seconds_since(iso_time: Any, now: float) -> float:
    """Seconds between an ISO-8601 time and `now` (epoch seconds); infinity if it cannot be read."""
    try:
        moment = datetime.fromisoformat(str(iso_time).replace("Z", "+00:00"))
    except ValueError:
        return float("inf")
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return now - moment.timestamp()


_DIGITS_RE = re.compile(r"([0-9]+)")


def natural_key(text: Any) -> tuple:
    """Sort key for titles: ignores case and accents, and compares numbers as numbers.

    "CH 2" comes before "CH 10", and "Lecture 9" before "lecture 10". It is the
    backend's version of the frontend's
    `a.localeCompare(b, undefined, {numeric: true, sensitivity: "base"})`.
    """
    plain = unicodedata.normalize("NFKD", str(text or ""))
    plain = "".join(ch for ch in plain if not unicodedata.combining(ch)).casefold()
    key = []
    for part in _DIGITS_RE.split(" ".join(plain.split())):
        if not part:
            continue
        # (0, number) sorts before (1, text): digits come before letters, as in a dictionary.
        key.append((0, int(part), "") if part[0] in "0123456789" else (1, 0, part))
    return tuple(key)


def new_id() -> str:
    return str(uuid.uuid4())


def is_valid_id(value: Any) -> bool:
    return isinstance(value, str) and bool(ID_RE.match(value))


def error_code(exc: BaseException) -> str:
    """The AWS error code of a botocore ClientError ('' for anything else).

    Reading it this way (instead of importing botocore) keeps the business
    logic importable and testable without the AWS SDK.
    """
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        return str((response.get("Error") or {}).get("Code") or "")
    return ""


def http_status(exc: BaseException) -> int:
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        try:
            return int((response.get("ResponseMetadata") or {}).get("HTTPStatusCode") or 0)
        except (TypeError, ValueError):
            return 0
    return 0


def where_it_failed(exc: BaseException, limit: int = 6) -> list:
    """Where an exception happened, as 'file.py:123 in function' entries.

    Deliberately leaves out the exception message and local values: those can
    contain document text, which must never reach the logs.
    """
    frames = traceback.extract_tb(exc.__traceback__)[-limit:]
    return [f"{os.path.basename(frame.filename)}:{frame.lineno} in {frame.name}" for frame in frames]


def log_event(event: str, **fields: Any) -> None:
    """Write one JSON line to CloudWatch Logs.

    Callers must only pass ids, counts, timings and short status strings —
    never document text, model output, file names, e-mail addresses or passwords.
    """
    record = {"event": event, "ts": now_iso()}
    record.update(fields)
    print(json.dumps(record, default=str, separators=(",", ":")), flush=True)
