"""Amazon Bedrock (Converse API) wrapper.

Every model call in the app goes through `BedrockClient.converse`, which:
  1. checks the daily spend guard BEFORE calling (raises BudgetExceeded),
  2. retries throttling / 5xx / timeouts with exponential backoff,
  3. returns the text plus token usage and latency,
  4. adds tokens, latency, retries and estimated cost to the lecture's metrics
     and to the daily spend counter.

Embeddings for the AI tutor go through `BedrockClient.embed_texts` (InvokeModel),
with the same spend guard, retries and cost accounting.
"""
from __future__ import annotations

import json
import random
import time
from dataclasses import dataclass
from typing import Any, Callable, List, Optional

from .config import Config
from .errors import BudgetExceeded, ProcessingError, TransientError
from .util import error_code, http_status, log_event, today_utc

RETRYABLE_CODES = frozenset({
    "ThrottlingException", "TooManyRequestsException", "ServiceUnavailableException",
    "InternalServerException", "InternalFailure", "ModelTimeoutException",
    "ModelNotReadyException", "ModelErrorException", "RequestTimeout", "RequestTimeoutException",
})
PERMANENT_CODES = frozenset({
    "AccessDeniedException", "ValidationException", "ResourceNotFoundException",
    "UnrecognizedClientException", "ModelStreamErrorException",
})
_NETWORK_ERROR_HINTS = ("Timeout", "ConnectionError", "ConnectionClosed", "EndpointConnection")

BUDGET_MESSAGE = (
    "Today's AI budget for StudyPartner has been used up, so processing was stopped "
    "to protect the project's budget. Please try again tomorrow."
)
MODEL_ACCESS_MESSAGE = (
    "The AI model could not be used (it is not enabled or not allowed for this AWS account). "
    "Please tell the project owner."
)
MODEL_REQUEST_MESSAGE = (
    "The AI model rejected the request for this lecture. Please tell the project owner."
)


@dataclass(frozen=True)
class ModelResult:
    text: str
    input_tokens: int
    output_tokens: int
    latency_ms: int
    retries: int
    cost_usd: float
    stop_reason: str
    model_id: str


def estimate_cost(input_tokens: int, output_tokens: int, cfg: Config) -> float:
    """Estimated USD cost of one call. Image input is already included in input tokens."""
    cost = (input_tokens / 1000.0) * cfg.price_input_per_1k_usd \
        + (output_tokens / 1000.0) * cfg.price_output_per_1k_usd
    return round(cost, 8)


def is_retryable(exc: BaseException) -> bool:
    code = error_code(exc)
    if code in RETRYABLE_CODES:
        return True
    status = http_status(exc)
    if status == 429 or status >= 500:
        return True
    if not code:  # botocore network errors carry no AWS error code
        name = type(exc).__name__
        return any(hint in name for hint in _NETWORK_ERROR_HINTS)
    return False


class SpendGuard:
    """Application-level daily spending limit (one small counter document per UTC day)."""

    def __init__(self, repo: Any, daily_budget_usd: float):
        self._repo = repo
        self._budget = daily_budget_usd

    def check(self) -> None:
        spent = self._repo.get_daily_spend(today_utc())
        if spent >= self._budget:
            log_event("budget_exceeded", spent_usd=round(spent, 6), budget_usd=self._budget)
            raise BudgetExceeded(BUDGET_MESSAGE)

    def record(self, cost_usd: float) -> None:
        self._repo.add_daily_spend(today_utc(), cost_usd)


class BedrockClient:
    def __init__(self, cfg: Config, repo: Any = None, client: Any = None,
                 sleep: Optional[Callable[[float], None]] = None,
                 jitter: Optional[Callable[[], float]] = None):
        """`repo` enables the spend guard and metrics; pass None for a bare call (smoke test)."""
        self._cfg = cfg
        self._repo = repo
        self._guard = SpendGuard(repo, cfg.daily_budget_usd) if repo is not None else None
        self._client = client
        self._sleep = sleep if sleep is not None else time.sleep
        self._jitter = jitter if jitter is not None else random.random

    def _runtime(self) -> Any:
        if self._client is None:
            import boto3
            from botocore.config import Config as BotoConfig

            self._client = boto3.client(
                "bedrock-runtime",
                region_name=self._cfg.region,
                # Retries are handled below so they can be counted and bounded.
                config=BotoConfig(
                    retries={"max_attempts": 1, "mode": "standard"},
                    read_timeout=self._cfg.bedrock_read_timeout_s,
                    connect_timeout=10,
                ),
            )
        return self._client

    def _backoff_seconds(self, attempt: int) -> float:
        return min(30.0, 2.0 * (2 ** attempt)) * (0.5 + self._jitter() / 2)

    def _has_time_for_an_attempt(self, deadline: Optional[float], wait: float = 0.0) -> bool:
        if deadline is None:
            return True
        return time.monotonic() + wait + self._cfg.bedrock_read_timeout_s <= deadline

    def converse(self, *, model_id: str, system: str, messages: List[dict], max_tokens: int,
                 user_id: Optional[str] = None, lecture_id: Optional[str] = None,
                 deadline: Optional[float] = None) -> ModelResult:
        """One model call.

        `deadline` is a time.monotonic() value by which the call must be over
        (the Lambda timeout minus a margin). An attempt is only started if even
        a worst-case, timed-out request would still end before it; otherwise
        TransientError is raised so the work is retried in a fresh invocation.
        """
        if self._guard is not None:
            self._guard.check()
        if not self._has_time_for_an_attempt(deadline):
            raise TransientError("not enough time left in this invocation for a model call")

        request = {
            "modelId": model_id,
            "system": [{"text": system}],
            "messages": messages,
            "inferenceConfig": {"maxTokens": int(max_tokens), "temperature": self._cfg.temperature},
        }
        retries = 0
        while True:
            started = time.perf_counter()
            try:
                response = self._runtime().converse(**request)
                latency_ms = int((time.perf_counter() - started) * 1000)
                break
            except Exception as exc:
                code = error_code(exc)
                if code in PERMANENT_CODES:
                    self._record(user_id, lecture_id, retries=retries)
                    log_event("bedrock_error", code=code, model_id=model_id, retryable=False)
                    message = MODEL_REQUEST_MESSAGE if code == "ValidationException" else MODEL_ACCESS_MESSAGE
                    raise ProcessingError(message, reason=f"bedrock_{code}") from exc
                if not is_retryable(exc):
                    self._record(user_id, lecture_id, retries=retries)
                    raise
                wait = self._backoff_seconds(retries)
                out_of_time = not self._has_time_for_an_attempt(deadline, wait)
                if retries >= self._cfg.bedrock_max_retries or out_of_time:
                    self._record(user_id, lecture_id, retries=retries)
                    log_event("bedrock_error", code=code or type(exc).__name__, model_id=model_id,
                              retryable=True, retries=retries)
                    raise TransientError(f"Bedrock call failed after {retries} retries") from exc
                retries += 1
                self._sleep(wait)

        usage = response.get("usage") or {}
        input_tokens = int(usage.get("inputTokens") or 0)
        output_tokens = int(usage.get("outputTokens") or 0)
        cost = estimate_cost(input_tokens, output_tokens, self._cfg)
        content = ((response.get("output") or {}).get("message") or {}).get("content") or []
        text = "".join(block.get("text", "") for block in content if isinstance(block, dict))

        # The call is already paid for: a failure to write the numbers down must
        # not throw the answer away (that would only cause a second, paid call).
        try:
            self._record(user_id, lecture_id, input_tokens=input_tokens, output_tokens=output_tokens,
                         invocations=1, inference_ms=latency_ms, retries=retries, cost_usd=cost)
            if self._guard is not None:
                self._guard.record(cost)
        except Exception as exc:
            log_event("usage_record_failed", error=type(exc).__name__, lecture_id=lecture_id,
                      input_tokens=input_tokens, output_tokens=output_tokens, cost_usd=cost)
        return ModelResult(
            text=text, input_tokens=input_tokens, output_tokens=output_tokens, latency_ms=latency_ms,
            retries=retries, cost_usd=cost, stop_reason=str(response.get("stopReason") or ""),
            model_id=model_id,
        )

    def _record(self, user_id: Optional[str], lecture_id: Optional[str], **usage: Any) -> None:
        if self._repo is None or not user_id or not lecture_id:
            return
        if not any(usage.values()):
            return
        self._repo.add_usage(user_id, lecture_id, **usage)

    def count_retry(self, user_id: Optional[str], lecture_id: Optional[str]) -> None:
        """Count one application-level retry (e.g. the model returned invalid JSON)."""
        self._record(user_id, lecture_id, retries=1)

    # --- embeddings (AI tutor retrieval) -------------------------------------
    def embed_texts(self, texts: List[str], *, model_id: Optional[str] = None,
                    dimensions: Optional[int] = None,
                    deadline: Optional[float] = None) -> "EmbeddingResult":
        """Embed each text with Amazon Titan Text Embeddings V2 (InvokeModel).

        Same rules as `converse`: the daily spend guard is checked first,
        throttling / 5xx / timeouts are retried with backoff, and the estimated
        cost is added to the daily spend counter. The guard is read once and the
        cost written once for the whole list, so indexing a 50-slide lecture
        does not cost 150 extra S3 requests.

        Embedding usage is NOT added to a lecture's processing metrics: those
        describe the explanation model. Callers store the numbers themselves.
        """
        model_id = model_id or self._cfg.embedding_model_id
        dimensions = int(dimensions or self._cfg.embedding_dimensions)
        if self._guard is not None:
            self._guard.check()
        vectors: List[List[float]] = []
        input_tokens = latency_ms = retries = 0
        try:
            for text in texts:
                body = json.dumps({"inputText": text, "dimensions": dimensions, "normalize": True})
                payload, call_ms, call_retries = self._invoke_embedding(model_id, body, deadline)
                vector = payload.get("embedding")
                if not isinstance(vector, list) or not vector:
                    raise ProcessingError(MODEL_REQUEST_MESSAGE, reason="bedrock_empty_embedding")
                vectors.append([float(value) for value in vector])
                counted = payload.get("inputTextTokenCount")
                # No count in the reply: assume about 4 characters per token rather than "free".
                input_tokens += int(counted) if counted else max(1, (len(text) + 3) // 4)
                latency_ms += call_ms
                retries += call_retries
        finally:
            cost = estimate_embedding_cost(input_tokens, self._cfg)
            if self._guard is not None and cost > 0:
                try:        # already paid for: never lose the vectors over a bookkeeping error
                    self._guard.record(cost)
                except Exception as exc:
                    log_event("usage_record_failed", error=type(exc).__name__,
                              input_tokens=input_tokens, cost_usd=cost)
        return EmbeddingResult(vectors=vectors, input_tokens=input_tokens, latency_ms=latency_ms,
                               retries=retries, cost_usd=cost, model_id=model_id,
                               dimensions=dimensions)

    def _invoke_embedding(self, model_id: str, body: str, deadline: Optional[float]) -> tuple:
        """One InvokeModel call with bounded retries. Returns (payload, latency_ms, retries)."""
        retries = 0
        while True:
            if not self._has_time_for_an_attempt(deadline):
                raise TransientError("not enough time left in this invocation for a model call")
            started = time.perf_counter()
            try:
                response = self._runtime().invoke_model(
                    modelId=model_id, body=body, contentType="application/json",
                    accept="application/json")
                raw = response.get("body")
                payload = json.loads(raw.read() if hasattr(raw, "read") else raw)
                return payload, int((time.perf_counter() - started) * 1000), retries
            except Exception as exc:
                code = error_code(exc)
                if code in PERMANENT_CODES:
                    log_event("bedrock_error", code=code, model_id=model_id, retryable=False)
                    message = MODEL_REQUEST_MESSAGE if code == "ValidationException" else MODEL_ACCESS_MESSAGE
                    raise ProcessingError(message, reason=f"bedrock_{code}") from exc
                if not is_retryable(exc):
                    raise
                wait = self._backoff_seconds(retries)
                if retries >= self._cfg.bedrock_max_retries \
                        or not self._has_time_for_an_attempt(deadline, wait):
                    log_event("bedrock_error", code=code or type(exc).__name__, model_id=model_id,
                              retryable=True, retries=retries)
                    raise TransientError(f"Bedrock call failed after {retries} retries") from exc
                retries += 1
                self._sleep(wait)


@dataclass(frozen=True)
class EmbeddingResult:
    vectors: List[List[float]]
    input_tokens: int
    latency_ms: int
    retries: int
    cost_usd: float
    model_id: str
    dimensions: int


def estimate_embedding_cost(input_tokens: int, cfg: Config) -> float:
    """Estimated USD cost of embedding `input_tokens` tokens (embeddings have no output tokens)."""
    return round((input_tokens / 1000.0) * cfg.price_embedding_per_1k_usd, 8)
