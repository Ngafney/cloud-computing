"""Parse and validate what the model returns before anything is stored.

The model is asked for one JSON object per slide. Real replies are messy:
code fences, a sentence before the JSON, LaTeX backslashes that are not
escaped, missing or mistyped fields. Everything here turns such a reply into
exactly the `Slide` shape of docs/API.md, or raises InvalidModelOutput.
"""
from __future__ import annotations

import json
import re
from typing import Any, List, Optional

from .errors import InvalidModelOutput

SLIDE_SOURCES = ("lecture", "supplemental")

_MAX_TITLE = 200
_MAX_EXPLANATION = 20000
_MAX_FIELD = 4000
_MAX_SHORT = 600
_MIN_EXPLANATION = 20
_MIN_GUIDE = 200

# LaTeX commands whose first letter makes "\x" a *valid* JSON escape (\n, \t).
# Without this list "\nabla" would silently become a newline plus "abla".
_LATEX_N_T_WORDS = frozenset(
    """
    nabla nu ne neq neg not notin nmid nleq ngeq nless ngtr nexists nolimits nonumber
    newline nsubseteq nsupseteq nrightarrow nleftarrow ncong nparallel nsim nearrow nwarrow
    theta tau times text textbf textit textrm texttt textsf textnormal tfrac tan tanh to top
    tilde triangle triangleq triangleleft triangleright therefore tbinom tag thinspace thicksim
    thickapprox twoheadrightarrow
    """.split()
)
_WORD_RE = re.compile(r"[A-Za-z]+")
_UNICODE_ESCAPE_RE = re.compile(r"u[0-9a-fA-F]{4}")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_BULLET_RE = re.compile(r"^\s*(?:[-*•]|\d{1,2}[.)])\s+")


# --- JSON extraction ---------------------------------------------------------

def protect_latex_backslashes(raw: str) -> str:
    """Double the backslashes of LaTeX commands so the text can be parsed as JSON.

    Models often write "\\frac{a}{b}" inside a JSON string with a single
    backslash. "\\f" is a valid JSON escape (form feed), so a plain json.loads
    would silently destroy the formula. Properly escaped input is left alone.
    """
    out: List[str] = []
    i, n = 0, len(raw)
    while i < n:
        ch = raw[i]
        if ch != "\\":
            out.append(ch)
            i += 1
            continue
        nxt = raw[i + 1] if i + 1 < n else ""
        if nxt == "\\":                      # already escaped: keep the pair
            out.append("\\\\")
            i += 2
            continue
        if nxt in ('"', "/"):
            out.append(ch + nxt)
            i += 2
            continue
        if nxt and nxt in "bfnrtu":
            match = _WORD_RE.match(raw, i + 1)
            word = match.group(0) if match else ""
            if nxt == "u":
                is_latex = not _UNICODE_ESCAPE_RE.match(raw, i + 1)
            elif nxt in "nt":
                is_latex = word in _LATEX_N_T_WORDS
            else:                            # \b \f \r are never meant literally
                is_latex = len(word) >= 2
            out.append("\\\\" if is_latex else "\\")
            i += 1
            continue
        out.append("\\\\")                   # \alpha, \(, \{ ... are not JSON escapes
        i += 1
    return "".join(out)


def extract_json_object(text: Any, required_key: Optional[str] = None) -> dict:
    """Find and parse the JSON object in a model reply.

    Handles code fences, text before or after the object, raw newlines inside
    strings, unescaped LaTeX and trailing commas.
    """
    if not isinstance(text, str) or "{" not in text:
        raise InvalidModelOutput("model reply contains no JSON object")
    repaired = protect_latex_backslashes(text)
    decoder = json.JSONDecoder(strict=False)

    start = repaired.find("{")
    attempts = 0
    while start != -1 and attempts < 8:
        attempts += 1
        try:
            candidate, _ = decoder.raw_decode(repaired, start)
        except (json.JSONDecodeError, RecursionError):
            candidate = None
        if isinstance(candidate, dict) and (required_key is None or required_key in candidate):
            return candidate
        start = repaired.find("{", start + 1)

    first, last = repaired.find("{"), repaired.rfind("}")
    if last > first:
        chunk = re.sub(r",\s*([}\]])", r"\1", repaired[first:last + 1])
        try:
            candidate = json.loads(chunk, strict=False)
        except (json.JSONDecodeError, RecursionError):
            candidate = None
        if isinstance(candidate, dict) and (required_key is None or required_key in candidate):
            return candidate
    raise InvalidModelOutput("model reply is not valid JSON")


# --- Text helpers ------------------------------------------------------------

def normalise_math_delimiters(text: str) -> str:
    r"""Rewrite \( ... \) and \[ ... \] as $ ... $ and $$ ... $$ (what the frontend renders)."""
    text = re.sub(r"\\\[(.+?)\\\]", lambda m: "$$" + m.group(1).strip() + "$$", text, flags=re.DOTALL)
    return re.sub(r"\\\((.+?)\\\)", lambda m: "$" + m.group(1).strip() + "$", text, flags=re.DOTALL)


def strip_math_delimiters(text: str) -> str:
    """Return bare LaTeX: '$$x^2$$' -> 'x^2'."""
    text = text.strip()
    for left, right in (("$$", "$$"), ("\\[", "\\]"), ("\\(", "\\)"), ("$", "$")):
        if len(text) > len(left) + len(right) and text.startswith(left) and text.endswith(right):
            return text[len(left):-len(right)].strip()
    return text


def _text(value: Any, limit: int = _MAX_FIELD) -> str:
    """Coerce a model value to a clean, bounded string."""
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, (int, float)):
        value = str(value)
    elif isinstance(value, list):
        value = "\n".join(part for part in (_text(v, limit) for v in value) if part)
    if not isinstance(value, str):
        return ""
    value = _CONTROL_CHARS_RE.sub("", value).replace("\r\n", "\n")
    return value.strip()[:limit].strip()


def _markdown(value: Any, limit: int = _MAX_FIELD) -> str:
    return normalise_math_delimiters(_text(value, limit))


def _first(data: dict, *keys: str) -> Any:
    for key in keys:
        if key in data and data[key] not in (None, ""):
            return data[key]
    return None


def _as_list(value: Any) -> list:
    if value is None or value == "":
        return []
    if isinstance(value, list):
        return value
    return [value]


def _string_list(value: Any, max_items: int, limit: int = _MAX_SHORT) -> List[str]:
    if isinstance(value, str):
        value = value.splitlines()
    items = []
    for raw in _as_list(value):
        if isinstance(raw, dict):
            raw = _first(raw, "text", "question", "takeaway", "step", "content")
        text = _BULLET_RE.sub("", _markdown(raw, limit))
        if text:
            items.append(text)
    return items[:max_items]


def _split_pair(text: str) -> tuple:
    """'term: definition' -> ('term', 'definition')."""
    for separator in (": ", " — ", " – ", " - "):
        if separator in text:
            left, right = text.split(separator, 1)
            return left.strip(), right.strip()
    return text.strip(), ""


# --- Slide normalisation -----------------------------------------------------

def _definitions(value: Any) -> List[dict]:
    if isinstance(value, dict):
        value = [{"term": k, "definition": v} for k, v in value.items()]
    result = []
    for raw in _as_list(value):
        if isinstance(raw, dict):
            term = _markdown(_first(raw, "term", "name", "word", "concept"), _MAX_SHORT)
            definition = _markdown(_first(raw, "definition", "meaning", "description", "explanation"))
        else:
            term, definition = _split_pair(_markdown(raw))
        if term and definition:
            result.append({"term": term, "definition": definition})
    return result[:12]


def _variables(value: Any) -> List[dict]:
    if isinstance(value, dict):
        value = [{"symbol": k, "meaning": v} for k, v in value.items()]
    result = []
    for raw in _as_list(value):
        if isinstance(raw, dict):
            symbol = _text(_first(raw, "symbol", "name", "variable"), _MAX_SHORT)
            meaning = _markdown(_first(raw, "meaning", "description", "definition"), _MAX_SHORT)
        else:
            symbol, meaning = _split_pair(_text(raw, _MAX_SHORT))
            meaning = normalise_math_delimiters(meaning)
        symbol = strip_math_delimiters(symbol)
        if symbol:
            result.append({"symbol": symbol, "meaning": meaning})
    return result[:15]


def _formulas(value: Any) -> List[dict]:
    result = []
    for raw in _as_list(value):
        if isinstance(raw, dict):
            latex = _text(_first(raw, "latex", "formula", "equation", "expression"))
            meaning = _markdown(_first(raw, "meaning", "description", "explanation"))
            variables = _variables(raw.get("variables"))
        else:
            latex, meaning, variables = _text(raw), "", []
        latex = strip_math_delimiters(latex)
        if latex:
            result.append({"latex": latex, "meaning": meaning, "variables": variables})
    return result[:12]


def _worked_examples(value: Any) -> List[dict]:
    result = []
    for raw in _as_list(value):
        if not isinstance(raw, dict):
            continue
        problem = _markdown(_first(raw, "problem", "question", "prompt"))
        steps = _string_list(_first(raw, "steps", "solution", "working"), 20, _MAX_FIELD)
        answer = _markdown(_first(raw, "answer", "result", "final_answer"))
        if not problem and not steps:
            continue
        source = _text(raw.get("source"), 40).lower()
        result.append({
            "title": _markdown(raw.get("title"), _MAX_TITLE) or "Worked example",
            "problem": problem,
            "steps": steps,
            "answer": answer,
            # Only claim "lecture" when the model said so; anything else is treated as added material.
            "source": "lecture" if source in ("lecture", "slide", "slides") else "supplemental",
        })
    return result[:5]


def normalise_slide(data: Any, slide_number: int, processing_method: str) -> dict:
    """Turn parsed model output into a valid `Slide`. Raises InvalidModelOutput."""
    if not isinstance(data, dict):
        raise InvalidModelOutput("slide reply is not a JSON object")
    explanation = _markdown(data.get("explanation"), _MAX_EXPLANATION)
    if len(explanation) < _MIN_EXPLANATION:
        raise InvalidModelOutput("slide reply has no usable explanation")
    return {
        "slide_number": int(slide_number),
        "title": _text(data.get("title"), _MAX_TITLE).replace("\n", " ") or f"Slide {slide_number}",
        "processing_method": "multimodal" if processing_method == "multimodal" else "text",
        "explanation": explanation,
        "definitions": _definitions(data.get("definitions")),
        "formulas": _formulas(data.get("formulas")),
        "worked_examples": _worked_examples(data.get("worked_examples")),
        "key_takeaways": _string_list(data.get("key_takeaways"), 10),
        "questions": _string_list(data.get("questions"), 10),
        "visual_description": _markdown(data.get("visual_description")),
        "unreadable_notes": _markdown(data.get("unreadable_notes")),
    }


def parse_slide(model_text: Any, slide_number: int, processing_method: str) -> dict:
    """Model reply (string) -> validated `Slide`."""
    data = extract_json_object(model_text, required_key="explanation")
    return normalise_slide(data, slide_number, processing_method)


def notice_slide(slide_number: int, processing_method: str, explanation: str, note: str) -> dict:
    """A slide that carries an honest notice instead of an AI explanation.

    Used when there is nothing to explain (no extractable text in text-only
    mode) or when the model's reply stayed unusable after the bounded retries.
    """
    return {
        "slide_number": int(slide_number),
        "title": f"Slide {slide_number}",
        "processing_method": "multimodal" if processing_method == "multimodal" else "text",
        "explanation": explanation,
        "definitions": [],
        "formulas": [],
        "worked_examples": [],
        "key_takeaways": [],
        "questions": [],
        "visual_description": "",
        "unreadable_notes": note,
    }


# --- Study guide -------------------------------------------------------------

def clean_study_guide(model_text: Any) -> str:
    """Validate the Markdown study guide. Raises InvalidModelOutput."""
    if not isinstance(model_text, str):
        raise InvalidModelOutput("study guide reply is empty")
    text = _CONTROL_CHARS_RE.sub("", model_text).replace("\r\n", "\n").strip()
    fenced = re.match(r"^```[A-Za-z]*[ \t]*\n(.*?)\n?```$", text, re.DOTALL)
    if fenced:
        text = fenced.group(1).strip()
    text = normalise_math_delimiters(text)
    if len(text) < _MIN_GUIDE or "#" not in text:
        raise InvalidModelOutput("study guide reply is too short or has no headings")
    return text
