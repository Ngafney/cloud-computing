"""The processing queue: which of a user's lectures are being processed, and which wait.

SQS is blocked in the lab account, so there is no queue service. The "queue" is
the user's own lecture records in S3:

    awaiting_upload   the upload link was handed out, the PDF is not in S3 yet
    queued            the PDF is in S3 and waits for a processing slot
    processing        it has a slot and is being worked on
    generating_study_guide   (still holds its slot)
    completed / failed       the slot is free again

At most `MAX_ACTIVE_LECTURES_PER_USER` lectures of one user hold a slot. The
others wait with status `queued` and are started oldest upload first
(`created_at`). Users never wait for each other.

A slot is taken with ONE conditional write on lecture.json (`queued` ->
`processing`, S3 `If-Match`). Whoever wins that write sends the lecture's
"start" message; everybody else sees the lecture as taken. So two lectures that
finish at the same moment cannot start the same waiting lecture twice, and a
second start for a lecture that is already running changes nothing.

Who looks for a free slot (all three call `claim_waiting`):
  * the processing function when a PDF arrives (the S3 upload event),
  * the processing function when a lecture completes or fails,
  * the API when a lecture is deleted, and as a safety net whenever it lists
    lectures or reports the status of a waiting one (handlers/api.py).
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Optional

from .config import Config
from .repo import S3Repo
from .util import now_iso, seconds_since

WAITING_STATUS = "queued"
PROCESSING_STATUSES = ("processing", "generating_study_guide")


def _upload_order(lecture: dict) -> tuple:
    return (str(lecture.get("created_at") or ""), str(lecture.get("lecture_id") or ""))


@dataclass
class QueueView:
    """One user's queue at one moment."""

    limit: int
    processing: List[dict] = field(default_factory=list)   # they hold the slots
    waiting: List[dict] = field(default_factory=list)      # oldest upload first

    @property
    def free_slots(self) -> int:
        return max(0, self.limit - len(self.processing))

    def positions(self) -> Dict[str, int]:
        """lecture_id -> place in line, 1 = next to start."""
        return {lecture["lecture_id"]: index for index, lecture in enumerate(self.waiting, start=1)}

    def position(self, lecture_id: str) -> Optional[int]:
        return self.positions().get(lecture_id)


class LectureQueue:
    # Enough rounds to fill every slot even when other invocations take lectures in between.
    _MAX_ROUNDS = 8

    def __init__(self, cfg: Config, repo: S3Repo, clock: Callable[[], float] = time.time):
        self.cfg = cfg
        self.repo = repo
        self._clock = clock

    # --- reading -------------------------------------------------------------
    def is_stale(self, lecture: dict) -> bool:
        """Processing started but nothing has happened for too long (there is no dead-letter queue).

        A lecture that is still waiting in line is never stale: the clock only
        starts when it gets a slot (taking the slot writes `updated_at`).
        """
        return (lecture.get("status") in PROCESSING_STATUSES
                and seconds_since(lecture.get("updated_at"), self._clock()) > self.cfg.stale_processing_s)

    def holds_slot(self, lecture: dict) -> bool:
        """Is this lecture using a processing slot? A stuck lecture is not: it must not block the line."""
        return lecture.get("status") in PROCESSING_STATUSES and not self.is_stale(lecture)

    def view(self, user_id: str, lectures: Optional[Iterable[dict]] = None) -> QueueView:
        """Who is being processed and who waits. Pass `lectures` if they were read already."""
        if lectures is None:
            lectures = self.repo.list_lectures(user_id)
        lectures = list(lectures)
        return QueueView(
            limit=max(1, self.cfg.max_active_lectures_per_user),
            processing=[lecture for lecture in lectures if self.holds_slot(lecture)],
            waiting=sorted((lecture for lecture in lectures if lecture.get("status") == WAITING_STATUS),
                           key=_upload_order),
        )

    def never_started(self, view: QueueView) -> List[dict]:
        """Lectures that got a slot a while ago but whose first step never ran (a lost invocation)."""
        now = self._clock()
        found = []
        for lecture in view.processing:
            lease = lecture.get("lease") or {}
            if lecture.get("status") != "processing" or lecture.get("slide_count"):
                continue
            if lease and float(lease.get("expires_at") or 0) > now:
                continue                    # an invocation is working on it right now
            if seconds_since(lecture.get("started_at") or lecture.get("updated_at"), now) \
                    > self.cfg.queue_restart_after_s:
                found.append(lecture)
        return found

    # --- taking and giving back a slot -----------------------------------------
    def claim_waiting(self, user_id: str, view: Optional[QueueView] = None,
                      eligible: Optional[Callable[[dict], bool]] = None) -> List[dict]:
        """Give every free slot to the lecture that has waited longest.

        Returns the lectures this call moved from `queued` to `processing`. The
        caller must now send each of them a "start" message, or hand the slot
        back with `release`. `eligible` can hold back the lecture at the head of
        the line; the lectures behind it then wait too, so the order is kept.
        """
        claimed: List[dict] = []
        for _ in range(self._MAX_ROUNDS):
            if view is None:
                view = self.view(user_id)
            if claimed and len(view.processing) > view.limit:
                # Two invocations took different lectures for the same slot (this can only
                # happen when an older upload joined the line in between). Step back and
                # look again: the next round goes for the same lecture as everybody else.
                self.release(claimed.pop())
                view = None
                continue
            if view.free_slots < 1 or not view.waiting:
                break
            target = view.waiting[0]
            if eligible is not None and not eligible(target):
                break
            saved = self.repo.update_lecture(
                user_id, target["lecture_id"],
                {"status": "processing", "started_at": now_iso(), "error_message": None},
                expected_status=(WAITING_STATUS,),
            )
            if saved is not None:
                claimed.append(saved)
            view = None     # read again: someone else may have taken it, or a slot may be gone
        return claimed

    def release(self, lecture: dict) -> bool:
        """Put a lecture that was just claimed back in line (its "start" message could not be sent)."""
        started_at = lecture.get("started_at")
        now = self._clock()

        def put_back(doc: dict) -> bool:
            lease = doc.get("lease") or {}
            working = bool(lease) and float(lease.get("expires_at") or 0) > now
            if doc.get("started_at") != started_at or doc.get("slide_count") or working:
                return False            # it did start after all: leave it alone
            doc.update(status=WAITING_STATUS, started_at=None)
            return True

        saved = self.repo.update_lecture(
            lecture["user_id"], lecture["lecture_id"], expected_status=("processing",), mutate=put_back)
        return saved is not None
