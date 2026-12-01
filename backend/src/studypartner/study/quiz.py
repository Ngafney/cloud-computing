"""Grading and the public views of a quiz (pure functions, no AWS).

Stored question (never sent to the browser as it is):
    {question_id, type, prompt, choices?, slide_numbers, difficulty,
     answer, tolerance?, computation?, explanation, rubric?}

Grading is deterministic (SPEC 2.6):
    multiple_choice   the chosen index equals the answer index
    true_false        the chosen boolean equals the answer
    computational     |given - answer| <= tolerance * |answer|   (relative, default 1 %)
    short_answer and conceptual are NOT graded by the server: the result carries the
    reference answer and rubric with `self_grade_required: true`, and the student
    marks them right or wrong afterwards (PATCH .../submit).
"""
from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from ..util import new_id, now_iso
from .settings import SELF_GRADED_TYPES

MAX_TEXT_ANSWER_CHARS = 4000
ZERO_ANSWER_TOLERANCE = 1e-9
STALE_MESSAGE = "Writing this quiz took too long and was stopped. Please create a new quiz."
LECTURE_FAILED_MESSAGE = "The lecture could not be processed, so this quiz was not written."
WAITING = "queued"      # asked for while the lecture was still being processed (see store.py)
_PUBLIC_FIELDS = ("question_id", "type", "prompt", "choices", "slide_numbers", "difficulty")
_REVEALED_FIELDS = ("answer", "tolerance", "explanation", "rubric")
_NUMBER_RE = re.compile(r"^[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?$")


# --- answers -----------------------------------------------------------------

def normalise_answer(question: dict, value: Any) -> Any:
    """The student's answer in the stored form, or None for "not answered / not usable"."""
    kind = question.get("type")
    if value is None:
        return None
    if kind == "multiple_choice":
        if isinstance(value, str) and value.strip().isdigit():
            value = int(value.strip())
        if isinstance(value, bool) or not isinstance(value, int):
            return None
        return value if 0 <= value < len(question.get("choices") or []) else None
    if kind == "true_false":
        if isinstance(value, bool):
            return value
        if isinstance(value, str) and value.strip().lower() in ("true", "false"):
            return value.strip().lower() == "true"
        return None
    if kind == "computational":
        if isinstance(value, str):           # "0.161" is fine; anything fancier is the browser's job to parse
            value = float(value.strip()) if _NUMBER_RE.match(value.strip()) else None
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            return None
        return value
    if not isinstance(value, str):
        return None
    text = value.strip()[:MAX_TEXT_ANSWER_CHARS]
    return text or None


def numbers_match(given: float, answer: float, tolerance: float) -> bool:
    """Relative tolerance; an answer of exactly 0 is compared with a tiny absolute tolerance."""
    if answer == 0:
        return abs(given) <= ZERO_ANSWER_TOLERANCE
    return abs(given - answer) <= tolerance * abs(answer)


def grade_question(question: dict, answer: Any, default_tolerance: float = 0.01) -> Optional[bool]:
    """True / False for auto-graded questions; None means "the student grades this one"."""
    kind = question.get("type")
    if answer is None:
        return False                      # unanswered is wrong, whatever the type
    if kind in SELF_GRADED_TYPES:
        return None
    if kind == "computational":
        try:
            correct, tolerance = float(question.get("answer")), float(question.get("tolerance") or default_tolerance)
        except (TypeError, ValueError):
            return False
        return numbers_match(float(answer), correct, tolerance)
    return answer == question.get("answer") and type(answer) is type(question.get("answer"))


def score_of(grades: Dict[str, Optional[bool]], total: int) -> dict:
    correct = sum(1 for grade in grades.values() if grade is True)
    pending = sum(1 for grade in grades.values() if grade is None)
    return {
        "correct": correct,
        "incorrect": total - correct - pending,
        "pending": pending,                 # answers waiting for the student's own grade
        "total": total,
        "percent": round(100.0 * correct / total, 1) if total else 0.0,
    }


def grade_attempt(quiz: dict, answers: Dict[str, Any], default_tolerance: float = 0.01) -> dict:
    """Grade one submission. Unknown question ids are ignored; missing answers count as wrong."""
    questions = quiz.get("questions") or []
    given: Dict[str, Any] = {}
    grades: Dict[str, Optional[bool]] = {}
    for question in questions:
        question_id = question["question_id"]
        answer = normalise_answer(question, answers.get(question_id))
        given[question_id] = answer
        grades[question_id] = grade_question(question, answer, default_tolerance)
    return {
        "attempt_id": new_id(),
        "submitted_at": now_iso(),
        "answers": given,
        "grades": grades,
        "self_graded": [],
        "score": score_of(grades, len(questions)),
    }


def apply_self_grades(quiz: dict, attempt: dict, self_grades: Dict[str, Any]) -> int:
    """Record the student's own marks for short-answer / conceptual questions. Returns how many were set."""
    changed = 0
    grades = attempt.setdefault("grades", {})
    self_graded = attempt.setdefault("self_graded", [])
    for question in quiz.get("questions") or []:
        question_id = question["question_id"]
        mark = self_grades.get(question_id)
        if question.get("type") not in SELF_GRADED_TYPES or not isinstance(mark, bool):
            continue
        if (attempt.get("answers") or {}).get(question_id) is None:
            continue                       # an unanswered question stays wrong
        grades[question_id] = mark
        if question_id not in self_graded:
            self_graded.append(question_id)
        changed += 1
    attempt["score"] = score_of(grades, len(quiz.get("questions") or []))
    return changed


# --- views -------------------------------------------------------------------

def is_stale(quiz: dict, now: float, stale_s: int) -> bool:
    """Has writing this quiz taken too long? A quiz that waits for its lecture is never stale."""
    if quiz.get("status") != "generating":
        return False
    # A quiz that waited for its lecture only started later: measure from then.
    since = quiz.get("generation_started_at") or quiz.get("created_at")
    try:
        started = datetime.fromisoformat(str(since).replace("Z", "+00:00"))
    except ValueError:
        return True
    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    return now - started.timestamp() > stale_s


def status_of(quiz: dict, now: float, stale_s: int, lecture_status: Optional[str] = None) -> str:
    """The status to show: "queued", "generating", "ready" or "failed".

    `lecture_status` is the lecture's status when the caller knows it: a quiz
    that waits for a lecture that failed will never be written.
    """
    if quiz.get("status") == WAITING and lecture_status == "failed":
        return "failed"
    return "failed" if is_stale(quiz, now, stale_s) else str(quiz.get("status") or "failed")


def best_score(quiz: dict) -> Optional[float]:
    scores = [float((attempt.get("score") or {}).get("percent") or 0.0) for attempt in quiz.get("attempts") or []]
    return max(scores) if scores else None


def public_question(question: dict, reveal: bool) -> dict:
    """A question as the browser may see it: the answer fields only after a submission."""
    fields = _PUBLIC_FIELDS + (_REVEALED_FIELDS if reveal else ())
    return {key: question[key] for key in fields if key in question}


def result_view(quiz: dict, attempt: dict) -> dict:
    """The graded attempt: per question right / wrong, the correct answer, explanation and slides."""
    answers, grades = attempt.get("answers") or {}, attempt.get("grades") or {}
    results: List[dict] = []
    for question in quiz.get("questions") or []:
        question_id = question["question_id"]
        grade = grades.get(question_id)
        entry = {
            "question_id": question_id,
            "type": question.get("type"),
            "your_answer": answers.get(question_id),
            "correct": grade,
            "self_grade_required": grade is None,
            "self_graded": question_id in (attempt.get("self_graded") or []),
            "correct_answer": question.get("answer"),
            "explanation": question.get("explanation") or "",
            "slide_numbers": question.get("slide_numbers") or [],
        }
        if "tolerance" in question:
            entry["tolerance"] = question["tolerance"]
        if "rubric" in question:
            entry["rubric"] = question["rubric"]
        results.append(entry)
    score = attempt.get("score") or score_of(grades, len(results))
    return {
        "quiz_id": quiz.get("quiz_id"),
        "attempt_id": attempt.get("attempt_id"),
        "submitted_at": attempt.get("submitted_at"),
        "score": score,
        "self_grade_required": score.get("pending", 0) > 0,
        "results": results,
    }


def quiz_summary(quiz: dict, now: float, stale_s: int, lecture_status: Optional[str] = None) -> dict:
    """One row of GET /lectures/{id}/quizzes."""
    status = status_of(quiz, now, stale_s, lecture_status)
    return {
        "quiz_id": quiz.get("quiz_id"),
        "status": status,
        "difficulty": quiz.get("difficulty"),
        "count": int(quiz.get("count") or 0),
        "requested_count": int(quiz.get("requested_count") or quiz.get("count") or 0),
        "types": quiz.get("types") or [],
        "created_at": quiz.get("created_at"),
        "attempt_count": len(quiz.get("attempts") or []),
        "best_score": best_score(quiz),
        "error_message": _error_message(quiz, status),
    }


def _error_message(quiz: dict, status: str) -> Optional[str]:
    if status != "failed":
        return None
    if quiz.get("status") == WAITING:
        return LECTURE_FAILED_MESSAGE
    return quiz.get("error_message") or STALE_MESSAGE


def quiz_view(quiz: dict, now: float, stale_s: int, lecture_status: Optional[str] = None) -> dict:
    """GET /lectures/{id}/quizzes/{quiz_id}: questions without answers until the quiz was submitted."""
    view = quiz_summary(quiz, now, stale_s, lecture_status)
    attempts = quiz.get("attempts") or []
    submitted = bool(attempts)
    ready = view["status"] == "ready"
    view.update({
        "lecture_id": quiz.get("lecture_id"),
        "generated_at": quiz.get("generated_at"),
        "model_id": quiz.get("model_id") or "",
        "submitted": submitted,
        "questions": [public_question(q, reveal=submitted) for q in quiz.get("questions") or []] if ready else [],
        "result": result_view(quiz, attempts[-1]) if submitted and ready else None,
    })
    return view
