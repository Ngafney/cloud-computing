"""Turn one PDF page into a `Slide`, and a list of slides into a study guide.

This is where prompts, the Bedrock wrapper and output validation meet.
Flashcards, quizzes and the tutor (P1) can be added here as further functions
that follow the same pattern: build messages -> converse -> validate.
"""
from __future__ import annotations

from typing import Any, List, Optional, Tuple

from . import pdf as pdf_tools
from . import prompts, validation
from .bedrock import BedrockClient
from .config import Config
from .errors import InvalidModelOutput, ProcessingError
from .util import log_event

MIN_TEXT_FOR_TEXT_MODE = 15   # characters; below this there is nothing to explain from text alone

NO_TEXT_EXPLANATION = (
    "*No text could be extracted from this slide, and this lecture was processed in text-only "
    "mode, so no AI explanation was generated.* The slide is probably an image, a scan or a "
    "diagram. Upload the lecture again in **multimodal** or **hybrid** mode to have it explained."
)
NO_TEXT_NOTE = "Text-only mode cannot read this slide: it has no extractable text."
FAILED_EXPLANATION = (
    "*The AI explanation for this slide could not be generated: the model's answer was not "
    "usable after retrying.* The original slide is still available in the viewer."
)
FAILED_NOTE = "The automatic explanation failed for this slide."
TRUNCATED_GUIDE_NOTE = (
    "\n\n> **Note:** this study guide reached the maximum length and may be cut short at the end."
)


def choose_method(processing_mode: str, complexity: Optional[pdf_tools.Complexity], cfg: Config) -> str:
    """'text' or 'multimodal' for one slide, given the lecture's processing mode."""
    if processing_mode == "text":
        return "text"
    if processing_mode == "hybrid" and complexity is not None:
        return "multimodal" if complexity.needs_multimodal(cfg.hybrid_threshold) else "text"
    return "multimodal"


def explain_slide(bedrock: BedrockClient, cfg: Config, *, page: Any, slide_number: int,
                  total_slides: int, lecture_title: str, processing_mode: str,
                  user_id: Optional[str] = None, lecture_id: Optional[str] = None,
                  deadline: Optional[float] = None) -> Tuple[dict, dict]:
    """Explain one PDF page. Returns (slide, stats); stats holds only numbers and labels."""
    text = pdf_tools.extract_text(page)
    complexity = pdf_tools.analyse_page(page, text) if processing_mode == "hybrid" else None
    method = choose_method(processing_mode, complexity, cfg)
    stats = {
        "slide_number": slide_number, "method": method, "model_calls": 0,
        "input_tokens": 0, "output_tokens": 0, "latency_ms": 0, "cost_usd": 0.0,
        "outcome": "ok",
    }
    if complexity is not None:
        stats["complexity_score"] = complexity.score
        stats["complexity_reasons"] = list(complexity.reasons)

    if method == "text" and len("".join(text.split())) < MIN_TEXT_FOR_TEXT_MODE:
        stats["outcome"] = "no_text"
        return validation.notice_slide(slide_number, "text", NO_TEXT_EXPLANATION, NO_TEXT_NOTE), stats

    image = None
    if method == "multimodal":
        image = pdf_tools.render_page_jpeg(page, cfg.image_max_px, cfg.jpeg_quality)
        stats["image_bytes"] = len(image)

    model_id = cfg.model_for(method)
    stats["model_id"] = model_id
    for attempt in range(1 + max(0, cfg.json_max_retries)):
        messages = prompts.build_slide_messages(
            slide_number=slide_number, total_slides=total_slides, lecture_title=lecture_title,
            slide_text=text, image_jpeg=image, max_text_chars=cfg.slide_text_max_chars,
            retry=attempt > 0,
        )
        result = bedrock.converse(
            model_id=model_id, system=prompts.SLIDE_SYSTEM_PROMPT, messages=messages,
            max_tokens=cfg.slide_max_output_tokens, user_id=user_id, lecture_id=lecture_id,
            deadline=deadline,
        )
        stats["model_calls"] += 1
        stats["input_tokens"] += result.input_tokens
        stats["output_tokens"] += result.output_tokens
        stats["latency_ms"] += result.latency_ms
        stats["cost_usd"] = round(stats["cost_usd"] + result.cost_usd, 8)
        try:
            return validation.parse_slide(result.text, slide_number, method), stats
        except InvalidModelOutput:
            log_event("invalid_model_output", lecture_id=lecture_id, slide_number=slide_number,
                      attempt=attempt + 1, stop_reason=result.stop_reason)
            if attempt < cfg.json_max_retries:
                bedrock.count_retry(user_id, lecture_id)

    stats["outcome"] = "fallback"
    return validation.notice_slide(slide_number, method, FAILED_EXPLANATION, FAILED_NOTE), stats


def write_study_guide(bedrock: BedrockClient, cfg: Config, *, lecture_title: str, slides: List[dict],
                      user_id: Optional[str] = None, lecture_id: Optional[str] = None,
                      deadline: Optional[float] = None) -> Tuple[str, dict]:
    """Generate the Markdown study guide from the stored slide explanations."""
    stats = {"model_id": cfg.text_model_id, "model_calls": 0, "input_tokens": 0,
             "output_tokens": 0, "latency_ms": 0, "cost_usd": 0.0}
    for attempt in range(1 + max(0, cfg.json_max_retries)):
        messages = prompts.build_guide_messages(
            lecture_title=lecture_title, slides=slides,
            max_input_chars=cfg.guide_input_max_chars, retry=attempt > 0,
        )
        result = bedrock.converse(
            model_id=cfg.text_model_id, system=prompts.GUIDE_SYSTEM_PROMPT, messages=messages,
            max_tokens=cfg.guide_max_output_tokens, user_id=user_id, lecture_id=lecture_id,
            deadline=deadline,
        )
        stats["model_calls"] += 1
        stats["input_tokens"] += result.input_tokens
        stats["output_tokens"] += result.output_tokens
        stats["latency_ms"] += result.latency_ms
        stats["cost_usd"] = round(stats["cost_usd"] + result.cost_usd, 8)
        try:
            markdown = validation.clean_study_guide(result.text)
        except InvalidModelOutput:
            log_event("invalid_model_output", lecture_id=lecture_id, stage="study_guide",
                      attempt=attempt + 1, stop_reason=result.stop_reason)
            if attempt < cfg.json_max_retries:
                bedrock.count_retry(user_id, lecture_id)
            continue
        if result.stop_reason == "max_tokens":
            markdown += TRUNCATED_GUIDE_NOTE
        return markdown, stats
    raise ProcessingError(
        "The study guide could not be generated because the AI model's answer was not usable. "
        "Please delete this lecture and upload it again.",
        reason="invalid_study_guide",
    )
