"""Cost calculation, the daily spend guard, retries and usage recording."""
import time

import pytest

from fakes import FakeBedrockRuntime, client_error, slide_reply
from studypartner import generation
from studypartner.bedrock import BedrockClient, SpendGuard, estimate_cost, is_retryable
from studypartner.config import Config
from studypartner.errors import BudgetExceeded, ProcessingError, TransientError
from studypartner.repo import empty_metrics
from studypartner.util import today_utc

USER, LECTURE = "user-1", "lecture-1"
MESSAGES = [{"role": "user", "content": [{"text": "hello"}]}]


@pytest.fixture
def lecture(repo):
    repo.put_lecture({"user_id": USER, "lecture_id": LECTURE, "course_id": "c", "status": "processing",
                      "metrics": empty_metrics("model-x")})
    return lambda: repo.get_lecture(USER, LECTURE)


def call(bedrock, **kwargs):
    return bedrock.converse(model_id="model-x", system="sys", messages=MESSAGES, max_tokens=100,
                            user_id=USER, lecture_id=LECTURE, **kwargs)


# --- cost ----------------------------------------------------------------------

def test_cost_uses_the_configured_prices():
    cfg = Config(price_input_per_1k_usd=0.00006, price_output_per_1k_usd=0.00024)
    assert estimate_cost(1000, 1000, cfg) == pytest.approx(0.0003)
    assert estimate_cost(2500, 800, cfg) == pytest.approx(2.5 * 0.00006 + 0.8 * 0.00024)
    assert estimate_cost(0, 0, cfg) == 0
    assert estimate_cost(1_000_000, 0, Config(price_input_per_1k_usd=0.003)) == pytest.approx(3.0)


def test_prices_and_limits_come_from_environment_variables():
    cfg = Config.from_env({
        "PRICE_INPUT_PER_1K_USD": "0.001", "PRICE_OUTPUT_PER_1K_USD": "6.0E-5", "DAILY_BUDGET_USD": "0.5",
        "BEDROCK_MODEL_ID": "amazon.nova-lite-v1:0", "MAX_SLIDES_PER_PDF": "10", "SLIDES_PER_BATCH": "3",
        "DEFAULT_PROCESSING_MODE": "hybrid", "IMAGE_MAX_PX": "not a number",
    })
    assert cfg.price_input_per_1k_usd == 0.001 and cfg.price_output_per_1k_usd == 0.00006
    assert cfg.daily_budget_usd == 0.5 and cfg.max_slides_per_pdf == 10 and cfg.slides_per_batch == 3
    assert cfg.text_model_id == "amazon.nova-lite-v1:0"       # follows the main model unless set
    assert cfg.default_processing_mode == "hybrid"
    assert cfg.image_max_px == 1024                           # bad value -> safe default
    assert Config.from_env({"DEFAULT_PROCESSING_MODE": "bogus"}).default_processing_mode == "multimodal"


def test_model_label_per_mode():
    same = Config(bedrock_model_id="a", text_model_id="a")
    mixed = Config(bedrock_model_id="a", text_model_id="b")
    assert same.model_label("hybrid") == "a"
    assert (mixed.model_label("text"), mixed.model_label("multimodal"), mixed.model_label("hybrid")) == \
        ("b", "a", "a,b")
    assert (mixed.model_for("text"), mixed.model_for("multimodal")) == ("b", "a")


def test_batch_size_grows_for_big_decks_to_keep_the_invocation_chain_short():
    cfg = Config(slides_per_batch=5)
    assert cfg.batch_size_for(12) == 5
    assert cfg.batch_size_for(40) == 5
    assert cfg.batch_size_for(50) == 7
    assert Config(slides_per_batch=1).batch_size_for(50) == 7
    assert Config(slides_per_batch=1).batch_size_for(3) == 1


# --- successful call -------------------------------------------------------------

def test_successful_call_returns_text_usage_and_records_metrics(bedrock, bedrock_runtime, repo, lecture):
    bedrock_runtime.replies.append("the answer")
    result = call(bedrock)
    assert result.text == "the answer"
    assert (result.input_tokens, result.output_tokens, result.retries) == (1000, 500, 0)
    assert result.cost_usd == pytest.approx(0.00006 + 0.5 * 0.00024)
    assert result.latency_ms >= 0 and result.stop_reason == "end_turn"

    request = bedrock_runtime.requests[0]
    assert request["modelId"] == "model-x" and request["system"] == [{"text": "sys"}]
    assert request["inferenceConfig"]["maxTokens"] == 100

    metrics = lecture()["metrics"]
    assert metrics["input_tokens"] == 1000 and metrics["output_tokens"] == 500
    assert metrics["model_invocations"] == 1 and metrics["retries"] == 0
    assert metrics["estimated_cost_usd"] == pytest.approx(result.cost_usd)
    assert repo.get_daily_spend(today_utc()) == pytest.approx(result.cost_usd)


def test_usage_accumulates_over_calls(bedrock, repo, lecture):
    for _ in range(3):
        call(bedrock)
    metrics = lecture()["metrics"]
    assert metrics["model_invocations"] == 3 and metrics["input_tokens"] == 3000
    assert repo.get_daily_spend(today_utc()) == pytest.approx(metrics["estimated_cost_usd"])


def test_a_bare_client_without_repo_still_works(cfg, bedrock_runtime):
    result = BedrockClient(cfg, repo=None, client=bedrock_runtime).converse(
        model_id="m", system="s", messages=MESSAGES, max_tokens=10)
    assert result.input_tokens == 1000


# --- daily budget guard -----------------------------------------------------------

def test_budget_guard_blocks_before_calling_the_model(bedrock, bedrock_runtime, repo, cfg, lecture):
    repo.add_daily_spend(today_utc(), cfg.daily_budget_usd)
    with pytest.raises(BudgetExceeded) as error:
        call(bedrock)
    assert bedrock_runtime.requests == []                     # nothing was sent, nothing was spent
    assert "budget" in error.value.user_message.lower()
    assert lecture()["metrics"]["model_invocations"] == 0


def test_budget_guard_allows_calls_below_the_limit_and_stops_at_it(repo, bedrock_runtime, lecture):
    cfg = Config(daily_budget_usd=0.0004)                     # each fake call costs 0.00018
    bedrock = BedrockClient(cfg, repo, client=bedrock_runtime, sleep=lambda s: None)
    call(bedrock)
    call(bedrock)
    call(bedrock)                                             # 0.00036 < 0.0004 -> still allowed
    with pytest.raises(BudgetExceeded):
        call(bedrock)
    assert len(bedrock_runtime.requests) == 3


def test_yesterdays_spend_does_not_count_today(repo):
    repo.add_daily_spend("2000-01-01", 99.0)
    SpendGuard(repo, 1.0).check()


def test_zero_budget_is_a_kill_switch(repo):
    with pytest.raises(BudgetExceeded):
        SpendGuard(repo, 0.0).check()


# --- retries -----------------------------------------------------------------------

def test_throttling_is_retried_with_exponential_backoff(cfg, repo, bedrock_runtime, lecture):
    sleeps = []
    bedrock = BedrockClient(cfg, repo, client=bedrock_runtime, sleep=sleeps.append, jitter=lambda: 1.0)
    bedrock_runtime.errors += [
        client_error("ThrottlingException", 429),
        client_error("ServiceUnavailableException", 503),
        client_error("ModelTimeoutException", 408),
    ]
    result = call(bedrock)
    assert result.retries == 3 and len(bedrock_runtime.requests) == 4
    assert sleeps == [2.0, 4.0, 8.0]
    assert lecture()["metrics"]["retries"] == 3 and lecture()["metrics"]["model_invocations"] == 1


def test_retries_are_bounded(cfg, repo, bedrock_runtime, lecture):
    bedrock = BedrockClient(cfg, repo, client=bedrock_runtime, sleep=lambda s: None)
    bedrock_runtime.errors += [client_error("ThrottlingException", 429)] * 10
    with pytest.raises(TransientError):
        call(bedrock)
    assert len(bedrock_runtime.requests) == 1 + cfg.bedrock_max_retries
    assert lecture()["metrics"]["retries"] == cfg.bedrock_max_retries
    assert lecture()["metrics"]["model_invocations"] == 0


def test_no_retry_that_could_run_past_the_deadline(bedrock, bedrock_runtime, cfg, lecture):
    bedrock_runtime.errors += [client_error("ThrottlingException", 429)] * 3
    # Room for exactly one worst-case (timed-out) request, but not for a backoff plus another one.
    with pytest.raises(TransientError):
        call(bedrock, deadline=time.monotonic() + cfg.bedrock_read_timeout_s + 0.5)
    assert len(bedrock_runtime.requests) == 1


def test_no_call_is_started_when_the_invocation_is_about_to_end(bedrock, bedrock_runtime, cfg, lecture):
    with pytest.raises(TransientError):
        call(bedrock, deadline=time.monotonic() + cfg.bedrock_read_timeout_s - 1)
    assert bedrock_runtime.requests == []                     # nothing sent, nothing spent
    assert call(bedrock, deadline=time.monotonic() + cfg.bedrock_read_timeout_s + 60).input_tokens == 1000


def test_network_timeouts_are_retried(bedrock, bedrock_runtime, lecture):
    class ReadTimeoutError(Exception):
        pass

    bedrock_runtime.errors.append(ReadTimeoutError("timed out"))
    assert call(bedrock).retries == 1


@pytest.mark.parametrize("code,expected_reason", [
    ("AccessDeniedException", "bedrock_AccessDeniedException"),
    ("ResourceNotFoundException", "bedrock_ResourceNotFoundException"),
    ("ValidationException", "bedrock_ValidationException"),
])
def test_permanent_errors_are_not_retried(bedrock, bedrock_runtime, lecture, code, expected_reason):
    bedrock_runtime.errors.append(client_error(code, 400, message="arn:aws:secret-detail"))
    with pytest.raises(ProcessingError) as error:
        call(bedrock)
    assert len(bedrock_runtime.requests) == 1
    assert error.value.reason == expected_reason
    assert "arn:aws" not in error.value.user_message          # no internals in what the student sees


def test_unknown_errors_are_passed_through(bedrock, bedrock_runtime, lecture):
    bedrock_runtime.errors.append(KeyError("bug"))
    with pytest.raises(KeyError):
        call(bedrock)


def test_retry_classification():
    assert is_retryable(client_error("ThrottlingException", 429))
    assert is_retryable(client_error("SomethingNew", 500))
    assert not is_retryable(client_error("AccessDeniedException", 403))
    assert not is_retryable(ValueError("x"))


def test_a_failed_metrics_write_does_not_lose_a_paid_answer(cfg, bedrock_runtime):
    class BrokenRepo:
        def get_daily_spend(self, day):
            return 0.0

        def add_usage(self, *args, **kwargs):
            raise TransientError("s3 hiccup")

        def add_daily_spend(self, day, cost):
            raise TransientError("s3 hiccup")

    bedrock = BedrockClient(cfg, BrokenRepo(), client=bedrock_runtime)
    assert call(bedrock).input_tokens == 1000


# --- generation: bounded JSON retry ---------------------------------------------------

class _Page:
    """Enough of a PyMuPDF page for text-mode generation."""

    def get_text(self, kind):
        return "Supply and demand determine the market price of a good."


def explain(bedrock, cfg, mode="text"):
    return generation.explain_slide(
        bedrock, cfg, page=_Page(), slide_number=2, total_slides=5, lecture_title="Economics",
        processing_mode=mode, user_id=USER, lecture_id=LECTURE)


def test_invalid_json_is_retried_once_then_succeeds(bedrock, bedrock_runtime, cfg, lecture):
    bedrock_runtime.replies += ["Sorry, here is prose instead of JSON.", slide_reply(2)]
    slide, stats = explain(bedrock, cfg)
    assert slide["title"] == "Topic 2" and stats["model_calls"] == 2 and stats["outcome"] == "ok"
    assert "could not be read as JSON" in FakeBedrockRuntime.prompt_text(bedrock_runtime.requests[1])
    metrics = lecture()["metrics"]
    assert metrics["model_invocations"] == 2 and metrics["retries"] == 1


def test_json_retries_are_bounded_and_end_in_an_honest_notice(bedrock, bedrock_runtime, cfg, lecture):
    bedrock_runtime.replies += ["nope", "still nope", slide_reply(2)]
    slide, stats = explain(bedrock, cfg)
    assert len(bedrock_runtime.requests) == 1 + cfg.json_max_retries
    assert stats["outcome"] == "fallback"
    assert "could not be generated" in slide["explanation"]
    assert slide["unreadable_notes"] and slide["slide_number"] == 2


def test_text_mode_sends_no_image_and_uses_the_text_model(bedrock_runtime, repo, lecture):
    cfg = Config(bedrock_model_id="vision-model", text_model_id="text-model")
    bedrock = BedrockClient(cfg, repo, client=bedrock_runtime)
    slide, stats = explain(bedrock, cfg, mode="text")
    request = bedrock_runtime.requests[0]
    assert request["modelId"] == "text-model" and not FakeBedrockRuntime.has_image(request)
    assert slide["processing_method"] == "text" and stats["method"] == "text"
    assert request["inferenceConfig"]["maxTokens"] == cfg.slide_max_output_tokens
