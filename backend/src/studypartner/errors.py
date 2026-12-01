"""Exception types shared across the backend."""
from __future__ import annotations

from typing import Optional


# --- API errors: turned into {"error": {"code", "message"}} responses ---------

class ApiError(Exception):
    status = 500
    code = "internal_error"

    def __init__(self, message: str, code: Optional[str] = None):
        super().__init__(message)
        self.message = message
        if code:
            self.code = code


class BadRequest(ApiError):
    status = 400
    code = "validation_error"


class Unauthorized(ApiError):
    status = 401
    code = "unauthorized"


class NotFound(ApiError):
    status = 404
    code = "not_found"


class MethodNotAllowed(ApiError):
    status = 405
    code = "method_not_allowed"


class TooLarge(ApiError):
    status = 413
    code = "file_too_large"


class LimitReached(ApiError):
    status = 429
    code = "limit_reached"


# --- Processing errors ------------------------------------------------------

class ProcessingError(Exception):
    """A permanent problem: retrying will not help.

    `user_message` is safe to show to the student (no document text, no internals).
    The lecture is marked `failed` and the queue message is acknowledged.
    """

    reason = "processing_error"

    def __init__(self, user_message: str, reason: Optional[str] = None):
        super().__init__(user_message)
        self.user_message = user_message
        if reason:
            self.reason = reason


class PdfError(ProcessingError):
    reason = "invalid_pdf"


class BudgetExceeded(ProcessingError):
    reason = "budget_exceeded"


class TransientError(Exception):
    """A temporary problem (throttling, 5xx, timeout). SQS should retry the message."""


class InvalidModelOutput(Exception):
    """The model's reply could not be parsed or validated. Never contains the reply itself."""
