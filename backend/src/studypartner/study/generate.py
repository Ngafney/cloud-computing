"""The model loops for flashcards and quiz questions: build messages -> converse -> validate.

Both follow the pattern of generation.py, with bounded retries. Model calls go
through the shared `BedrockClient` (daily budget guard, backoff, cost estimate).
They are made WITHOUT a lecture id so the wrapper does not add them to the
lecture's processing metrics; the caller records them under
`metrics.study_tools` instead (see store.StudyStore.add_usage).
"""
from __future__ import annotations

import math
import random
from dataclasses import asdict, dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence

from ..bedrock import BedrockClient, ModelResult
from ..config import Config
from ..errors import InvalidModelOutput, ProcessingError
from ..util import log_event
from . import content, prompts, validate
from .settings import QUESTION_TYPES, StudySettings

NO_CONTENT_MESSAGE = (
    "This lecture has no slides with teaching content to build study material from."
)
FLASHCARDS_FAILED_MESSAGE = (
    "The flashcards could not be generated because the AI model's answer was not usable. Please try again."
)
QUIZ_FAILED_MESSAGE = (
    "The quiz could not be generated because the AI model's answer was not usable. "
    "Please try again, or choose different question types."
)
MIN_CARDS = 3
# How the default mix of question types is weighted.
_TYPE_WEIGHTS = {"multiple_choice": 4.0, "true_false": 2.0, "short_answer": 1.5,
                 "computational": 1.5, "conceptual": 1.0}


@dataclass
class Usage:
    """Token, time and cost totals of one generation job (numbers only)."""

    model_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0
    retries: int = 0
    cost_usd: float = 0.0

    def add(self, result: ModelResult) -> None:
        self.model_calls += 1
        self.input_tokens += result.input_tokens
        self.output_tokens += result.output_tokens
        self.latency_ms += result.latency_ms
        self.retries += result.retries
        self.cost_usd = round(self.cost_usd + result.cost_usd, 8)

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


# --- flashcards --------------------------------------------------------------

def flashcard_target(content_slides: int, settings: StudySettings) -> int:
    """How many cards to ask for: 15-30 scaled to the amount of content (SPEC 2.5).

    A deck with only a slide or two cannot carry 15 distinct good cards, so
    very short lectures get fewer instead of padding.
    """
    low, high = settings.flashcards_min, max(settings.flashcards_min, settings.flashcards_max)
    target = max(low, min(high, round(content_slides * 1.25)))
    return max(MIN_CARDS, min(target, content_slides * 5))


def generate_flashcards(bedrock: BedrockClient, cfg: Config, settings: StudySettings, *,
                        lecture_title: str, slides: List[dict], study_guide: str, usage: Usage,
                        lecture_id: Optional[str] = None, deadline: Optional[float] = None) -> List[dict]:
    """Slides + study guide -> validated cards with ids. Raises ProcessingError when it cannot be done."""
    selected = content.study_slides(slides)
    if not selected:
        raise ProcessingError(NO_CONTENT_MESSAGE, reason="no_content_slides")
    valid_slides = {slide["slide_number"] for slide in selected}
    target = flashcard_target(len(selected), settings)
    good_enough = max(MIN_CARDS, math.ceil(target * 0.6))
    best: List[dict] = []
    attempts = 1 + max(0, cfg.json_max_retries)
    for attempt in range(attempts):
        messages = prompts.build_flashcard_messages(
            lecture_title=lecture_title, slides=selected, study_guide=study_guide, total_slides=len(slides),
            target=target, minimum=min(target, settings.flashcards_min), maximum=max(target, settings.flashcards_max),
            notes_max_chars=settings.notes_max_chars, guide_max_chars=settings.guide_max_chars,
            retry=attempt > 0,
        )
        result = bedrock.converse(
            model_id=cfg.text_model_id, system=prompts.FLASHCARDS_SYSTEM_PROMPT, messages=messages,
            max_tokens=settings.flashcards_max_output_tokens, deadline=deadline,
        )
        usage.add(result)
        try:
            cards = validate.parse_cards(result.text, valid_slides, settings.flashcards_max)
        except InvalidModelOutput:
            cards = []
        if len(cards) > len(best):
            best = cards
        if len(best) >= good_enough:
            break
        log_event("invalid_model_output", lecture_id=lecture_id, stage="flashcards", attempt=attempt + 1,
                  stop_reason=result.stop_reason, cards=len(cards), wanted=target)
        if attempt + 1 < attempts:
            usage.retries += 1
    if len(best) < MIN_CARDS:
        raise ProcessingError(FLASHCARDS_FAILED_MESSAGE, reason="invalid_flashcards")
    return [{"card_id": f"c{index:02d}", **card} for index, card in enumerate(best, start=1)]


# --- quiz --------------------------------------------------------------------

def _apportion(count: int, weights: Dict[str, float]) -> Dict[str, int]:
    """Split `count` over the keys in proportion to their weights (largest remainders)."""
    total = sum(weights.values())
    if count <= 0 or total <= 0:
        return {key: 0 for key in weights}
    exact = {key: count * weight / total for key, weight in weights.items()}
    plan = {key: int(value) for key, value in exact.items()}
    left = count - sum(plan.values())
    for key in sorted(weights, key=lambda k: exact[k] - plan[k], reverse=True)[:left]:
        plan[key] += 1
    return plan


def plan_types(count: int, types: Sequence[str]) -> Dict[str, int]:
    """How many questions of each allowed type a quiz of `count` questions should have."""
    return _apportion(count, {kind: _TYPE_WEIGHTS[kind] for kind in QUESTION_TYPES if kind in types})


def _plan_for_call(plan: Dict[str, int], questions: List[dict], ask: int) -> Dict[str, int]:
    """The mix to request now: what the overall plan still lacks, scaled to this call."""
    have: Dict[str, int] = {}
    for question in questions:
        have[question["type"]] = have.get(question["type"], 0) + 1
    missing = {kind: float(max(0, wanted - have.get(kind, 0))) for kind, wanted in plan.items()}
    if sum(missing.values()) <= 0:            # every type is covered: any allowed type will do
        missing = {kind: _TYPE_WEIGHTS[kind] for kind in plan}
    return _apportion(ask, missing)


def _pick(new: List[dict], plan: Dict[str, int], questions: List[dict], need: int) -> List[dict]:
    """Up to `need` of the new questions, preferring the types the quiz still lacks.

    Calls ask for a few extra questions as a margin; when they all survive, the
    surplus is dropped here without upsetting the planned mix of types.
    """
    if len(new) <= need:
        return new
    lacking = dict(plan)
    for question in questions:
        lacking[question["type"]] = lacking.get(question["type"], 0) - 1
    keep: List[int] = []
    for index, question in enumerate(new):
        if len(keep) < need and lacking.get(question["type"], 0) > 0:
            lacking[question["type"]] -= 1
            keep.append(index)
    for index in range(len(new)):
        if len(keep) >= need:
            break
        if index not in keep:
            keep.append(index)
    return [new[index] for index in sorted(keep)]          # keep the model's order


def _least_covered(slides: List[dict], questions: List[dict], share: float = 0.5) -> List[int]:
    """The slides the quiz has asked least about so far (about half of them), in slide order.

    Every call sees the same lecture, so without a nudge later calls mostly repeat the
    first call's questions, which are then thrown away as duplicates.
    """
    numbers = [slide["slide_number"] for slide in slides]
    used: Dict[int, int] = {n: 0 for n in numbers}
    for question in questions:
        for n in question.get("slide_numbers") or []:
            if n in used:
                used[n] += 1
    keep = max(1, math.ceil(len(numbers) * share))
    order = {n: i for i, n in enumerate(numbers)}
    chosen = sorted(numbers, key=lambda n: (used[n], order[n]))[:keep]
    return sorted(chosen)


def generate_quiz_questions(bedrock: BedrockClient, cfg: Config, settings: StudySettings, *,
                            lecture_title: str, slides: List[dict], study_guide: str,
                            difficulty: str, count: int, types: Sequence[str], usage: Usage,
                            existing: Optional[List[dict]] = None, quiz_id: str = "",
                            deadline: Optional[float] = None,
                            on_progress: Optional[Callable[[List[dict]], None]] = None) -> List[dict]:
    """Write up to `count` validated questions (with ids), in as few model calls as possible.

    `existing` are questions saved by an earlier, interrupted run of the same
    job; they are kept and only the missing ones are written. Fewer questions
    than requested are returned when the model keeps producing unusable ones;
    none at all raises ProcessingError.
    """
    selected = content.study_slides(slides)
    if not selected:
        raise ProcessingError(NO_CONTENT_MESSAGE, reason="no_content_slides")
    valid_slides = {slide["slide_number"] for slide in selected}
    types = [kind for kind in QUESTION_TYPES if kind in types]
    plan = plan_types(count, types)
    questions: List[dict] = [q for q in (existing or []) if isinstance(q, dict) and q.get("prompt")][:count]
    seen = {validate.fingerprint(q["prompt"]) for q in questions}
    rng = random.Random(f"{quiz_id}:{len(questions)}")
    per_call = max(1, settings.quiz_questions_per_call)
    max_calls = math.ceil(max(1, count - len(questions)) / per_call) + max(0, settings.quiz_extra_calls)
    calls = unusable_in_a_row = 0

    while len(questions) < count and calls < max_calls and unusable_in_a_row < 2:
        need = count - len(questions)
        # Ask for a margin: some questions are always thrown away (duplicates, unusable answer keys).
        ask = min(per_call, need + max(2, math.ceil(need * 0.3)))
        messages = prompts.build_quiz_messages(
            lecture_title=lecture_title, slides=selected, study_guide=study_guide, total_slides=len(slides),
            difficulty=difficulty, count=ask, plan=_plan_for_call(plan, questions, ask), allowed_types=types,
            avoid=[q["prompt"] for q in questions],
            focus_slides=_least_covered(selected, questions) if questions else (),
            notes_max_chars=settings.notes_max_chars, guide_max_chars=settings.guide_max_chars,
            retry=unusable_in_a_row > 0,
        )
        result = bedrock.converse(
            model_id=cfg.text_model_id, system=prompts.QUIZ_SYSTEM_PROMPT, messages=messages,
            max_tokens=settings.quiz_max_output_tokens, deadline=deadline,
        )
        calls += 1
        usage.add(result)
        try:
            new, stats = validate.parse_questions(
                result.text, valid_slides=valid_slides, allowed_types=types, difficulty=difficulty,
                default_tolerance=settings.numeric_tolerance, seen=seen, rng=rng)
        except InvalidModelOutput:
            new, stats = [], {"received": 0}
        # Numbers only: how many questions came back, were kept, and failed the numeric check.
        log_event("quiz_questions_checked", quiz_id=quiz_id, call=calls, asked=ask,
                  stop_reason=result.stop_reason, **stats)
        if new:
            unusable_in_a_row = 0
            questions.extend(_pick(new, plan, questions, need))
            if on_progress is not None:
                on_progress(questions)
        else:
            unusable_in_a_row += 1
            usage.retries += 1

    if len(questions) < max(1, min(3, count)):
        raise ProcessingError(QUIZ_FAILED_MESSAGE, reason="invalid_quiz")
    return [{**question, "question_id": f"q{index:02d}"} for index, question in enumerate(questions, start=1)]
