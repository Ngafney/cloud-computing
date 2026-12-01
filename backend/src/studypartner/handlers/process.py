"""Processing Lambda: PDF -> slide explanations -> study guide.

It is invoked asynchronously in three ways (see docs in backend/README.md):

  start     S3 "object created" event for .../original.pdf, or
            {"type": "start", "user_id", "lecture_id"} for a lecture that waited in line.
            First it needs a processing slot (lecture_queue.py): if the user
            already has two lectures in progress, the lecture is marked `queued`
            and nothing else happens. With a slot: validate the PDF, reuse
            earlier results if it is a duplicate, otherwise look at the whole
            deck once (which slides are titles, section dividers, filler or
            animation builds: slide_analysis.py) and send the first batch.
  batch     {"type": "batch", "user_id", "lecture_id", "start"}
            explain a few slides, then send the next batch (or finalize).
  finalize  {"type": "finalize", "user_id", "lecture_id"}
            write the study guide and mark the lecture `completed`.

Every step is idempotent: slides that already exist in S3 are skipped, and an
existing study guide is not regenerated. One lecture is worked on by one
invocation at a time (a short lease in lecture.json), so duplicate events
cannot double the AI cost.

When a lecture completes or fails, its slot goes to the user's oldest waiting
lecture: this function takes the slot for it and sends its "start" message.
Every message carries `hops`, the number of invocations in the chain so far.
Lambda stops a chain after about 16, so a finished lecture only hands over
inside its own chain when a whole lecture still fits; otherwise the API starts
the waiting lecture on the student's next request (a new chain).

Flashcards and practice quizzes (study/jobs.py) hook in at two places: the
cards of a new lecture are made at the end of `finalize`, and the messages
{"type": "flashcards"} and {"type": "quiz"} are passed on to `Processor.study`.
"""
from __future__ import annotations

import time
from typing import Any, Dict, Iterator, List, Optional, Set
from urllib.parse import unquote_plus

from .. import generation
from .. import pdf as pdf_tools
from .. import prompts, slide_analysis
from .. import storage as keys
from ..bedrock import BedrockClient
from ..config import LECTURE_CHAIN_HOPS, Config
from ..errors import ProcessingError, TransientError
from ..invoker import LambdaInvoker
from ..lecture_queue import WAITING_STATUS, LectureQueue
from ..repo import S3Repo
from ..storage import S3Storage
from ..tutor import index as tutor_index
from ..study import jobs as study_jobs
from ..util import (error_code, is_valid_id, log_event, ms_between, new_id, now_iso, seconds_since,
                    where_it_failed)

RETRIES_MESSAGE = (
    "Processing this lecture failed after several attempts. Please delete it and upload it again later."
)
MISSING_PDF_MESSAGE = "The uploaded PDF could not be found. Please upload it again."
_UNFINISHED = ("awaiting_upload", "queued", "processing", "generating_study_guide")
# Which `metrics` counter a slide adds to, by its `processing_method`.
_METHOD_COUNTERS = {"multimodal": "multimodal_slides", "skipped": "skipped_slides", "text": "text_slides"}


class Processor:
    # Flashcards and practice quizzes (study/jobs.py). None means they are switched off;
    # `build_processor` switches them on with `study_jobs.StudyJobs.attach`.
    study: Any = None

    def __init__(self, cfg: Config, storage: S3Storage, repo: S3Repo, bedrock: BedrockClient,
                 invoker: Any):
        self.cfg = cfg
        self.storage = storage
        self.repo = repo
        self.bedrock = bedrock
        self.invoker = invoker
        self.queue = LectureQueue(cfg, repo)

    # --- entry point ---------------------------------------------------------
    def handle(self, event: Any, context: Any = None) -> dict:
        messages = list(self._messages(event))
        first_error: Optional[BaseException] = None
        for message in messages:
            try:
                self._run(message, context)
            except Exception as exc:  # finish the other records, then let Lambda retry
                first_error = first_error or exc
        if first_error is not None:
            raise first_error
        return {"handled": len(messages)}

    def _messages(self, event: Any) -> Iterator[dict]:
        """Turn the Lambda event into internal messages; anything unexpected is ignored."""
        if not isinstance(event, dict):
            log_event("ignored_event", reason="not_an_object")
            return
        if event.get("Event") == "s3:TestEvent":
            log_event("ignored_event", reason="s3_test_event")
            return
        if isinstance(event.get("Records"), list):
            for record in event["Records"]:
                if not isinstance(record, dict) or record.get("eventSource") != "aws:s3":
                    continue
                if not str(record.get("eventName", "")).startswith("ObjectCreated"):
                    continue
                key = unquote_plus(str(((record.get("s3") or {}).get("object") or {}).get("key") or ""))
                parsed = keys.parse_pdf_key(key)
                if parsed is None:
                    log_event("ignored_event", reason="not_a_lecture_pdf")
                    continue
                yield {"type": "start", "user_id": parsed[0], "lecture_id": parsed[1], "hops": 1}
            return
        study_message = study_jobs.parse_message(event) if self.study is not None else None
        if study_message is not None:       # {"type": "flashcards" | "quiz", ...}
            yield study_message
            return
        kind = event.get("type")
        if kind in ("start", "batch", "finalize", "embed") and is_valid_id(event.get("user_id")) \
                and is_valid_id(event.get("lecture_id")):
            message = {"type": kind, "user_id": event["user_id"], "lecture_id": event["lecture_id"]}
            if kind != "embed":
                # How many invocations this chain has had, this one included (see _chain_has_room).
                try:
                    message["hops"] = max(1, int(event.get("hops") or 1))
                except (TypeError, ValueError):
                    message["hops"] = 1
            if kind == "batch":
                try:
                    message["start"] = max(1, int(event.get("start") or 1))
                except (TypeError, ValueError):
                    message["start"] = 1
            yield message
            return
        log_event("ignored_event", reason="unknown_shape")

    # --- one step, with lease, retries and failure handling -----------------
    def _run(self, message: dict, context: Any) -> None:
        if message["type"] in study_jobs.JOB_TYPES:     # they never change the lecture's status
            self.study.run(message, context)
            return
        user_id, lecture_id, kind = message["user_id"], message["lecture_id"], message["type"]
        if kind == "embed":     # the AI tutor's search index for an existing lecture; never changes its status
            tutor_index.build_index_safely(self.storage, self.repo, self.bedrock, self.cfg, user_id, lecture_id,
                                           deadline=self._deadline(context))
            return
        stage = f"batch:{message['start']}" if kind == "batch" else kind
        hops = int(message.get("hops") or 1)
        owner = str(getattr(context, "aws_request_id", "") or new_id())
        # The lease ends when this invocation must have ended, so a crashed run never blocks a retry.
        lease_s = self._remaining_ms(context) / 1000.0 + 5.0

        lecture, acquired = self.repo.acquire_lease(user_id, lecture_id, owner, lease_s)
        if lecture is None:
            if kind == "start":  # upload finished after the lecture was deleted: remove the orphan
                self.storage.delete_prefix(keys.lecture_prefix(user_id, lecture_id))
            log_event("lecture_gone", lecture_id=lecture_id, stage=stage)
            return
        if not acquired:
            log_event("lecture_busy", lecture_id=lecture_id, stage=stage)
            return

        try:
            try:
                if kind == "start":
                    next_message = self._start(lecture, hops)
                elif kind == "batch":
                    next_message = self._batch(lecture, message["start"], context)
                else:
                    next_message = self._finalize(lecture, context, hops)
            finally:
                # Release BEFORE sending the next step, or that step would find the lecture busy.
                self.repo.release_lease(user_id, lecture_id, owner)
            if next_message is not None:
                if next_message["type"] in ("batch", "finalize"):
                    next_message["hops"] = hops + 1
                self.invoker.send(next_message)
        except ProcessingError as exc:      # permanent: retrying cannot help
            self._fail(lecture, exc.user_message, exc.reason, stage, hops)
        except Exception as exc:            # maybe temporary: let Lambda retry, but not forever
            attempts = self.repo.bump_attempts(user_id, lecture_id, stage)
            log_event("stage_error", lecture_id=lecture_id, stage=stage, attempts=attempts,
                      error=type(exc).__name__, aws_code=error_code(exc), where=where_it_failed(exc))
            if attempts == 0:
                return                      # the lecture was deleted meanwhile
            if attempts >= self.cfg.max_attempts:
                self._fail(lecture, RETRIES_MESSAGE, "max_attempts", stage, hops)
                return
            raise

    def _fail(self, lecture: dict, message: str, reason: str, stage: str, hops: int = 1) -> None:
        saved = self.repo.update_lecture(
            lecture["user_id"], lecture["lecture_id"],
            {"status": "failed", "error_message": message, "lease": None},
            expected_status=_UNFINISHED,
        )
        if saved is not None:
            self._log_job("lecture_failed", saved, reason=reason, stage=stage)
            self._start_waiting(lecture["user_id"], hops)       # its slot is free again

    # --- the queue: who gets a processing slot (lecture_queue.py) -------------
    def _chain_has_room(self, hops: int) -> bool:
        """Can a whole lecture still run in this chain of invocations?

        Lambda stops a chain of self-invocations after about 16 (recursive loop
        detection), silently. A lecture that was started too late in a chain
        would be cut off half-way and sit in "processing" until it is reported
        as stuck. MAX_CHAIN_HOPS=0 switches the check off (only if recursive
        loop detection is set to "Allow" for this function).
        """
        return self.cfg.max_chain_hops <= 0 or hops + LECTURE_CHAIN_HOPS <= self.cfg.max_chain_hops

    def _send_start(self, lecture: dict, hops: int) -> bool:
        """Send the "start" message of a lecture whose slot this invocation has just taken."""
        try:
            self.invoker.send({"type": "start", "user_id": lecture["user_id"],
                               "lecture_id": lecture["lecture_id"], "hops": hops})
        except Exception as exc:
            # Back in line: the API starts it on the student's next request.
            self.queue.release(lecture)
            log_event("queue_start_not_sent", lecture_id=lecture["lecture_id"], error=type(exc).__name__,
                      aws_code=error_code(exc))
            return False
        log_event("lecture_dequeued", lecture_id=lecture["lecture_id"], hops=hops)
        return True

    def _may_start(self, lecture: dict, mine: Optional[str] = None) -> bool:
        """May this invocation take a slot for `lecture` and send its "start" message?

        Not for a lecture whose own upload event is still on its way (the API
        noticed the file first and put it in line): that event starts it, and a
        second "start" next to it would only begin a second chain of
        invocations for the same lecture. If the event never comes, the API
        starts the lecture after the same few seconds (QUEUE_KICK_GRACE_S).
        """
        if lecture.get("lecture_id") == mine or lecture.get("upload_seen"):
            return True
        return seconds_since(lecture.get("queued_at"), time.time()) >= self.cfg.queue_kick_grace_s

    def _start_waiting(self, user_id: str, hops: int) -> None:
        """A slot became free: give it to the lecture that has waited longest. Never raises."""
        try:
            if not self._chain_has_room(hops):
                log_event("queue_handoff_deferred", hops=hops)
                return
            for claimed in self.queue.claim_waiting(user_id, eligible=self._may_start):
                self._send_start(claimed, hops + 1)
        except Exception as exc:    # the finished lecture must stay finished whatever happens here
            log_event("queue_error", error=type(exc).__name__, aws_code=error_code(exc),
                      where=where_it_failed(exc))

    def _take_slot(self, lecture: dict, hops: int) -> Optional[dict]:
        """The PDF of `lecture` is in S3. Returns the lecture once it has a slot, or None if it must wait.

        Called with the lecture's lease held. Slots go to the oldest upload
        first, so this may start other, older lectures instead of (or as well
        as) this one.
        """
        user_id, lecture_id = lecture["user_id"], lecture["lecture_id"]
        if lecture.get("status") == "awaiting_upload":      # join the line
            self.repo.update_lecture(
                user_id, lecture_id, {"status": WAITING_STATUS, "queued_at": now_iso(), "upload_seen": True},
                expected_status=("awaiting_upload",))
        mine = None
        for claimed in self.queue.claim_waiting(user_id, eligible=lambda other: self._may_start(other, lecture_id)):
            if claimed["lecture_id"] == lecture_id:
                mine = claimed
            else:
                self._send_start(claimed, hops + 1)
        if mine is not None:
            return mine
        current = self.repo.get_lecture(user_id, lecture_id)
        if current is not None and current.get("status") == "processing" and not current.get("slide_count"):
            # Another invocation took the slot for this lecture a moment ago. Its "start"
            # message will find the lecture busy (we hold the lease), so the work is done here.
            return current
        if current is not None and current.get("status") == WAITING_STATUS:
            if not current.get("upload_seen"):
                # The upload event has been handled: from now on the API may start this lecture
                # as soon as a slot is free (it leaves a fresh upload to its own event for a moment).
                self.repo.update_lecture(user_id, lecture_id, {"upload_seen": True},
                                         expected_status=(WAITING_STATUS,))
            log_event("lecture_queued", lecture_id=lecture_id)
        return None

    @staticmethod
    def _log_job(event: str, lecture: dict, **extra: Any) -> None:
        """One metrics line per job for CloudWatch (SPEC section 13). Numbers and ids only."""
        log_event(
            event,
            lecture_id=lecture.get("lecture_id"),
            status=lecture.get("status"),
            processing_mode=lecture.get("processing_mode"),
            slides=lecture.get("slide_count"),
            **{**(lecture.get("metrics") or {}), **extra},
        )

    @staticmethod
    def _remaining_ms(context: Any) -> int:
        try:
            return int(context.get_remaining_time_in_millis())
        except Exception:
            return 300_000

    def _deadline(self, context: Any) -> float:
        """time.monotonic() value after which model retries must stop."""
        return time.monotonic() + max(5.0, self._remaining_ms(context) / 1000.0 - 20.0)

    def _done_slides(self, user_id: str, lecture_id: str) -> Set[int]:
        numbers = set()
        for key in self.storage.list_keys(keys.slides_prefix(user_id, lecture_id)):
            number = keys.slide_number_from_key(key)
            if number is not None:
                numbers.add(number)
        return numbers

    # --- step 1: start -------------------------------------------------------
    def _start(self, lecture: dict, hops: int = 1) -> Optional[dict]:
        user_id, lecture_id = lecture["user_id"], lecture["lecture_id"]
        status = lecture.get("status")
        first_batch = {"type": "batch", "user_id": user_id, "lecture_id": lecture_id, "start": 1}
        if status in ("completed", "failed", "generating_study_guide"):
            return None
        if status == "processing" and lecture.get("slide_count"):
            # A duplicate upload event, or a retry of this step: restart the chain.
            # It is cheap because finished slides are skipped.
            return first_batch
        if status in ("awaiting_upload", WAITING_STATUS):
            lecture = self._take_slot(lecture, hops)
            if lecture is None:
                return None     # no free slot: it waits in line and is started when one frees up

        data = self.storage.get_bytes(keys.pdf_key(user_id, lecture_id))
        if data is None:
            raise ProcessingError(MISSING_PDF_MESSAGE, reason="pdf_missing")
        document = pdf_tools.validate_pdf(data, self.cfg.max_pdf_bytes, self.cfg.max_slides_per_pdf)
        try:
            return self._start_with_document(lecture, document, data, first_batch, hops)
        finally:
            document.close()

    def _start_with_document(self, lecture: dict, document: Any, data: bytes,
                             first_batch: dict, hops: int = 1) -> Optional[dict]:
        user_id, lecture_id = lecture["user_id"], lecture["lecture_id"]
        slide_count = document.page_count
        file_hash = pdf_tools.sha256_hex(data)
        mode = lecture.get("processing_mode") or self.cfg.default_processing_mode
        model_label = self.cfg.model_label(mode)
        started_at = lecture.get("started_at") or now_iso()
        version = self._processing_version()

        source = self._find_duplicate(lecture, file_hash, mode, model_label, slide_count)
        if source is not None and self._copy_results(source, lecture, slide_count):
            completed_at = now_iso()
            source_metrics = source.get("metrics") or {}

            def as_copy(doc: dict) -> None:
                metrics = doc.setdefault("metrics", {})
                for counter in ("text_slides", "multimodal_slides", "skipped_slides", "incremental_slides"):
                    metrics[counter] = int(source_metrics.get(counter) or 0)
                metrics["model_id"] = model_label
                metrics["deduplicated_from"] = source["lecture_id"]
                metrics["processing_ms"] = ms_between(started_at, completed_at)
                if self.study is not None:
                    self.study.on_lecture_completing(doc)

            saved = self.repo.update_lecture(
                user_id, lecture_id,
                {"status": "completed", "slide_count": slide_count, "processed_slides": slide_count,
                 "file_hash": file_hash, "started_at": started_at, "completed_at": completed_at,
                 "error_message": None, "processing_version": version,
                 "guide_generated_at": source.get("guide_generated_at") or completed_at,
                 "guide_model_id": source.get("guide_model_id") or self.cfg.text_model_id},
                expected_status=("awaiting_upload", "queued", "processing"), mutate=as_copy,
            )
            if saved is not None:
                self._log_job("lecture_completed", saved, deduplicated=True)
                self._start_waiting(user_id, hops)      # a copy is done at once: pass the slot on
                if self.study is not None:              # study tools the student asked for while it waited
                    return self.study.after_lecture_copied(saved, self.invoker.send)
            return None

        # One cheap look at the whole deck before any model call. Later batches read the result.
        analysis = self._analyse(user_id, lecture_id, document, slide_count)

        def set_model(doc: dict) -> None:
            doc.setdefault("metrics", {})["model_id"] = model_label

        saved = self.repo.update_lecture(
            user_id, lecture_id,
            {"status": "processing", "slide_count": slide_count, "file_hash": file_hash,
             "started_at": started_at, "error_message": None, "processing_version": version},
            expected_status=("awaiting_upload", "queued", "processing"), mutate=set_model,
        )
        if saved is None:
            if self.repo.get_lecture(user_id, lecture_id) is None:   # deleted meanwhile: leave nothing behind
                self.storage.delete(keys.analysis_key(user_id, lecture_id))
            return None
        kinds = [entry.get("slide_kind") for entry in analysis["slides"]]
        log_event("lecture_started", lecture_id=lecture_id, slides=slide_count, processing_mode=mode,
                  model_id=model_label, pdf_bytes=len(data),
                  **{f"{kind}_kind": kinds.count(kind) for kind in slide_analysis.SLIDE_KINDS})
        return first_batch

    def _processing_version(self) -> str:
        """Part of the deduplication key: results made with other prompts or rules are not reused."""
        if self.cfg.slide_analysis_enabled:
            return prompts.PROCESSING_VERSION
        return f"{prompts.PROCESSING_VERSION}-no-analysis"

    # --- deck pre-analysis ---------------------------------------------------
    def _analyse(self, user_id: str, lecture_id: str, document: Any, slide_count: int) -> dict:
        """Classify every slide and store the result as analysis.json. Never fails the lecture."""
        try:
            analysis = slide_analysis.analyse_deck(document, self.cfg)
        except Exception as exc:    # a heuristic must not cost a lecture: treat every slide as content
            log_event("slide_analysis_failed", lecture_id=lecture_id, error=type(exc).__name__,
                      where=where_it_failed(exc))
            analysis = slide_analysis.default_analysis(slide_count)
        self.storage.put_json(keys.analysis_key(user_id, lecture_id), analysis)
        return analysis

    def _load_analysis(self, user_id: str, lecture_id: str, document: Any, slide_count: int) -> dict:
        """The stored analysis; made now if it is missing (a lecture started by an older version)."""
        found = self.storage.get_json(keys.analysis_key(user_id, lecture_id))
        if found is not None and slide_analysis.is_usable(found[0], slide_count):
            return found[0]
        return self._analyse(user_id, lecture_id, document, slide_count)

    def _find_duplicate(self, lecture: dict, file_hash: str, mode: str, model_label: str,
                        slide_count: int) -> Optional[dict]:
        """An earlier COMPLETED lecture of the same user with the same file and configuration."""
        matches = [
            other for other in self.repo.list_lectures(lecture["user_id"])
            if other.get("lecture_id") != lecture["lecture_id"]
            and other.get("status") == "completed"
            and other.get("file_hash") == file_hash
            and other.get("processing_mode") == mode
            and (other.get("metrics") or {}).get("model_id") == model_label
            and other.get("processing_version") == self._processing_version()
            and other.get("slide_count") == slide_count
        ]
        matches.sort(key=lambda other: other.get("completed_at") or "", reverse=True)
        return matches[0] if matches else None

    def _copy_results(self, source: dict, target: dict, slide_count: int) -> bool:
        """Copy slide explanations and the study guide. False if the source is incomplete."""
        user_id = target["user_id"]
        source_id, target_id = source["lecture_id"], target["lecture_id"]
        numbers = sorted(self._done_slides(user_id, source_id))
        if numbers != list(range(1, slide_count + 1)):
            return False
        if not self.storage.exists(keys.guide_key(user_id, source_id)):
            return False
        for number in numbers:
            self.storage.copy(keys.slide_key(user_id, source_id, number),
                              keys.slide_key(user_id, target_id, number))
        self.storage.copy(keys.guide_key(user_id, source_id), keys.guide_key(user_id, target_id))
        return True

    # --- step 2: one batch of slides ----------------------------------------
    def _batch(self, lecture: dict, start: int, context: Any) -> Optional[dict]:
        user_id, lecture_id = lecture["user_id"], lecture["lecture_id"]
        slide_count = int(lecture.get("slide_count") or 0)
        if lecture.get("status") != "processing" or slide_count < 1:
            return None
        data = self.storage.get_bytes(keys.pdf_key(user_id, lecture_id))
        if data is None:
            raise ProcessingError(MISSING_PDF_MESSAGE, reason="pdf_missing")
        mode = lecture.get("processing_mode") or self.cfg.default_processing_mode
        done = self._done_slides(user_id, lecture_id)
        end = min(slide_count, start + self.cfg.batch_size_for(slide_count) - 1)
        processed_here = 0
        number = start

        document = pdf_tools.open_pdf(data)
        try:
            if document.page_count < slide_count:
                raise ProcessingError(
                    "The uploaded PDF changed while it was being processed. Please upload it again.",
                    reason="pdf_changed",
                )
            analysis = self._load_analysis(user_id, lecture_id, document, slide_count)
            recent: Dict[int, dict] = {}        # slides of this batch, so a build finds its predecessor

            def stored_slide(slide_number: int) -> Optional[dict]:
                if slide_number not in recent:
                    found = self.storage.get_json(keys.slide_key(user_id, lecture_id, slide_number))
                    if found is None:
                        return None
                    recent[slide_number] = found[0]
                return recent[slide_number]

            while number <= end:
                if number in done:
                    number += 1
                    continue
                # Not enough time left for another model call: hand the rest over.
                if processed_here and self._remaining_ms(context) < self.cfg.min_remaining_ms:
                    break
                info = slide_analysis.entry_for(analysis, number)
                build_chain = None
                if info.get("slide_kind") == "incremental":
                    # Slides are explained in order, so the slide this one builds on is already stored.
                    build_chain = generation.load_build_chain(stored_slide, info.get("builds_on"))
                slide, stats = generation.explain_slide(
                    self.bedrock, self.cfg, page=document[number - 1], slide_number=number,
                    total_slides=slide_count, lecture_title=lecture.get("title") or "",
                    processing_mode=mode, user_id=user_id, lecture_id=lecture_id,
                    deadline=self._deadline(context), info=info, build_chain=build_chain,
                )
                self.storage.put_json(keys.slide_key(user_id, lecture_id, number), slide)
                recent[number] = slide
                done.add(number)
                processed_here += 1
                counters = [_METHOD_COUNTERS.get(slide["processing_method"], "text_slides")]
                if slide.get("slide_kind") == "incremental":
                    counters.append("incremental_slides")

                def count(doc: dict, counters: List[str] = counters) -> None:
                    metrics = doc.setdefault("metrics", {})
                    for counter in counters:
                        metrics[counter] = int(metrics.get(counter) or 0) + 1

                saved = self.repo.update_lecture(
                    user_id, lecture_id, {"processed_slides": len(done)}, mutate=count)
                log_event("slide_processed", lecture_id=lecture_id, **stats)
                if saved is None:           # the lecture was deleted while we worked
                    self.storage.delete_prefix(keys.lecture_prefix(user_id, lecture_id))
                    return None
                if saved.get("status") != "processing":
                    return None
                number += 1
        finally:
            document.close()

        while number <= slide_count and number in done:
            number += 1
        log_event("batch_done", lecture_id=lecture_id, start=start, processed=processed_here,
                  done=len(done), slides=slide_count)
        if number <= slide_count:
            return {"type": "batch", "user_id": user_id, "lecture_id": lecture_id, "start": number}
        return {"type": "finalize", "user_id": user_id, "lecture_id": lecture_id}

    # --- step 3: study guide -------------------------------------------------
    def _finalize(self, lecture: dict, context: Any, hops: int = 1) -> Optional[dict]:
        user_id, lecture_id = lecture["user_id"], lecture["lecture_id"]
        slide_count = int(lecture.get("slide_count") or 0)
        if lecture.get("status") not in ("processing", "generating_study_guide") or slide_count < 1:
            return None
        done = self._done_slides(user_id, lecture_id)
        missing = [n for n in range(1, slide_count + 1) if n not in done]
        if missing:  # never complete a lecture with holes: go back and fill them
            log_event("finalize_found_missing_slides", lecture_id=lecture_id, missing=len(missing))
            return {"type": "batch", "user_id": user_id, "lecture_id": lecture_id, "start": missing[0]}

        if lecture.get("status") == "processing":
            moved = self.repo.update_lecture(
                user_id, lecture_id,
                {"status": "generating_study_guide", "processed_slides": slide_count},
                expected_status=("processing",),
            )
            if moved is None:   # deleted or marked failed a moment ago: do not pay for a guide
                return None
        slides: List[Dict[str, Any]] = self.storage.get_json_many(
            keys.slide_key(user_id, lecture_id, n) for n in range(1, slide_count + 1))
        if any(not isinstance(slide, dict) for slide in slides):
            raise TransientError("a slide explanation could not be read")

        guide_key = keys.guide_key(user_id, lecture_id)
        generated_at = lecture.get("guide_generated_at")
        guide_model = lecture.get("guide_model_id")
        if not self.storage.exists(guide_key):
            markdown, stats = generation.write_study_guide(
                self.bedrock, self.cfg, lecture_title=lecture.get("title") or "", slides=slides,
                user_id=user_id, lecture_id=lecture_id, deadline=self._deadline(context),
            )
            self.storage.put_text(guide_key, markdown)
            generated_at, guide_model = now_iso(), self.cfg.text_model_id
            log_event("study_guide_written", lecture_id=lecture_id, chars=len(markdown), **stats)

        multimodal = sum(1 for slide in slides if slide.get("processing_method") == "multimodal")
        skipped = sum(1 for slide in slides if slide.get("processing_method") == "skipped")
        incremental = sum(1 for slide in slides if slide.get("slide_kind") == "incremental")
        completed_at = now_iso()

        def finish(doc: dict) -> None:
            metrics = doc.setdefault("metrics", {})
            metrics["multimodal_slides"] = multimodal
            metrics["skipped_slides"] = skipped
            metrics["text_slides"] = slide_count - multimodal - skipped
            metrics["incremental_slides"] = incremental
            metrics["processing_ms"] = ms_between(doc.get("started_at"), completed_at)
            if self.study is not None:
                self.study.on_lecture_completing(doc)

        saved = self.repo.update_lecture(
            user_id, lecture_id,
            {"status": "completed", "completed_at": completed_at, "processed_slides": slide_count,
             "error_message": None, "guide_generated_at": generated_at or completed_at,
             "guide_model_id": guide_model or self.cfg.text_model_id},
            expected_status=("processing", "generating_study_guide"), mutate=finish,
        )
        if saved is not None:
            self._log_job("lecture_completed", saved, deduplicated=False)
            # Its slot is free: the next waiting lecture starts while the extras below are made.
            self._start_waiting(user_id, hops)
            if self.study is not None:      # quizzes the student asked for while the lecture was processed
                self.study.start_waiting_quizzes(saved, self.invoker.send)
            # The AI tutor's search index. Best effort: the lecture is completed and stays completed.
            tutor_index.build_index_safely(self.storage, self.repo, self.bedrock, self.cfg, user_id, lecture_id,
                                           slides=slides, deadline=self._deadline(context))
            if self.study is not None:      # flashcards: a failure here never fails the lecture
                return self.study.after_lecture_completed(saved, context)
        return None


# --- Lambda wiring -----------------------------------------------------------

_processor: Optional[Processor] = None


def build_processor(cfg: Optional[Config] = None) -> Processor:
    cfg = cfg or Config.from_env()
    storage = S3Storage(cfg.data_bucket, cfg.region)
    repo = S3Repo(storage)
    processor = Processor(cfg, storage, repo, BedrockClient(cfg, repo),
                          LambdaInvoker(cfg.process_function_name, cfg.region))
    study_jobs.StudyJobs.attach(processor)
    return processor


def handler(event: Any, context: Any) -> dict:
    global _processor
    if _processor is None:
        _processor = build_processor()
    return _processor.handle(event, context)
