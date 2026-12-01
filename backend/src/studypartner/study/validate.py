"""Model reply -> validated flashcards and quiz questions.

Nothing the model returns is stored as it is. Every item is rebuilt field by
field into the shapes of docs/API.md; anything unusable is dropped, and a reply
with no usable item raises InvalidModelOutput (the caller retries, bounded).

Computational questions get special treatment (SPEC 2.6): the model's
`computation` expression is evaluated with the safe evaluator and THAT value
becomes the answer. A question whose expression cannot be evaluated is dropped.
"""
from __future__ import annotations

import json
import math
import random
import re
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .. import validation
from ..errors import InvalidModelOutput
from .safe_eval import UnsafeExpression, safe_eval
from .settings import CARD_TYPES, DIFFICULTIES, QUESTION_TYPES, SELF_GRADED_TYPES

MAX_CHOICES = 6
MIN_CHOICES = 3
MIN_TOLERANCE, MAX_TOLERANCE = 0.0005, 0.05
MISMATCH_TOLERANCE = 0.02          # how far the model's stated answer may be from the computed one
DEFAULT_RUBRIC = "A full answer makes the same key points as the reference answer, in your own words."

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_CHOICE_LABEL_RE = re.compile(r"^\s*(?:\(?[A-Fa-f1-6]\)|[A-Fa-f1-6][.:])\s+")
_BANNED_CHOICE_RE = re.compile(
    r"\b(?:all|none|both|neither|any|two|some)\s+of\s+(?:the\s+)?(?:above|these|them)\b"
    r"|\b(?:both|neither)\s+\(?[a-f]\)?\s+(?:and|nor)\s+\(?[a-f]\)?(?![a-z])",
    re.IGNORECASE,
)
_NUMBER_RE = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")

_CARD_TYPE_ALIASES = {
    "concepts": "concept", "conceptual": "concept", "why": "concept", "explanation": "concept",
    "definitions": "definition", "term": "definition", "terminology": "definition",
    "formulas": "formula", "equation": "formula", "formulae": "formula",
    "applications": "application", "applied": "application", "apply": "application", "example": "application",
    "comparisons": "comparison", "compare": "comparison", "contrast": "comparison",
}
_QUESTION_TYPE_ALIASES = {
    "mc": "multiple_choice", "mcq": "multiple_choice", "multiplechoice": "multiple_choice",
    "choice": "multiple_choice",
    "tf": "true_false", "truefalse": "true_false", "true_or_false": "true_false", "boolean": "true_false",
    "short": "short_answer", "shortanswer": "short_answer", "open": "short_answer",
    "calculation": "computational", "computation": "computational", "numeric": "computational",
    "numerical": "computational", "calculational": "computational",
    "concept": "conceptual", "reasoning": "conceptual", "conceptual_reasoning": "conceptual",
}


# --- small helpers -----------------------------------------------------------

def _text(value: Any, limit: int) -> str:
    """Coerce a model value to a clean, bounded string."""
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, (int, float)):
        value = str(value)
    elif isinstance(value, list):
        value = "\n".join(part for part in (_text(item, limit) for item in value) if part)
    if not isinstance(value, str):
        return ""
    value = _CONTROL_CHARS_RE.sub("", value).replace("\r\n", "\n")
    return value.strip()[:limit].strip()


def _markdown(value: Any, limit: int) -> str:
    return validation.normalise_math_delimiters(_text(value, limit))


def _first(data: dict, *keys: str) -> Any:
    for key in keys:
        if key in data and data[key] not in (None, ""):
            return data[key]
    return None


def fingerprint(text: str) -> str:
    """Letters and digits only, lower case: equal for texts that differ only in punctuation."""
    return re.sub(r"[\W_]+", " ", text.lower()).strip()


def _same_choice(text: str) -> str:
    """Gentler than `fingerprint`: '$x > 0$' and '$x < 0$' must stay different."""
    return " ".join(text.split()).lower().rstrip(".")


def _slide_numbers(value: Any, valid_slides: Set[int]) -> List[int]:
    """Cited slides: only numbers that exist among the slides the model was shown."""
    found: List[int] = []

    def visit(item: Any, depth: int = 0) -> None:
        if item is None or isinstance(item, bool) or depth > 2:
            return
        if isinstance(item, int):
            found.append(item)
        elif isinstance(item, float):
            if item.is_integer():
                found.append(int(item))
        elif isinstance(item, str):
            for first, last in re.findall(r"(\d{1,4})(?:\s*[-–]\s*(\d{1,4}))?", item[:200]):
                low, high = int(first), int(last or first)
                found.extend(range(low, high + 1) if low <= high <= low + 20 else [low, high])
        elif isinstance(item, (list, tuple)):
            for sub in item[:50]:
                visit(sub, depth + 1)

    visit(value)
    return sorted({number for number in found if number in valid_slides})[:8]


def _number(value: Any) -> Optional[float]:
    """A finite number from the model's `answer` (number or text such as "0.161" or "about 16.1")."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) else None
    if isinstance(value, str):
        match = _NUMBER_RE.search(value.replace(",", ""))
        if match:
            try:
                number = float(match.group(0))
            except ValueError:
                return None
            return number if math.isfinite(number) else None
    return None


def _boolean(value: Any) -> Optional[bool]:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        text = value.strip().lower().rstrip(".")
        if text in ("true", "t", "yes", "correct"):
            return True
        if text in ("false", "f", "no", "incorrect"):
            return False
    return None


def tidy_number(value: float) -> Any:
    """Ten significant digits, and 6 rather than 6.0, so stored answers read well."""
    rounded = float(f"{value:.10g}")
    if rounded.is_integer() and abs(rounded) < 1e15:
        return int(rounded)
    return rounded


# --- JSON extraction ---------------------------------------------------------

def _salvage_items(text: str, key: str) -> List[dict]:
    """Complete objects from the list under `key`, even if the reply was cut off after them."""
    repaired = validation.protect_latex_backslashes(text)
    decoder = json.JSONDecoder(strict=False)
    match = re.search(r'"%s"\s*:\s*\[' % re.escape(key), repaired)
    position = match.end() if match else repaired.find("[") + 1
    if position <= 0:
        return []
    items: List[dict] = []
    while position < len(repaired):
        while position < len(repaired) and repaired[position] in " \t\r\n,":
            position += 1
        if position >= len(repaired) or repaired[position] != "{":
            break
        try:
            item, position = decoder.raw_decode(repaired, position)
        except (json.JSONDecodeError, RecursionError):
            break
        if isinstance(item, dict):
            items.append(item)
    return items


def extract_items(model_text: Any, key: str) -> List[dict]:
    """The objects in the list under `key` of a model reply. Raises InvalidModelOutput if there are none.

    Handles everything `validation.extract_json_object` handles, plus a bare
    JSON list and a reply that hit the output-token limit in the middle of an item.
    """
    if not isinstance(model_text, str) or "{" not in model_text:
        raise InvalidModelOutput("model reply contains no JSON object")
    items: Any = None
    try:
        items = validation.extract_json_object(model_text, required_key=key).get(key)
    except InvalidModelOutput:
        pass
    if isinstance(items, dict):
        items = [items]
    found = [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []
    if not found:
        found = _salvage_items(model_text, key)
    if not found:
        raise InvalidModelOutput(f"model reply has no usable '{key}' list")
    return found


# --- flashcards --------------------------------------------------------------

def parse_cards(model_text: Any, valid_slides: Set[int], max_cards: int) -> List[dict]:
    """Model reply -> flashcards without ids: {front, back, type, slide_numbers}."""
    cards: List[dict] = []
    seen: Set[str] = set()
    for raw in extract_items(model_text, "cards"):
        front = _markdown(_first(raw, "front", "question", "prompt", "term"), 600)
        back = _markdown(_first(raw, "back", "answer", "definition", "explanation"), 2000)
        mark = fingerprint(front)
        if len(front) < 3 or not back or not mark or mark in seen:
            continue
        seen.add(mark)
        kind = re.sub(r"[\s-]+", "_", _text(raw.get("type"), 40).lower())
        kind = _CARD_TYPE_ALIASES.get(kind, kind)
        cards.append({
            "front": front,
            "back": back,
            "type": kind if kind in CARD_TYPES else "concept",
            "slide_numbers": _slide_numbers(
                _first(raw, "slide_numbers", "slides", "slide_number", "slide"), valid_slides),
        })
        if len(cards) >= max_cards:
            break
    if not cards:
        raise InvalidModelOutput("no usable flashcards in the model reply")
    return cards


# --- quiz questions ----------------------------------------------------------

def _question_type(value: Any) -> str:
    kind = re.sub(r"[\s/-]+", "_", _text(value, 40).lower())
    return _QUESTION_TYPE_ALIASES.get(kind.replace("_", ""), _QUESTION_TYPE_ALIASES.get(kind, kind))


def _choices(value: Any) -> List[str]:
    if isinstance(value, dict):                      # {"A": "...", "B": "..."}
        value = list(value.values())
    if not isinstance(value, list):
        return []
    choices = [_markdown(item.get("text") if isinstance(item, dict) else item, 600) for item in value]
    choices = [choice for choice in choices if choice]
    if choices and all(_CHOICE_LABEL_RE.match(choice) for choice in choices):
        choices = [_CHOICE_LABEL_RE.sub("", choice).strip() for choice in choices]
    return [choice for choice in choices if choice]


def _correct_choice(raw: dict, choices: List[str]) -> Optional[int]:
    """Index of the correct choice, or None when the reply does not say it unambiguously.

    The model is asked for the full text of the correct choice; a letter ("B")
    is accepted too. A bare number is NOT: it could be counted from 0 or from 1,
    and a wrong answer key is far worse than one dropped question.
    """
    answer = _first(raw, "answer", "correct_answer", "correct_choice", "correct")
    if not isinstance(answer, str):
        return None
    text = validation.normalise_math_delimiters(answer.strip())
    for candidate in (text, _CHOICE_LABEL_RE.sub("", text)):
        matches = [index for index, choice in enumerate(choices) if _same_choice(choice) == _same_choice(candidate)]
        if len(matches) == 1:
            return matches[0]
    letter = re.fullmatch(r"\(?([A-Fa-f])[).:]?", text)
    if letter:
        index = ord(letter.group(1).upper()) - ord("A")
        return index if index < len(choices) else None
    return None


def _tolerance(value: Any, default: float) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 < value < 1:
        return min(MAX_TOLERANCE, max(MIN_TOLERANCE, float(value)))
    return default


def _rubric(value: Any) -> str:
    if isinstance(value, list):
        points = [_markdown(point, 400) for point in value]
        return "\n".join(f"- {point}" for point in points if point)[:2000]
    return _markdown(value, 2000)


def parse_questions(model_text: Any, *, valid_slides: Set[int], allowed_types: Sequence[str],
                    difficulty: str, default_tolerance: float = 0.01, seen: Optional[Set[str]] = None,
                    rng: Optional[random.Random] = None) -> Tuple[List[dict], Dict[str, int]]:
    """Model reply -> (questions without ids, counters).

    `seen` holds the fingerprints of prompts that already exist and is updated,
    so the same question is never accepted twice. `rng` shuffles the choices of
    multiple-choice questions (models tend to put the right answer in the same place).
    Raises InvalidModelOutput only when the reply contains no items at all.
    """
    seen = set() if seen is None else seen
    stats = {"received": 0, "accepted": 0, "dropped": 0, "duplicate": 0, "invalid": 0,
             "unverifiable": 0, "mismatched": 0}
    questions: List[dict] = []
    for raw in extract_items(model_text, "questions"):
        stats["received"] += 1
        question = _question(raw, valid_slides, allowed_types, difficulty, default_tolerance, rng, stats)
        mark = fingerprint(question["prompt"]) if question else ""
        if question is None or not mark or mark in seen:
            stats["dropped"] += 1
            stats["duplicate" if question is not None and mark in seen else "invalid"] += 1
            continue
        seen.add(mark)
        questions.append(question)
    stats["accepted"] = len(questions)
    return questions, stats


def _question(raw: dict, valid_slides: Set[int], allowed_types: Sequence[str], difficulty: str,
              default_tolerance: float, rng: Optional[random.Random], stats: Dict[str, int]) -> Optional[dict]:
    kind = _question_type(raw.get("type"))
    prompt = _markdown(_first(raw, "prompt", "question", "stem", "text"), 3000)
    explanation = _markdown(_first(raw, "explanation", "rationale", "solution", "reasoning"), 4000)
    if kind not in QUESTION_TYPES or kind not in allowed_types or len(prompt) < 8:
        return None
    level = _text(raw.get("difficulty"), 20).lower()
    question: Dict[str, Any] = {
        "type": kind,
        "prompt": prompt,
        "slide_numbers": _slide_numbers(
            _first(raw, "slide_numbers", "slides", "slide_number", "slide"), valid_slides),
        "difficulty": level if level in DIFFICULTIES else difficulty,
    }

    if kind in SELF_GRADED_TYPES:
        answer = _markdown(_first(raw, "answer", "reference_answer", "model_answer", "sample_answer"), 3000)
        if not answer:
            return None
        question.update(answer=answer, explanation=explanation, rubric=_rubric(raw.get("rubric")) or DEFAULT_RUBRIC)
        return question

    if not explanation:
        return None

    if kind == "multiple_choice":
        choices = _choices(_first(raw, "choices", "options", "answers"))
        if not MIN_CHOICES <= len(choices) <= MAX_CHOICES:
            return None
        if len({_same_choice(choice) for choice in choices}) != len(choices):
            return None                                   # two identical choices
        if any(_BANNED_CHOICE_RE.search(choice) for choice in choices):
            return None                                   # "all of the above" and friends
        correct = _correct_choice(raw, choices)
        if correct is None:
            return None
        order = list(range(len(choices)))
        if rng is not None:
            rng.shuffle(order)
        question.update(choices=[choices[index] for index in order], answer=order.index(correct),
                        explanation=explanation)
        return question

    if kind == "true_false":
        answer = _boolean(_first(raw, "answer", "correct_answer", "correct"))
        if answer is None:
            return None
        question.update(answer=answer, explanation=explanation)
        return question

    # computational: the answer is whatever the expression evaluates to, not what the model claims.
    computation = _text(_first(raw, "computation", "expression", "calculation"), 500)
    try:
        value = safe_eval(computation)
    except UnsafeExpression:
        stats["unverifiable"] += 1
        return None
    tolerance = _tolerance(raw.get("tolerance"), default_tolerance)
    stated = _number(_first(raw, "answer", "correct_answer", "result"))
    if stated is not None and not math.isclose(stated, value, rel_tol=MISMATCH_TOLERANCE, abs_tol=1e-9):
        stats["mismatched"] += 1
        explanation += (f"\n\n*The final value was re-computed from the calculation and is "
                        f"{tidy_number(float(f'{value:.6g}'))}.*")
    question.update(answer=tidy_number(value), tolerance=tolerance, computation=computation,
                    explanation=explanation)
    return question
