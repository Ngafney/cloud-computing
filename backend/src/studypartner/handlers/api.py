"""API Lambda (behind a Lambda Function URL). Implements docs/API.md.

One function handles every route. The Function URL is public, so this code
checks the `Authorization: Bearer <token>` header itself on every route except
`POST /auth/login`. Data is stored per user (`users/{user_id}/...`), so a user
can only ever reach their own courses and lectures; anything else is a 404.
"""
from __future__ import annotations

import base64
import csv
import io
import json
import re
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from .. import storage as keys
from ..auth import AuthService
from ..config import PROCESSING_MODES, Config
from ..errors import (ApiError, BadRequest, LimitReached, MethodNotAllowed, NotFound, TooLarge,
                      TransientError)
from ..repo import S3Repo, empty_metrics
from ..storage import S3Storage
from ..tutor.usage import TUTOR_METRIC_COLUMNS, TutorUsage
from ..study.routes import STUDY_ROUTES, StudyRoutes
from ..util import error_code, is_valid_id, log_event, new_id, now_iso, where_it_failed
from ..validation import with_slide_defaults

ACTIVE_STATUSES = ("queued", "processing", "generating_study_guide")
STALE_MESSAGE = (
    "Processing stopped unexpectedly and did not finish. Please delete this lecture and upload it again."
)
METRIC_COLUMNS = [
    "lecture_id", "title", "status", "processing_mode", "slide_count",
    "text_slides", "multimodal_slides", "input_tokens", "output_tokens", "model_invocations",
    "inference_ms", "retries", "estimated_cost_usd", "processing_ms", "model_id", "deduplicated_from",
    "skipped_slides", "incremental_slides",
]
_ID = r"([A-Za-z0-9-]{1,64})"
_MAX_BODY_BYTES = 64 * 1024

# (method, path pattern, handler method name, needs sign-in)
_ROUTES: List[Tuple[str, "re.Pattern[str]", str, bool]] = [
    ("POST", re.compile(r"^/auth/login$"), "login", False),
    ("GET", re.compile(r"^/auth/me$"), "me", True),
    ("GET", re.compile(r"^/courses$"), "list_courses", True),
    ("POST", re.compile(r"^/courses$"), "create_course", True),
    ("PATCH", re.compile(rf"^/courses/{_ID}$"), "update_course", True),
    ("DELETE", re.compile(rf"^/courses/{_ID}$"), "delete_course", True),
    ("GET", re.compile(rf"^/courses/{_ID}/lectures$"), "list_course_lectures", True),
    ("POST", re.compile(r"^/lectures/upload$"), "create_upload", True),
    ("GET", re.compile(rf"^/lectures/{_ID}$"), "get_lecture", True),
    ("DELETE", re.compile(rf"^/lectures/{_ID}$"), "delete_lecture", True),
    ("GET", re.compile(rf"^/lectures/{_ID}/status$"), "get_status", True),
    ("GET", re.compile(rf"^/lectures/{_ID}/pdf$"), "get_pdf_url", True),
    ("GET", re.compile(rf"^/lectures/{_ID}/slides$"), "list_slides", True),
    ("GET", re.compile(rf"^/lectures/{_ID}/slides/(\d{{1,4}})$"), "get_slide", True),
    ("GET", re.compile(rf"^/lectures/{_ID}/study-guide$"), "get_study_guide", True),
    ("POST", re.compile(r"^/chat$"), "chat", True),
    ("GET", re.compile(r"^/metrics$"), "get_metrics", True),
    ("GET", re.compile(r"^/metrics\.csv$"), "get_metrics_csv", True),
]
_ROUTES.extend(STUDY_ROUTES)        # flashcards and practice quizzes (study/routes.py)


# --- response helpers ----------------------------------------------------------

def _json(status: int, body: Any) -> dict:
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json", "cache-control": "no-store"},
        "body": json.dumps(body, ensure_ascii=False),
    }


def _no_content() -> dict:
    return {"statusCode": 204, "headers": {"cache-control": "no-store"}, "body": ""}


def _error(status: int, code: str, message: str) -> dict:
    return _json(status, {"error": {"code": code, "message": message}})


# --- views: stored documents -> the shapes in docs/API.md -------------------------

def metrics_view(metrics: Optional[dict]) -> dict:
    metrics = metrics or {}
    processing_ms = metrics.get("processing_ms")
    return {
        "text_slides": int(metrics.get("text_slides") or 0),
        "multimodal_slides": int(metrics.get("multimodal_slides") or 0),
        "input_tokens": int(metrics.get("input_tokens") or 0),
        "output_tokens": int(metrics.get("output_tokens") or 0),
        "model_invocations": int(metrics.get("model_invocations") or 0),
        "inference_ms": int(metrics.get("inference_ms") or 0),
        "retries": int(metrics.get("retries") or 0),
        "estimated_cost_usd": round(float(metrics.get("estimated_cost_usd") or 0.0), 6),
        "processing_ms": int(processing_ms) if processing_ms is not None else None,
        "model_id": str(metrics.get("model_id") or ""),
        "deduplicated_from": metrics.get("deduplicated_from"),
        "skipped_slides": int(metrics.get("skipped_slides") or 0),
        "incremental_slides": int(metrics.get("incremental_slides") or 0),
    }


def lecture_view(lecture: dict) -> dict:
    return {
        "lecture_id": lecture["lecture_id"],
        "course_id": lecture["course_id"],
        "title": lecture.get("title") or "",
        "original_filename": lecture.get("original_filename") or "",
        "status": lecture.get("status"),
        "processing_mode": lecture.get("processing_mode"),
        "slide_count": lecture.get("slide_count"),
        "processed_slides": int(lecture.get("processed_slides") or 0),
        "error_message": lecture.get("error_message"),
        "created_at": lecture.get("created_at"),
        "updated_at": lecture.get("updated_at"),
        "completed_at": lecture.get("completed_at"),
        "metrics": metrics_view(lecture.get("metrics")),
    }


def course_view(course: dict, lecture_count: int) -> dict:
    return {
        "course_id": course["course_id"],
        "name": course.get("name") or "",
        "description": course.get("description") or "",
        "lecture_count": lecture_count,
        "created_at": course.get("created_at"),
        "updated_at": course.get("updated_at"),
    }


def metrics_row(lecture: dict) -> dict:
    row = {
        "lecture_id": lecture["lecture_id"],
        "title": lecture.get("title") or "",
        "status": lecture.get("status"),
        "slide_count": lecture.get("slide_count"),
        "processing_mode": lecture.get("processing_mode"),
    }
    row.update(metrics_view(lecture.get("metrics")))
    return row


def _csv_cell(value: Any) -> Any:
    """Stop spreadsheet programs from running a title as a formula."""
    if value is None:
        return ""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


# --- input helpers -------------------------------------------------------------

def _clean_text(value: Any, field: str, max_length: int, required: bool) -> str:
    if value is None and not required:
        return ""
    if not isinstance(value, str):
        raise BadRequest(f"'{field}' must be text.")
    text = " ".join(value.split())
    if required and not text:
        raise BadRequest(f"'{field}' is required.")
    if len(text) > max_length:
        raise BadRequest(f"'{field}' must be at most {max_length} characters.")
    return text


def _seconds_since(iso_time: Optional[str], now: float) -> float:
    try:
        moment = datetime.fromisoformat(str(iso_time).replace("Z", "+00:00"))
    except ValueError:
        return float("inf")
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return now - moment.timestamp()


class Api(StudyRoutes):
    def __init__(self, cfg: Config, storage: S3Storage, repo: S3Repo, auth: AuthService,
                 clock: Callable[[], float] = time.time, tutor: Any = None):
        self.cfg = cfg
        self.storage = storage
        self.repo = repo
        self.auth = auth
        self._clock = clock
        self.tutor = tutor      # the AI tutor (tutor/service.py); built on first use when not given

    # --- entry point ---------------------------------------------------------
    def handle(self, event: dict) -> dict:
        method, path = "?", "?"
        try:
            http = (event.get("requestContext") or {}).get("http") or {}
            method = str(http.get("method") or event.get("httpMethod") or "").upper()
            path = re.sub(r"/{2,}", "/", str(event.get("rawPath") or http.get("path") or "/"))
            if len(path) > 1:
                path = path.rstrip("/")
            if method == "OPTIONS":         # CORS preflight is normally answered by Lambda itself
                return _no_content()

            handler_name, args, needs_sign_in = self._match(method, path)
            identity: Dict[str, str] = {}
            if needs_sign_in:
                identity = self.auth.authenticate(event.get("headers"))
            return getattr(self, handler_name)(identity, event, *args)
        except ApiError as exc:
            return _error(exc.status, exc.code, exc.message)
        except TransientError:
            return _error(503, "try_again", "The service is busy. Please try again in a moment.")
        except Exception as exc:  # never leak internals to the client
            log_event("api_error", method=method, route=re.sub(r"[0-9a-f-]{36}", "{id}", path),
                      error=type(exc).__name__, aws_code=error_code(exc), where=where_it_failed(exc))
            return _error(500, "internal_error", "Something went wrong on our side. Please try again.")

    def _match(self, method: str, path: str) -> Tuple[str, tuple, bool]:
        path_exists = False
        for route_method, pattern, handler_name, needs_sign_in in _ROUTES:
            match = pattern.match(path)
            if not match:
                continue
            path_exists = True
            if route_method == method:
                return handler_name, match.groups(), needs_sign_in
        if path_exists:
            raise MethodNotAllowed(f"{method} is not supported on this path.")
        raise NotFound("This endpoint does not exist.")

    @staticmethod
    def _body(event: dict) -> dict:
        raw = event.get("body")
        if raw is None or raw == "":
            raise BadRequest("A JSON body is required.", code="invalid_json")
        if event.get("isBase64Encoded"):
            try:
                raw = base64.b64decode(raw)
            except ValueError:
                raise BadRequest("The request body is not valid.", code="invalid_json")
        if len(raw) > _MAX_BODY_BYTES:
            raise TooLarge("The request body is too large.", code="body_too_large")
        try:
            data = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            raise BadRequest("The request body is not valid JSON.", code="invalid_json")
        if not isinstance(data, dict):
            raise BadRequest("The request body must be a JSON object.", code="invalid_json")
        return data

    # --- lecture loading: ownership, upload detection, stuck detection ------
    def _is_stale(self, lecture: dict) -> bool:
        return (lecture.get("status") in ACTIVE_STATUSES
                and _seconds_since(lecture.get("updated_at"), self._clock()) > self.cfg.stale_processing_s)

    def _refresh(self, lecture: dict, check_upload: bool = False) -> dict:
        """Bring a lecture's status up to date before showing it."""
        user_id, lecture_id, status = lecture["user_id"], lecture["lecture_id"], lecture.get("status")
        saved = None
        if check_upload and status == "awaiting_upload":
            if not self.storage.exists(keys.pdf_key(user_id, lecture_id)):
                return lecture
            # The file has arrived; the processor will pick it up from here.
            saved = self.repo.update_lecture(user_id, lecture_id, {"status": "queued"},
                                             expected_status=("awaiting_upload",))
        elif self._is_stale(lecture):
            # There is no dead-letter queue, so a lecture whose processing died
            # silently is reported as failed instead of "processing" forever.
            seen = lecture.get("updated_at")
            saved = self.repo.update_lecture(
                user_id, lecture_id,
                {"status": "failed", "error_message": STALE_MESSAGE, "lease": None},
                expected_status=(status,), mutate=lambda doc: doc.get("updated_at") == seen,
            )
            if saved is not None:
                log_event("lecture_failed", lecture_id=lecture_id, reason="stale", stage="api")
        else:
            return lecture
        return saved or self.repo.get_lecture(user_id, lecture_id) or lecture

    def _owned_lecture(self, identity: dict, lecture_id: str, check_upload: bool = False) -> dict:
        lecture = self.repo.get_lecture(identity["user_id"], lecture_id) if is_valid_id(lecture_id) else None
        if lecture is None:
            raise NotFound("Lecture not found.")
        return self._refresh(lecture, check_upload=check_upload)

    def _owned_course(self, identity: dict, course_id: Any) -> dict:
        course = self.repo.get_course(identity["user_id"], course_id) if is_valid_id(course_id) else None
        if course is None:
            raise NotFound("Course not found.")
        return course

    # --- auth ----------------------------------------------------------------
    def login(self, identity: dict, event: dict) -> dict:
        body = self._body(event)
        return _json(200, self.auth.login(body.get("email"), body.get("password")))

    def me(self, identity: dict, event: dict) -> dict:
        return _json(200, self.auth.current_user(identity))

    # --- courses -------------------------------------------------------------
    def list_courses(self, identity: dict, event: dict) -> dict:
        user_id = identity["user_id"]
        counts: Dict[str, int] = {}
        for lecture in self.repo.list_lectures(user_id):
            counts[lecture.get("course_id")] = counts.get(lecture.get("course_id"), 0) + 1
        courses = sorted(self.repo.list_courses(user_id), key=lambda c: c.get("created_at") or "", reverse=True)
        return _json(200, {"courses": [course_view(c, counts.get(c["course_id"], 0)) for c in courses]})

    def create_course(self, identity: dict, event: dict) -> dict:
        body = self._body(event)
        name = _clean_text(body.get("name"), "name", 100, required=True)
        description = _clean_text(body.get("description"), "description", 500, required=False)
        user_id = identity["user_id"]
        if len(self.repo.list_courses(user_id)) >= self.cfg.max_courses_per_user:
            raise LimitReached(
                f"You can have at most {self.cfg.max_courses_per_user} courses. Delete one to add another.",
                code="course_limit_reached")
        now = now_iso()
        course = {"user_id": user_id, "course_id": new_id(), "name": name, "description": description,
                  "created_at": now, "updated_at": now}
        self.repo.put_course(course)
        return _json(201, course_view(course, 0))

    def update_course(self, identity: dict, event: dict, course_id: str) -> dict:
        body = self._body(event)
        fields = {}
        if "name" in body:
            fields["name"] = _clean_text(body.get("name"), "name", 100, required=True)
        if "description" in body:
            fields["description"] = _clean_text(body.get("description"), "description", 500, required=False)
        if not fields:
            raise BadRequest("Send 'name' and/or 'description' to change.")
        self._owned_course(identity, course_id)
        course = self.repo.update_course(identity["user_id"], course_id, fields)
        if course is None:
            raise NotFound("Course not found.")
        count = sum(1 for l in self.repo.list_lectures(identity["user_id"]) if l.get("course_id") == course_id)
        return _json(200, course_view(course, count))

    def delete_course(self, identity: dict, event: dict, course_id: str) -> dict:
        user_id = identity["user_id"]
        self._owned_course(identity, course_id)
        for lecture in self.repo.list_lectures(user_id):
            if lecture.get("course_id") == course_id:
                self.storage.delete_prefix(keys.lecture_prefix(user_id, lecture["lecture_id"]))
        self.repo.delete_course(user_id, course_id)
        return _no_content()

    def list_course_lectures(self, identity: dict, event: dict, course_id: str) -> dict:
        self._owned_course(identity, course_id)
        lectures = [self._refresh(l) for l in self.repo.list_lectures(identity["user_id"])
                    if l.get("course_id") == course_id]
        lectures.sort(key=lambda l: l.get("created_at") or "", reverse=True)
        return _json(200, {"lectures": [lecture_view(l) for l in lectures]})

    # --- lectures ------------------------------------------------------------
    def create_upload(self, identity: dict, event: dict) -> dict:
        body = self._body(event)
        user_id = identity["user_id"]
        if not isinstance(body.get("course_id"), str) or not body["course_id"]:
            raise BadRequest("'course_id' is required.")
        course = self._owned_course(identity, body["course_id"])

        filename = body.get("filename")
        if not isinstance(filename, str) or not filename.strip():
            raise BadRequest("'filename' is required.")
        filename = re.sub(r"[\x00-\x1f\x7f]", "", filename).replace("\\", "/").rsplit("/", 1)[-1].strip()[:200]
        if not filename.lower().endswith(".pdf") or len(filename) <= 4:
            raise BadRequest("Only PDF files can be uploaded. Export your slides as a PDF first.",
                             code="invalid_file_type")

        file_size = body.get("file_size")
        if isinstance(file_size, bool) or not isinstance(file_size, int) or file_size < 1:
            raise BadRequest("'file_size' must be the file size in bytes.")
        if file_size > self.cfg.max_pdf_bytes:
            raise TooLarge(f"This file is larger than the {self.cfg.max_pdf_mb} MB limit.")

        mode = body.get("processing_mode") or self.cfg.default_processing_mode
        if mode not in PROCESSING_MODES:
            raise BadRequest("'processing_mode' must be one of: " + ", ".join(PROCESSING_MODES) + ".")
        title = _clean_text(body.get("title"), "title", 200, required=False) or filename[:-4]

        lectures = self.repo.list_lectures(user_id)
        if len(lectures) >= self.cfg.max_lectures_per_user:
            raise LimitReached(
                f"You have reached the limit of {self.cfg.max_lectures_per_user} lectures. "
                "Delete a lecture to upload a new one.", code="lecture_limit_reached")
        if sum(1 for l in lectures if self._counts_as_active(l)) >= self.cfg.max_active_lectures_per_user:
            raise LimitReached(
                f"You already have {self.cfg.max_active_lectures_per_user} lectures uploading or being "
                "processed. Wait for one to finish (or delete it), then try again.",
                code="processing_limit_reached")

        now = now_iso()
        lecture = {
            "user_id": user_id, "lecture_id": new_id(), "course_id": course["course_id"],
            "title": title, "original_filename": filename, "file_size": file_size,
            "status": "awaiting_upload", "processing_mode": mode,
            "slide_count": None, "processed_slides": 0, "error_message": None,
            "created_at": now, "updated_at": now, "started_at": None, "completed_at": None,
            "file_hash": None, "metrics": empty_metrics(self.cfg.model_label(mode)),
            "attempts": {}, "lease": None, "guide_generated_at": None, "guide_model_id": None,
        }
        self.repo.put_lecture(lecture)
        upload = self.storage.presign_upload(
            keys.pdf_key(user_id, lecture["lecture_id"]), self.cfg.max_pdf_bytes, self.cfg.upload_url_expires_s)
        return _json(201, {"lecture": lecture_view(lecture), "upload": upload})

    def _counts_as_active(self, lecture: dict) -> bool:
        """Is this lecture using (or about to use) a processing slot?"""
        status = lecture.get("status")
        if status in ACTIVE_STATUSES:
            return not self._is_stale(lecture)
        if status == "awaiting_upload":  # only while its upload link can still be used
            age = _seconds_since(lecture.get("created_at"), self._clock())
            return age < self.cfg.upload_url_expires_s + 60
        return False

    def get_lecture(self, identity: dict, event: dict, lecture_id: str) -> dict:
        return _json(200, lecture_view(self._owned_lecture(identity, lecture_id, check_upload=True)))

    def get_status(self, identity: dict, event: dict, lecture_id: str) -> dict:
        view = lecture_view(self._owned_lecture(identity, lecture_id, check_upload=True))
        return _json(200, {key: view[key] for key in ("status", "slide_count", "processed_slides", "error_message")})

    def get_pdf_url(self, identity: dict, event: dict, lecture_id: str) -> dict:
        lecture = self._owned_lecture(identity, lecture_id, check_upload=True)
        if lecture.get("status") == "awaiting_upload":
            raise NotFound("The PDF has not been uploaded yet.", code="pdf_not_uploaded")
        url = self.storage.presign_download(
            keys.pdf_key(identity["user_id"], lecture_id), self.cfg.download_url_expires_s)
        return _json(200, {"url": url})

    def list_slides(self, identity: dict, event: dict, lecture_id: str) -> dict:
        self._owned_lecture(identity, lecture_id)
        slide_keys = sorted(
            key for key in self.storage.list_keys(keys.slides_prefix(identity["user_id"], lecture_id))
            if keys.slide_number_from_key(key) is not None
        )
        # with_slide_defaults: slides stored before `slide_kind` / `builds_on` existed still load.
        slides = [with_slide_defaults(s) for s in self.storage.get_json_many(slide_keys) if isinstance(s, dict)]
        slides.sort(key=lambda s: s.get("slide_number") or 0)
        return _json(200, {"slides": slides})

    def get_slide(self, identity: dict, event: dict, lecture_id: str, number: str) -> dict:
        self._owned_lecture(identity, lecture_id)
        found = None
        if int(number) >= 1:
            found = self.storage.get_json(keys.slide_key(identity["user_id"], lecture_id, int(number)))
        if found is None:
            raise NotFound("This slide has not been processed yet.", code="slide_not_ready")
        return _json(200, with_slide_defaults(found[0]))

    def get_study_guide(self, identity: dict, event: dict, lecture_id: str) -> dict:
        lecture = self._owned_lecture(identity, lecture_id)
        markdown = None
        if lecture.get("status") == "completed":
            markdown = self.storage.get_text(keys.guide_key(identity["user_id"], lecture_id))
        if markdown is None:
            raise NotFound("The study guide is not ready yet.", code="study_guide_not_ready")
        return _json(200, {
            "markdown": markdown,
            "generated_at": lecture.get("guide_generated_at") or lecture.get("completed_at"),
            "model_id": lecture.get("guide_model_id") or (lecture.get("metrics") or {}).get("model_id") or "",
        })

    def delete_lecture(self, identity: dict, event: dict, lecture_id: str) -> dict:
        self._owned_lecture(identity, lecture_id)
        # lecture.json lives under the same prefix, so this removes the record and every file.
        self.storage.delete_prefix(keys.lecture_prefix(identity["user_id"], lecture_id))
        return _no_content()

    # --- AI tutor ------------------------------------------------------------
    def chat(self, identity: dict, event: dict) -> dict:
        body = self._body(event)
        if self.tutor is None:      # most requests never need Bedrock: create its clients only now
            from ..tutor.service import build_tutor

            self.tutor = build_tutor(self.cfg, self.storage, self.repo)
        return _json(200, self.tutor.chat(identity["user_id"], body))

    # --- metrics -------------------------------------------------------------
    def _tutor_rows(self, identity: dict) -> List[dict]:
        return TutorUsage(self.repo).daily_rows(identity["user_id"])

    def _metric_rows(self, identity: dict) -> List[dict]:
        lectures = sorted(self.repo.list_lectures(identity["user_id"]),
                          key=lambda l: l.get("created_at") or "", reverse=True)
        return [metrics_row(l) for l in lectures]

    def get_metrics(self, identity: dict, event: dict) -> dict:
        return _json(200, {"lectures": self._metric_rows(identity), "tutor": self._tutor_rows(identity)})

    def get_metrics_csv(self, identity: dict, event: dict) -> dict:
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(METRIC_COLUMNS)
        for row in self._metric_rows(identity):
            writer.writerow([_csv_cell(row.get(column)) for column in METRIC_COLUMNS])
        tutor_rows = self._tutor_rows(identity)
        if tutor_rows:      # a second table after a blank line: the AI tutor's daily totals
            writer.writerow([])
            writer.writerow(["tutor_" + column if column == "day" else column for column in TUTOR_METRIC_COLUMNS])
            for row in tutor_rows:
                writer.writerow([_csv_cell(row.get(column)) for column in TUTOR_METRIC_COLUMNS])
        return {
            "statusCode": 200,
            "headers": {
                "content-type": "text/csv; charset=utf-8",
                "content-disposition": 'attachment; filename="studypartner-metrics.csv"',
                "cache-control": "no-store",
            },
            "body": buffer.getvalue(),
        }


# --- Lambda wiring -----------------------------------------------------------

_api: Optional[Api] = None


def build_api(cfg: Optional[Config] = None) -> Api:
    cfg = cfg or Config.from_env()
    storage = S3Storage(cfg.data_bucket, cfg.region)
    repo = S3Repo(storage)
    return Api(cfg, storage, repo, AuthService(repo, cfg))


def handler(event: dict, context: Any) -> dict:
    global _api
    if _api is None:
        _api = build_api()
    return _api.handle(event)
