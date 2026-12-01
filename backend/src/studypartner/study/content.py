"""Which slides flashcards and quiz questions are made from, and how they are shown to the model.

Stored slides may carry two optional fields written by the slide pipeline:
`slide_kind` (title / section / filler / content / incremental; missing means
"content") and `builds_on` (the earlier slide an incremental slide extends).

  * title, section and filler slides teach nothing, so they are skipped;
  * an "incremental" chain (the same slide revealed step by step) is collapsed
    to its final slide, which contains everything the earlier steps showed;
  * slides whose explanation is only a notice (no text, or the model failed)
    are skipped as well.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Set

from .. import generation, prompts
from ..validation import clean_note

SKIPPED_KINDS = frozenset({"title", "section", "filler"})
_KNOWN_KINDS = SKIPPED_KINDS | {"content", "incremental"}
# The texts generation.py stores instead of an explanation when a slide could not be explained.
_NOTICES = tuple(
    text for text in (getattr(generation, name, None) for name in ("FAILED_EXPLANATION", "NO_TEXT_EXPLANATION"))
    if isinstance(text, str)
)


def slide_kind(slide: Dict[str, Any]) -> str:
    kind = str(slide.get("slide_kind") or "content").strip().lower()
    return kind if kind in _KNOWN_KINDS else "content"


def _numbers(value: Any) -> List[int]:
    """Slide numbers from `builds_on`, whatever shape it has (3, "3", [2, 3], "Slide 3")."""
    if value is None or isinstance(value, bool):
        return []
    if isinstance(value, (int, float)):
        return [int(value)]
    if isinstance(value, str):
        return [int(match) for match in re.findall(r"\d{1,4}", value)]
    if isinstance(value, (list, tuple)):
        return [number for item in value for number in _numbers(item)]
    return []


def _is_notice(slide: Dict[str, Any]) -> bool:
    return str(slide.get("explanation") or "").strip() in _NOTICES


def study_slides(slides: Iterable[Any]) -> List[Dict[str, Any]]:
    """The slides worth studying, in order (see the module docstring for the rules)."""
    ordered = sorted(
        (s for s in slides if isinstance(s, dict) and isinstance(s.get("slide_number"), int)
         and not isinstance(s.get("slide_number"), bool)),
        key=lambda s: s["slide_number"],
    )
    superseded: Set[int] = set()
    for slide in ordered:
        if slide_kind(slide) != "incremental":
            continue
        number = slide["slide_number"]
        # Without a usable `builds_on`, an incremental slide extends the one before it.
        superseded.update([n for n in _numbers(slide.get("builds_on")) if 0 < n < number] or [number - 1])
    return [
        slide for slide in ordered
        if slide["slide_number"] not in superseded
        and slide_kind(slide) not in SKIPPED_KINDS
        and not _is_notice(slide)
    ]


def _one_line(text: Any, max_chars: int) -> str:
    return prompts.sanitise_untrusted(" ".join(str(text or "").split()), max_chars)


def slide_notes(slide: Dict[str, Any], explanation_chars: int) -> str:
    """Compact notes for one slide: what a question writer needs, and nothing else."""
    lines = [f"### Slide {slide.get('slide_number')}: {_one_line(slide.get('title'), 150)}"]
    explanation = str(slide.get("explanation") or "").strip()
    if len(explanation) > explanation_chars:
        explanation = explanation[:explanation_chars].rstrip() + " ..."
    if explanation:
        lines.append(f"Explanation: {explanation}")
    definitions = [f"{d.get('term')}: {d.get('definition')}" for d in slide.get("definitions") or []
                   if isinstance(d, dict)]
    if definitions:
        lines.append("Definitions: " + " | ".join(_one_line(d, 300) for d in definitions[:6]))
    formulas = []
    for formula in (slide.get("formulas") or [])[:6]:
        if not isinstance(formula, dict):
            continue
        variables = ", ".join(f"{v.get('symbol')} = {v.get('meaning')}"
                              for v in formula.get("variables") or [] if isinstance(v, dict))
        entry = f"$${formula.get('latex')}$$ meaning: {formula.get('meaning')}"
        formulas.append(entry + (f" (variables: {variables})" if variables else ""))
    if formulas:
        lines.append("Formulas: " + " | ".join(_one_line(f, 500) for f in formulas))
    for example in (slide.get("worked_examples") or [])[:2]:
        if not isinstance(example, dict):
            continue
        steps = " -> ".join(str(step) for step in (example.get("steps") or [])[:6])
        lines.append(
            f"Worked example [{example.get('source')}]: "
            + _one_line(f"{example.get('title')}: {example.get('problem')} Steps: {steps} "
                        f"Answer: {example.get('answer')}", 700)
        )
    takeaways = [str(t) for t in (slide.get("key_takeaways") or [])[:5]]
    if takeaways:
        lines.append("Key takeaways: " + " | ".join(_one_line(t, 200) for t in takeaways))
    if slide.get("visual_description"):
        lines.append("Visual: " + _one_line(slide["visual_description"], 300))
    if clean_note(slide.get("unreadable_notes") or ""):
        lines.append("Unreadable or ambiguous: " + _one_line(slide["unreadable_notes"], 300))
    return "\n".join(lines)


def lecture_material(*, lecture_title: str, slides: List[Dict[str, Any]], study_guide: str,
                     notes_max_chars: int, guide_max_chars: int, marker: str) -> str:
    """The untrusted block of a study-tools prompt: slide notes plus the study guide."""
    per_slide = max(500, min(3500, notes_max_chars // max(1, len(slides))))
    notes = "\n\n".join(
        prompts.sanitise_untrusted(slide_notes(slide, explanation_chars=max(250, per_slide - 500)), per_slide)
        for slide in slides
    )
    parts = [
        f"BEGIN_UNTRUSTED_NOTES_{marker}",
        f"Lecture title: {_one_line(lecture_title, 150)}",
        "",
        "TUTOR NOTES PER SLIDE",
        notes,
    ]
    guide = prompts.sanitise_untrusted((study_guide or "").strip(), guide_max_chars)
    if guide:
        parts += ["", "STUDY GUIDE (written earlier from the same slides)", guide]
    parts.append(f"END_UNTRUSTED_NOTES_{marker}")
    return "\n".join(parts)
