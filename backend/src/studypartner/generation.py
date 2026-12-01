"""Turn one PDF page into a `Slide`, and a list of slides into a study guide.

This is where prompts, the Bedrock wrapper and output validation meet.
Flashcards, quizzes and the tutor (P1) can be added here as further functions
that follow the same pattern: build messages -> converse -> validate.
"""
from __future__ import annotations

import re
from typing import Any, Callable, List, Optional, Tuple

from . import pdf as pdf_tools
from . import prompts, validation
from .bedrock import BedrockClient
from .config import Config
from .errors import InvalidModelOutput, ProcessingError
from .slide_analysis import LOW_CONTENT_KINDS
from .util import log_event

MIN_TEXT_FOR_TEXT_MODE = 15   # characters; below this there is nothing to explain from text alone
MAX_BUILD_CHAIN = 12          # how far back a long animation build is followed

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
SAME_AS_PREVIOUS_EXPLANATION = (
    "This slide repeats slide {previous}: nothing new was found on it. "
    "See slide {previous} for the explanation."
)
VISUAL_CHANGE_EXPLANATION = (
    "This slide builds on slide {previous} and its text is unchanged, so whatever is new is "
    "something to look at (for example a highlight or an added drawing). This lecture was "
    "processed in text-only mode, which cannot see that. See slide {previous} for the explanation."
)
VISUAL_CHANGE_NOTE = "Text-only mode cannot see what changed visually on this slide."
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


# --- slides that need no model call ------------------------------------------

_MARKDOWN_SPECIAL_RE = re.compile(r"([\\`*_{}\[\]<>#|~$])")
_LIST_MARKER_RE = re.compile(r"^\s*(?:[•◦▪■●○‣*–—-]|\(?\d{1,2}[.)])\s+")


def _md(text: Any, limit: int = 160) -> str:
    """Slide text made safe to drop into a Markdown sentence (it is untrusted)."""
    text = " ".join(str(text or "").split())
    if len(text) > limit:
        text = text[:limit].rstrip() + "…"
    return _MARKDOWN_SPECIAL_RE.sub(r"\\\1", text)


def _items(lines: Any, max_items: int) -> List[str]:
    """Slide lines as short, safe items for a sentence: no list marker, no Markdown."""
    items = [_md(_LIST_MARKER_RE.sub("", str(line)), 80)
             for line in (lines if isinstance(lines, list) else [])[:max_items]]
    return [item for item in items if item]


def _also_on_slide(lines: Any, max_lines: int = 5) -> str:
    parts = _items(lines, max_lines)
    return f" Also on the slide: {' · '.join(parts)}." if parts else ""


def minimal_slide(slide_number: int, info: dict) -> dict:
    """The fixed, one-line `Slide` for a title, section or filler slide.

    No model is involved: the wording is ours and the only slide content is the
    slide's own heading and lines (from slide_analysis). `processing_method` is
    "skipped" so the frontend and the metrics can tell these slides apart.
    """
    kind = info.get("slide_kind")
    reason = info.get("reason")
    heading = " ".join(str(info.get("heading") or "").split())[:160]
    lines = info.get("lines")
    # Each sentence reads on its own (the API, the study guide) and under the small
    # label the viewer puts above it ("Title slide", "Section divider", "No new material").
    if kind == "title":
        title = heading or "Title slide"
        explanation = (f"This lecture is titled **{_md(heading)}**." if heading
                       else "This is the lecture's title slide.") + _also_on_slide(lines)
    elif kind == "section":
        title = f"Section: {heading}" if heading else "Section divider"
        explanation = (f"The lecture moves on to a new part: **{_md(heading)}**." if heading
                       else "The lecture moves on to a new part.") + _also_on_slide(lines, 3)
    elif reason == "agenda":
        title = heading or "Agenda"
        topics = _items(lines, 10)
        explanation = (f"An agenda slide. It lists what the lecture covers: {'; '.join(topics)}." if topics
                       else "An agenda slide with nothing new to study.")
    elif reason == "blank":
        title = "Blank slide"
        explanation = "This slide is empty, so there is nothing to explain."
    else:
        title = heading or "Closing slide"
        explanation = (f"A closing or pause slide (“{_md(heading)}”) with nothing new to study." if heading
                       else "A closing or pause slide with nothing new to study.")
    return validation.notice_slide(slide_number, "skipped", explanation, "", title=title, slide_kind=kind)


def load_build_chain(get_slide: Callable[[int], Optional[dict]], builds_on: Any) -> Optional[List[dict]]:
    """The stored slides an incremental slide builds on, oldest first.

    Follows `builds_on` back to the slide that started the build. Returns None
    when the previous slide is missing or its explanation failed: then nothing
    was taught that a "what is new" explanation could lean on, and the caller
    explains the slide in full instead.
    """
    chain: List[dict] = []
    number = builds_on
    while isinstance(number, int) and not isinstance(number, bool) and number >= 1 \
            and len(chain) < MAX_BUILD_CHAIN:
        slide = get_slide(number)
        if not isinstance(slide, dict):
            break
        if slide.get("explanation") == FAILED_EXPLANATION:
            return None
        chain.append(slide)
        if slide.get("slide_kind") != "incremental":
            break
        number = slide.get("builds_on")
    if not chain:
        return None
    chain.reverse()
    return chain


def explain_slide(bedrock: BedrockClient, cfg: Config, *, page: Any, slide_number: int,
                  total_slides: int, lecture_title: str, processing_mode: str,
                  user_id: Optional[str] = None, lecture_id: Optional[str] = None,
                  deadline: Optional[float] = None, info: Optional[dict] = None,
                  build_chain: Optional[List[dict]] = None) -> Tuple[dict, dict]:
    """Explain one PDF page. Returns (slide, stats); stats holds only numbers and labels.

    `info` is the slide's entry from the deck pre-analysis (slide_analysis.py);
    without it the slide is ordinary content. `build_chain` is what
    `load_build_chain` returned for an incremental slide.

      title / section / filler   a fixed note, no model call
      incremental                a short "what is new" explanation that is given
                                 a summary of the earlier slide(s), not their text
      content                    the full (but focused) explanation
    """
    info = info or {}
    kind = info.get("slide_kind") or "content"
    stats = {
        "slide_number": slide_number, "method": "skipped", "slide_kind": kind, "model_calls": 0,
        "input_tokens": 0, "output_tokens": 0, "latency_ms": 0, "cost_usd": 0.0,
        "outcome": "ok",
    }
    if info.get("reason"):
        stats["analysis_reason"] = info["reason"]
    if kind in LOW_CONTENT_KINDS:
        stats["outcome"] = "skipped"
        return minimal_slide(slide_number, info), stats

    builds_on = info.get("builds_on") if kind == "incremental" else None
    if kind == "incremental" and not (isinstance(builds_on, int) and build_chain):
        kind, builds_on = "content", None       # nothing to build on: explain it in full
        stats["slide_kind"] = kind
    incremental = kind == "incremental"

    text = pdf_tools.extract_text(page)
    complexity = pdf_tools.analyse_page(page, text) if processing_mode == "hybrid" else None
    method = choose_method(processing_mode, complexity, cfg)
    new_text = str(info.get("new_text") or "") if incremental else ""
    visual_only = incremental and not new_text.strip()
    if visual_only and processing_mode == "hybrid":
        method = "multimodal"                   # the only new thing is something to look at
    stats["method"] = method
    if complexity is not None:
        stats["complexity_score"] = complexity.score
        stats["complexity_reasons"] = list(complexity.reasons)

    if incremental:
        stats["builds_on"] = builds_on
        previous_title = str(build_chain[-1].get("title") or "") or None
        if info.get("duplicate"):
            stats.update(method="skipped", outcome="duplicate")
            return validation.notice_slide(
                slide_number, "skipped", SAME_AS_PREVIOUS_EXPLANATION.format(previous=builds_on), "",
                title=previous_title, slide_kind="incremental", builds_on=builds_on), stats
        if visual_only and method == "text":
            stats.update(method="skipped", outcome="visual_change_unread")
            return validation.notice_slide(
                slide_number, "skipped", VISUAL_CHANGE_EXPLANATION.format(previous=builds_on),
                VISUAL_CHANGE_NOTE, title=previous_title, slide_kind="incremental",
                builds_on=builds_on), stats

    if method == "text" and len("".join(text.split())) < MIN_TEXT_FOR_TEXT_MODE:
        stats["outcome"] = "no_text"
        return validation.notice_slide(slide_number, "text", NO_TEXT_EXPLANATION, NO_TEXT_NOTE), stats

    image = None
    if method == "multimodal":
        image = pdf_tools.render_page_jpeg(page, cfg.image_max_px, cfg.jpeg_quality)
        stats["image_bytes"] = len(image)

    model_id = cfg.model_for(method)
    stats["model_id"] = model_id
    system = prompts.INCREMENTAL_SYSTEM_PROMPT if incremental else prompts.SLIDE_SYSTEM_PROMPT
    max_tokens = cfg.incremental_max_output_tokens if incremental else cfg.slide_max_output_tokens
    already_explained = prompts.summarise_build(build_chain) if incremental else ""
    for attempt in range(1 + max(0, cfg.json_max_retries)):
        if incremental:
            messages = prompts.build_incremental_messages(
                slide_number=slide_number, total_slides=total_slides, lecture_title=lecture_title,
                builds_on=builds_on, already_explained=already_explained, new_text=new_text,
                slide_text=text, image_jpeg=image, change_region=str(info.get("change_region") or ""),
                max_text_chars=cfg.slide_text_max_chars, retry=attempt > 0,
            )
        else:
            messages = prompts.build_slide_messages(
                slide_number=slide_number, total_slides=total_slides, lecture_title=lecture_title,
                slide_text=text, image_jpeg=image, max_text_chars=cfg.slide_text_max_chars,
                retry=attempt > 0,
            )
        result = bedrock.converse(
            model_id=model_id, system=system, messages=messages,
            max_tokens=max_tokens, user_id=user_id, lecture_id=lecture_id,
            deadline=deadline,
        )
        stats["model_calls"] += 1
        stats["input_tokens"] += result.input_tokens
        stats["output_tokens"] += result.output_tokens
        stats["latency_ms"] += result.latency_ms
        stats["cost_usd"] = round(stats["cost_usd"] + result.cost_usd, 8)
        try:
            return validation.parse_slide(result.text, slide_number, method, slide_kind=kind,
                                          builds_on=builds_on), stats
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
