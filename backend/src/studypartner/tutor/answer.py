"""Turn the tutor model's reply into {answer, citations, supported}.

The model is asked for a JSON object. Nothing it says about its sources is
trusted: every citation, both in "cited_slides" and inline in the answer text
("[Slide 14]"), is checked against the slides that were actually retrieved for
this question. A citation of any other slide is removed, so the student never
sees a made-up reference.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .. import validation
from ..errors import InvalidModelOutput

MAX_ANSWER_CHARS = 12000
MAX_CITATIONS = 12
TRUNCATED_NOTE = "\n\n*(This answer reached the length limit and was cut short. Ask a narrower question for the rest.)*"

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_NUMBERS = r"\d{1,3}(?:\s*(?:-|–|—|,|and|&|to)\s*(?:slides?\s*)?\d{1,3})*"
# [Slide 14]   [Slides 3-5]   [Markov Chains · Slide 14]   (Slide 7)
_MARKER_RE = re.compile(
    rf"(?P<open>[\[(])\s*(?:(?P<title>(?!slides?\b)[^\[\]()\n]{{1,160}}?)\s*[·•|:,–—-]\s*)?"
    rf"Slides?\s+(?P<numbers>{_NUMBERS})\s*(?P<close>[\])])",
    re.IGNORECASE)
_ITEM_RE = re.compile(r"(-|–|—|to)?\s*(?:slides?\s*)?(\d{1,3})", re.IGNORECASE)
_MAX_RANGE = 12
_REMOVED = "\x00"       # stands in for a removed marker; control characters are stripped from answers first

Citation = Tuple[str, int]      # (lecture_id, slide_number)


@dataclass(frozen=True)
class SourceRef:
    """A slide that was retrieved and shown to the model: the only kind that may be cited."""
    lecture_id: str
    lecture_title: str
    slide_number: int


@dataclass(frozen=True)
class TutorAnswer:
    answer: str
    citations: List[Citation]
    supported: bool
    dropped_citations: int      # citations of slides that were not retrieved (removed)
    was_json: bool
    truncated: bool


def _normalise(text: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


class _Allowed:
    """Lookups over the retrieved slides."""

    def __init__(self, sources: Sequence[SourceRef]):
        self.pairs = {(s.lecture_id, s.slide_number) for s in sources}
        self.lecture_ids: List[str] = []
        self.titles: Dict[str, str] = {}
        self.by_number: Dict[int, List[str]] = {}
        for source in sources:
            if source.lecture_id not in self.lecture_ids:
                self.lecture_ids.append(source.lecture_id)
                self.titles[source.lecture_id] = source.lecture_title
            lectures = self.by_number.setdefault(source.slide_number, [])
            if source.lecture_id not in lectures:
                lectures.append(source.lecture_id)

    def lecture_by_title(self, title: Any) -> Optional[str]:
        wanted = _normalise(title)
        if not wanted:
            return None
        exact = [lid for lid in self.lecture_ids if _normalise(self.titles[lid]) == wanted]
        if exact:
            return exact[0]
        partial = [lid for lid in self.lecture_ids
                   if wanted in _normalise(self.titles[lid]) or _normalise(self.titles[lid]) in wanted]
        return partial[0] if len(partial) == 1 else None

    def resolve(self, lecture: Any, number: int) -> Optional[Citation]:
        """The retrieved slide a (lecture, number) mention points to, or None if there is none."""
        if isinstance(lecture, str) and lecture in self.titles:     # a real lecture id: no guessing
            return (lecture, number) if (lecture, number) in self.pairs else None
        if lecture:     # a title: it must be the title of a lecture we retrieved from
            by_title = self.lecture_by_title(lecture)
            return (by_title, number) if (by_title, number) in self.pairs else None
        # No lecture given: accept only if exactly one retrieved slide has this number.
        lectures = self.by_number.get(number) or []
        return (lectures[0], number) if len(lectures) == 1 else None


def _slide_number(value: Any) -> Optional[int]:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        match = re.search(r"\d{1,4}", value)
        return int(match.group(0)) if match else None
    return None


def _expand(numbers_text: str) -> List[int]:
    numbers: List[int] = []
    for separator, raw in _ITEM_RE.findall(numbers_text):
        value = int(raw)
        if separator and numbers and 0 < value - numbers[-1] <= _MAX_RANGE:
            numbers.extend(range(numbers[-1] + 1, value + 1))
        else:
            numbers.append(value)
    return numbers


def _marker(allowed: _Allowed, lecture_id: str, numbers: List[int], with_title: bool) -> str:
    label = ("Slide " if len(numbers) == 1 else "Slides ") + ", ".join(str(n) for n in numbers)
    return f"[{allowed.titles[lecture_id]} · {label}]" if with_title else f"[{label}]"


def _check_inline(answer: str, allowed: _Allowed) -> Tuple[str, List[Citation], int]:
    """Validate the "[Slide N]" markers in the answer text.

    Returns (text with invented markers removed and the others in a canonical
    form, the valid citations in order of appearance, how many were removed).
    """
    found: List[Citation] = []
    dropped = 0
    with_title = len(allowed.lecture_ids) > 1

    def replace(match: "re.Match[str]") -> str:
        nonlocal dropped
        if (match.group("open") == "[") != (match.group("close") == "]"):
            return match.group(0)
        valid: Dict[str, List[int]] = {}
        for number in _expand(match.group("numbers")):
            citation = allowed.resolve(match.group("title"), number)
            if citation is None:
                dropped += 1
                continue
            if number not in valid.setdefault(citation[0], []):
                valid[citation[0]].append(number)
            if citation not in found:
                found.append(citation)
        if not valid:
            return _REMOVED
        return " ".join(_marker(allowed, lid, numbers, with_title) for lid, numbers in valid.items())

    text = _MARKER_RE.sub(replace, answer)
    # Close the gap a removed marker leaves ("claim [Slide 99]." -> "claim."), touching nothing else.
    text = re.sub(rf"[ \t]*{_REMOVED}(?=[.,;:!?])", "", text)
    text = re.sub(rf"[ \t]*{_REMOVED}", "", text)
    return text, found, dropped


def inline_citations(text: str, slides: Sequence[SourceRef]) -> List[Citation]:
    """The "[Slide N]" markers in `text` that point at one of `slides`, in order of appearance."""
    return _check_inline(str(text or ""), _Allowed(slides))[1]


def _check_listed(cited: Any, allowed: _Allowed) -> Tuple[List[Citation], int]:
    """Validate the model's "cited_slides" list."""
    valid: List[Citation] = []
    dropped = 0
    for item in cited if isinstance(cited, list) else []:
        lecture: Any = None
        number = _slide_number(item)
        if isinstance(item, dict):
            lecture = item.get("lecture_id") or item.get("lecture") or item.get("lecture_title")
            number = _slide_number(item.get("slide_number", item.get("slide", item.get("number"))))
        citation = allowed.resolve(lecture, number) if number is not None else None
        if citation is None:
            dropped += 1
        elif citation not in valid:
            valid.append(citation)
    return valid, dropped


def _as_bool(value: Any) -> Optional[bool]:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in ("true", "yes", "false", "no"):
        return value.strip().lower() in ("true", "yes")
    return None


def _clean(text: Any) -> str:
    if isinstance(text, list):
        text = "\n".join(str(part) for part in text)
    if not isinstance(text, str):
        return ""
    text = _CONTROL_CHARS_RE.sub("", text).replace("\r\n", "\n").strip()
    return validation.normalise_math_delimiters(text[:MAX_ANSWER_CHARS]).strip()


def salvage_answer(text: str) -> str:
    """Pull the "answer" string out of a reply whose JSON is broken or cut off."""
    start = re.search(r'"answer"\s*:\s*"', text or "")
    if not start:
        return ""
    chunk = text[start.end():]
    end, index = len(chunk), 0
    while index < len(chunk):
        if chunk[index] == "\\":
            index += 2
            continue
        if chunk[index] == '"':
            end = index
            break
        index += 1
    raw = chunk[:end]
    if (len(raw) - len(raw.rstrip("\\"))) % 2 == 1:     # cut in the middle of an escape
        raw = raw[:-1]
    try:
        return json.loads('"' + validation.protect_latex_backslashes(raw) + '"', strict=False)
    except ValueError:
        return raw.replace("\\n", "\n").replace('\\"', '"')


def parse_reply(model_text: Any, sources: Sequence[SourceRef], stop_reason: str = "") -> TutorAnswer:
    """Model reply -> validated answer. Raises InvalidModelOutput when there is no usable answer."""
    allowed = _Allowed(sources)
    truncated = stop_reason == "max_tokens"
    flag: Optional[bool] = None
    listed: Any = None
    was_json = True
    try:
        data = validation.extract_json_object(model_text, required_key="answer")
        answer = _clean(data.get("answer"))
        flag = _as_bool(data.get("supported"))
        listed = data.get("cited_slides")
    except InvalidModelOutput:
        was_json = False
        text = model_text if isinstance(model_text, str) else ""
        answer = _clean(salvage_answer(text))
        if not answer and not text.lstrip().startswith(("{", "```")):
            answer = _clean(text)       # the model answered in plain Markdown
    if not answer:
        raise InvalidModelOutput("tutor reply has no usable answer")

    answer, inline, dropped_inline = _check_inline(answer, allowed)
    listed_valid, dropped_listed = _check_listed(listed, allowed)
    citations = listed_valid + [c for c in inline if c not in listed_valid]
    citations = citations[:MAX_CITATIONS]

    # "Supported" needs proof: at least one citation of a slide that was really retrieved.
    supported = bool(citations) and (flag is not False)
    if truncated:
        answer += TRUNCATED_NOTE
    return TutorAnswer(answer=answer, citations=citations, supported=supported,
                       dropped_citations=dropped_inline + dropped_listed, was_json=was_json,
                       truncated=truncated)
