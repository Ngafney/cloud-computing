"""Settings for flashcards and practice quizzes, read from environment variables.

They live here (not in config.py) so the study tools stay a self-contained
add-on. Model ids, prices, retries and the daily AI budget still come from the
main `Config`; every model call still goes through the shared Bedrock wrapper.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping, Optional

CARD_TYPES = ("concept", "definition", "formula", "application", "comparison")
QUESTION_TYPES = ("multiple_choice", "true_false", "short_answer", "computational", "conceptual")
SELF_GRADED_TYPES = ("short_answer", "conceptual")
DIFFICULTIES = ("easy", "medium", "hard")


def _int(env: Mapping[str, str], name: str, default: int) -> int:
    try:
        return int(float(str(env.get(name) or "").strip() or default))
    except ValueError:
        return default


def _float(env: Mapping[str, str], name: str, default: float) -> float:
    try:
        return float(str(env.get(name) or "").strip() or default)
    except ValueError:
        return default


def _bool(env: Mapping[str, str], name: str, default: bool) -> bool:
    value = str(env.get(name) or "").strip().lower()
    if not value:
        return default
    return value not in ("0", "false", "no", "off")


@dataclass(frozen=True)
class StudySettings:
    # --- Flashcards (SPEC 2.5) ------------------------------------------------
    flashcards_min: int = 15
    flashcards_max: int = 30
    flashcards_max_output_tokens: int = 5000
    flashcards_on_finalize: bool = True     # make them when a lecture finishes processing

    # --- Practice quizzes (SPEC 2.6) ------------------------------------------
    quiz_min_questions: int = 5
    quiz_max_questions: int = 20
    quiz_questions_per_call: int = 10       # bigger quizzes are written in several model calls
    quiz_max_output_tokens: int = 5000
    quiz_extra_calls: int = 2               # top-up calls allowed when questions were dropped
    max_quizzes_per_day: int = 10           # per user, UTC day
    max_attempts_per_quiz: int = 20         # stored attempts; the oldest are dropped
    numeric_tolerance: float = 0.01         # relative tolerance for computational answers

    # --- Shared ---------------------------------------------------------------
    notes_max_chars: int = 40000            # slide notes sent to the model
    guide_max_chars: int = 12000            # study guide excerpt sent along with them
    stale_generation_s: int = 1200          # "generating" for longer than this is shown as failed

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "StudySettings":
        env = os.environ if env is None else env
        d = cls()
        return cls(
            flashcards_min=max(1, _int(env, "FLASHCARDS_MIN", d.flashcards_min)),
            flashcards_max=max(1, _int(env, "FLASHCARDS_MAX", d.flashcards_max)),
            flashcards_max_output_tokens=_int(env, "FLASHCARDS_MAX_OUTPUT_TOKENS", d.flashcards_max_output_tokens),
            flashcards_on_finalize=_bool(env, "FLASHCARDS_ON_FINALIZE", d.flashcards_on_finalize),
            quiz_min_questions=max(1, _int(env, "QUIZ_MIN_QUESTIONS", d.quiz_min_questions)),
            quiz_max_questions=max(1, _int(env, "QUIZ_MAX_QUESTIONS", d.quiz_max_questions)),
            quiz_questions_per_call=max(1, _int(env, "QUIZ_QUESTIONS_PER_CALL", d.quiz_questions_per_call)),
            quiz_max_output_tokens=_int(env, "QUIZ_MAX_OUTPUT_TOKENS", d.quiz_max_output_tokens),
            quiz_extra_calls=max(0, _int(env, "QUIZ_EXTRA_CALLS", d.quiz_extra_calls)),
            max_quizzes_per_day=max(0, _int(env, "MAX_QUIZZES_PER_DAY", d.max_quizzes_per_day)),
            max_attempts_per_quiz=max(1, _int(env, "MAX_ATTEMPTS_PER_QUIZ", d.max_attempts_per_quiz)),
            numeric_tolerance=_float(env, "QUIZ_NUMERIC_TOLERANCE", d.numeric_tolerance),
            notes_max_chars=_int(env, "STUDY_NOTES_MAX_CHARS", d.notes_max_chars),
            guide_max_chars=_int(env, "STUDY_GUIDE_MAX_CHARS", d.guide_max_chars),
            stale_generation_s=_int(env, "STUDY_STALE_GENERATION_S", d.stale_generation_s),
        )
