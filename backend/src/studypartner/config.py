"""All configuration, read once from environment variables.

Every limit, model ID and price lives here so nothing is hardcoded elsewhere.
The SAM template (template.yaml) sets these variables from stack parameters.
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass
from typing import Mapping, Optional

PROCESSING_MODES = ("text", "multimodal", "hybrid")

# Lambda stops a chain of self-invocations after roughly 16 hops (recursive loop
# detection). One lecture = 1 start + N batches + 1 finalize, so we never plan
# more than this many batch hops and keep the rest as head-room.
MAX_BATCH_HOPS = 8
# The longest chain one lecture needs: start + batches + finalize + one follow-up
# (flashcards). A finished lecture only hands its slot to a waiting lecture inside
# the same chain when this many hops are still left (see Config.max_chain_hops).
LECTURE_CHAIN_HOPS = MAX_BATCH_HOPS + 3


def _str(env: Mapping[str, str], name: str, default: str) -> str:
    value = env.get(name)
    return value.strip() if value and value.strip() else default


def _int(env: Mapping[str, str], name: str, default: int) -> int:
    try:
        return int(float(_str(env, name, str(default))))
    except ValueError:
        return default


def _float(env: Mapping[str, str], name: str, default: float) -> float:
    try:
        return float(_str(env, name, str(default)))
    except ValueError:
        return default


def _bool(env: Mapping[str, str], name: str, default: bool) -> bool:
    value = _str(env, name, "").lower()
    if value in ("1", "true", "yes", "on"):
        return True
    if value in ("0", "false", "no", "off"):
        return False
    return default


@dataclass(frozen=True)
class Config:
    # --- AWS resources -----------------------------------------------------
    data_bucket: str = "studypartner-local"
    process_function_name: str = ""
    region: str = "us-east-1"

    # --- Models ------------------------------------------------------------
    bedrock_model_id: str = "us.amazon.nova-lite-v1:0"   # multimodal slides
    text_model_id: str = "us.amazon.nova-lite-v1:0"      # text slides + study guide
    # USD per 1,000 tokens. Verify on https://aws.amazon.com/bedrock/pricing/
    price_input_per_1k_usd: float = 0.00006
    price_output_per_1k_usd: float = 0.00024
    slide_max_output_tokens: int = 1500     # a full explanation is about 600-1,000 tokens
    incremental_max_output_tokens: int = 600  # "what is new" on a build slide: 40-120 words
    guide_max_output_tokens: int = 5000
    temperature: float = 0.2

    # --- Spending and usage limits ------------------------------------------
    daily_budget_usd: float = 2.0
    max_slides_per_pdf: int = 50
    max_pdf_mb: int = 25
    max_lectures_per_user: int = 60         # a whole course's chapters, for a few courses
    max_courses_per_user: int = 30
    max_active_lectures_per_user: int = 2   # lectures being processed at the same time; the rest wait in line

    # --- Processing queue (lecture_queue.py) --------------------------------
    # There is no queue service (SQS is blocked): a lecture that finds no free
    # slot waits with status "queued" and is started when another one finishes.
    max_chain_hops: int = 16                # Lambda stops a chain of self-invocations after about this many
    queue_kick_grace_s: int = 15            # API safety net: leave a fresh upload to its own S3 event this long
    queue_kick_interval_s: int = 60         # API safety net: start the same lecture at most this often
    queue_restart_after_s: int = 300        # a lecture that got a slot but never began is sent again after this

    # --- Processing ---------------------------------------------------------
    default_processing_mode: str = "multimodal"
    slides_per_batch: int = 5
    image_max_px: int = 1024
    jpeg_quality: int = 80
    slide_text_max_chars: int = 6000        # extracted text sent to the model
    guide_input_max_chars: int = 60000      # slide notes sent for the study guide
    hybrid_threshold: int = 2               # complexity score that triggers multimodal

    # --- Slide awareness (slide_analysis.py) --------------------------------
    # One cheap pass over the deck before any model call. It finds slides that
    # need no AI explanation (title, section, filler) and "animation builds"
    # (a slide that repeats the previous one and adds a little). Every rule is
    # conservative: when in doubt a slide is ordinary "content".
    slide_analysis_enabled: bool = True     # False = treat every slide as "content"
    analysis_thumb_px: int = 96             # longest side of the tiny grayscale render
    analysis_pixel_delta: int = 12          # grey levels (0-255) before a pixel counts as changed
    title_max_words: int = 40               # first slide: at most this many words
    section_max_words: int = 12             # heading-only / closing slide: at most this many words
    agenda_max_words: int = 60              # "Outline" / "Agenda" slide: at most this many words
    lowcontent_max_drawings: int = 3        # more vector shapes than this may be a diagram
    lowcontent_max_ink: float = 0.003       # share of pixels a slide may draw besides text and template
    incremental_min_kept: float = 0.9       # share of the previous slide's words still present
    incremental_max_added_ratio: float = 0.6   # new words / all words; above this it is a new slide
    incremental_max_changed: float = 0.35   # share of thumbnail pixels that may differ
    incremental_min_preserved: float = 0.85    # share of the previous slide's "ink" left untouched
    incremental_min_change: float = 0.001   # below this the two slides look identical

    # --- Reliability --------------------------------------------------------
    bedrock_max_retries: int = 4            # retries after the first attempt
    bedrock_read_timeout_s: int = 120
    json_max_retries: int = 1               # extra attempts when the model returns bad JSON
    max_attempts: int = 3                   # per stage; Lambda async retries twice (= 3 runs)
    min_remaining_ms: int = 150_000         # hand the rest of a batch over below this
    stale_processing_s: int = 4500          # no progress for this long => lecture failed

    # --- Sign-in ------------------------------------------------------------
    token_ttl_s: int = 12 * 3600
    max_failed_logins: int = 10
    login_lockout_s: int = 15 * 60

    # --- Presigned URLs -----------------------------------------------------
    upload_url_expires_s: int = 300
    download_url_expires_s: int = 300

    # --- AI tutor (retrieval + chat) ----------------------------------------
    embedding_model_id: str = "amazon.titan-embed-text-v2:0"
    embedding_dimensions: int = 512         # Titan V2 supports 256, 512 and 1024
    # USD per 1,000 input tokens. Verify on https://aws.amazon.com/bedrock/pricing/
    price_embedding_per_1k_usd: float = 0.00002
    tutor_daily_limit: int = 30             # questions per user per UTC day (SPEC section 11)
    tutor_max_output_tokens: int = 900
    tutor_top_k: int = 6                    # slides retrieved per question
    tutor_min_similarity: float = 0.15      # cosine similarity a retrieved slide must reach
    tutor_fallback_k: int = 3               # slides used when nothing reaches the minimum
    tutor_max_lectures: int = 20            # lectures searched for a whole-course question
    tutor_max_question_chars: int = 1000
    tutor_history_turns: int = 6            # client-held turns that are sent to the model
    tutor_history_chars: int = 1200         # each turn is trimmed to this
    tutor_context_chars: int = 12000        # slide notes sent to the model, in total
    tutor_index_text_chars: int = 1500      # text kept (and embedded) per slide
    tutor_read_timeout_s: int = 20          # the chat runs inside a 30 s API request
    tutor_max_retries: int = 1
    tutor_time_budget_s: int = 27

    @property
    def max_pdf_bytes(self) -> int:
        return self.max_pdf_mb * 1024 * 1024

    def batch_size_for(self, slide_count: int) -> int:
        """Slides per invocation: SLIDES_PER_BATCH, raised for big decks so the
        chain of self-invocations stays short (see MAX_BATCH_HOPS)."""
        return max(1, self.slides_per_batch, math.ceil(max(0, slide_count) / MAX_BATCH_HOPS))

    def model_for(self, method: str) -> str:
        """Model used for one slide processed with the given method."""
        return self.bedrock_model_id if method == "multimodal" else self.text_model_id

    def model_label(self, processing_mode: str) -> str:
        """The `metrics.model_id` string for a lecture in the given mode."""
        if processing_mode == "text":
            return self.text_model_id
        if processing_mode == "multimodal" or self.text_model_id == self.bedrock_model_id:
            return self.bedrock_model_id
        return f"{self.bedrock_model_id},{self.text_model_id}"

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "Config":
        env = os.environ if env is None else env
        d = cls()
        mode = _str(env, "DEFAULT_PROCESSING_MODE", d.default_processing_mode).lower()
        if mode not in PROCESSING_MODES:
            mode = d.default_processing_mode
        model_id = _str(env, "BEDROCK_MODEL_ID", d.bedrock_model_id)
        return cls(
            data_bucket=_str(env, "DATA_BUCKET", d.data_bucket),
            process_function_name=_str(env, "PROCESS_FUNCTION_NAME", d.process_function_name),
            region=_str(env, "AWS_REGION", _str(env, "AWS_DEFAULT_REGION", d.region)),
            bedrock_model_id=model_id,
            text_model_id=_str(env, "TEXT_MODEL_ID", model_id),
            price_input_per_1k_usd=_float(env, "PRICE_INPUT_PER_1K_USD", d.price_input_per_1k_usd),
            price_output_per_1k_usd=_float(env, "PRICE_OUTPUT_PER_1K_USD", d.price_output_per_1k_usd),
            slide_max_output_tokens=_int(env, "SLIDE_MAX_OUTPUT_TOKENS", d.slide_max_output_tokens),
            incremental_max_output_tokens=_int(
                env, "INCREMENTAL_MAX_OUTPUT_TOKENS", d.incremental_max_output_tokens),
            guide_max_output_tokens=_int(env, "GUIDE_MAX_OUTPUT_TOKENS", d.guide_max_output_tokens),
            temperature=_float(env, "MODEL_TEMPERATURE", d.temperature),
            daily_budget_usd=_float(env, "DAILY_BUDGET_USD", d.daily_budget_usd),
            max_slides_per_pdf=_int(env, "MAX_SLIDES_PER_PDF", d.max_slides_per_pdf),
            max_pdf_mb=_int(env, "MAX_PDF_MB", d.max_pdf_mb),
            max_lectures_per_user=_int(env, "MAX_LECTURES_PER_USER", d.max_lectures_per_user),
            max_courses_per_user=_int(env, "MAX_COURSES_PER_USER", d.max_courses_per_user),
            max_active_lectures_per_user=max(1, _int(
                env, "MAX_ACTIVE_LECTURES_PER_USER", d.max_active_lectures_per_user)),
            max_chain_hops=_int(env, "MAX_CHAIN_HOPS", d.max_chain_hops),
            queue_kick_grace_s=max(0, _int(env, "QUEUE_KICK_GRACE_S", d.queue_kick_grace_s)),
            queue_kick_interval_s=max(0, _int(env, "QUEUE_KICK_INTERVAL_S", d.queue_kick_interval_s)),
            queue_restart_after_s=max(0, _int(env, "QUEUE_RESTART_AFTER_S", d.queue_restart_after_s)),
            default_processing_mode=mode,
            slides_per_batch=max(1, _int(env, "SLIDES_PER_BATCH", d.slides_per_batch)),
            image_max_px=max(256, _int(env, "IMAGE_MAX_PX", d.image_max_px)),
            jpeg_quality=_int(env, "JPEG_QUALITY", d.jpeg_quality),
            slide_text_max_chars=_int(env, "SLIDE_TEXT_MAX_CHARS", d.slide_text_max_chars),
            guide_input_max_chars=_int(env, "GUIDE_INPUT_MAX_CHARS", d.guide_input_max_chars),
            hybrid_threshold=_int(env, "HYBRID_THRESHOLD", d.hybrid_threshold),
            slide_analysis_enabled=_bool(env, "SLIDE_ANALYSIS_ENABLED", d.slide_analysis_enabled),
            analysis_thumb_px=min(256, max(32, _int(env, "ANALYSIS_THUMB_PX", d.analysis_thumb_px))),
            analysis_pixel_delta=_int(env, "ANALYSIS_PIXEL_DELTA", d.analysis_pixel_delta),
            title_max_words=_int(env, "TITLE_MAX_WORDS", d.title_max_words),
            section_max_words=_int(env, "SECTION_MAX_WORDS", d.section_max_words),
            agenda_max_words=_int(env, "AGENDA_MAX_WORDS", d.agenda_max_words),
            lowcontent_max_drawings=_int(env, "LOWCONTENT_MAX_DRAWINGS", d.lowcontent_max_drawings),
            lowcontent_max_ink=_float(env, "LOWCONTENT_MAX_INK", d.lowcontent_max_ink),
            incremental_min_kept=_float(env, "INCREMENTAL_MIN_KEPT", d.incremental_min_kept),
            incremental_max_added_ratio=_float(
                env, "INCREMENTAL_MAX_ADDED_RATIO", d.incremental_max_added_ratio),
            incremental_max_changed=_float(env, "INCREMENTAL_MAX_CHANGED", d.incremental_max_changed),
            incremental_min_preserved=_float(
                env, "INCREMENTAL_MIN_PRESERVED", d.incremental_min_preserved),
            incremental_min_change=_float(env, "INCREMENTAL_MIN_CHANGE", d.incremental_min_change),
            bedrock_max_retries=_int(env, "BEDROCK_MAX_RETRIES", d.bedrock_max_retries),
            bedrock_read_timeout_s=_int(env, "BEDROCK_READ_TIMEOUT_S", d.bedrock_read_timeout_s),
            json_max_retries=_int(env, "JSON_MAX_RETRIES", d.json_max_retries),
            max_attempts=max(1, _int(env, "MAX_ATTEMPTS", d.max_attempts)),
            min_remaining_ms=_int(env, "MIN_REMAINING_MS", d.min_remaining_ms),
            stale_processing_s=_int(env, "STALE_PROCESSING_S", d.stale_processing_s),
            token_ttl_s=_int(env, "TOKEN_TTL_S", d.token_ttl_s),
            max_failed_logins=_int(env, "MAX_FAILED_LOGINS", d.max_failed_logins),
            login_lockout_s=_int(env, "LOGIN_LOCKOUT_S", d.login_lockout_s),
            upload_url_expires_s=_int(env, "UPLOAD_URL_EXPIRES_S", d.upload_url_expires_s),
            download_url_expires_s=_int(env, "DOWNLOAD_URL_EXPIRES_S", d.download_url_expires_s),
            embedding_model_id=_str(env, "EMBEDDING_MODEL_ID", d.embedding_model_id),
            embedding_dimensions=_int(env, "EMBEDDING_DIMENSIONS", d.embedding_dimensions),
            price_embedding_per_1k_usd=_float(
                env, "PRICE_EMBEDDING_PER_1K_USD", d.price_embedding_per_1k_usd),
            tutor_daily_limit=max(0, _int(env, "TUTOR_DAILY_LIMIT", d.tutor_daily_limit)),
            tutor_max_output_tokens=max(
                100, _int(env, "TUTOR_MAX_OUTPUT_TOKENS", d.tutor_max_output_tokens)),
            tutor_top_k=max(1, _int(env, "TUTOR_TOP_K", d.tutor_top_k)),
            tutor_min_similarity=_float(env, "TUTOR_MIN_SIMILARITY", d.tutor_min_similarity),
            tutor_fallback_k=max(0, _int(env, "TUTOR_FALLBACK_K", d.tutor_fallback_k)),
            tutor_max_lectures=max(1, _int(env, "TUTOR_MAX_LECTURES", d.tutor_max_lectures)),
            tutor_max_question_chars=max(
                50, _int(env, "TUTOR_MAX_QUESTION_CHARS", d.tutor_max_question_chars)),
            tutor_history_turns=max(0, _int(env, "TUTOR_HISTORY_TURNS", d.tutor_history_turns)),
            tutor_history_chars=max(100, _int(env, "TUTOR_HISTORY_CHARS", d.tutor_history_chars)),
            tutor_context_chars=max(2000, _int(env, "TUTOR_CONTEXT_CHARS", d.tutor_context_chars)),
            tutor_index_text_chars=max(
                200, _int(env, "TUTOR_INDEX_TEXT_CHARS", d.tutor_index_text_chars)),
            tutor_read_timeout_s=max(5, _int(env, "TUTOR_READ_TIMEOUT_S", d.tutor_read_timeout_s)),
            tutor_max_retries=max(0, _int(env, "TUTOR_MAX_RETRIES", d.tutor_max_retries)),
            tutor_time_budget_s=max(10, _int(env, "TUTOR_TIME_BUDGET_S", d.tutor_time_budget_s)),
        )
