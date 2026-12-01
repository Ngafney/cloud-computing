"""Fixtures and scripted model replies for the flashcard and quiz tests.

Test modules import the fixtures they need:

    from study_fixtures import api, bedrock_runtime, processor  # noqa: F401

`bedrock_runtime`, `processor` and `api` replace the fixtures of the same name
from conftest.py for that module only: a fake model that also answers
flashcard and quiz prompts, a processor with the study tools switched on, and
an API that can start jobs on the fake Lambda client.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Sequence

import pytest

from conftest import make_pdf
from fakes import FakeBedrockRuntime
from studypartner.handlers.api import Api
from studypartner.handlers.process import Processor
from studypartner.invoker import LambdaInvoker
from studypartner.study import prompts as study_prompts
from studypartner.study.jobs import StudyJobs
from studypartner.study.settings import StudySettings

CALL_COST = 0.00018      # 1000 input + 500 output tokens at the default Nova Lite prices


# --- what a well-behaved model returns ----------------------------------------------------

def card(number: int, slides: Sequence[int] = (1,), **overrides: Any) -> dict:
    kinds = ["concept", "definition", "formula", "application", "comparison"]
    data = {
        "front": f"Why does idea {number} matter?",
        "back": f"Because of reason {number}. $E = mc^2$ (Slide {slides[0]})",
        "type": kinds[number % len(kinds)],
        "slide_numbers": list(slides),
    }
    data.update(overrides)
    return data


def flashcards_reply(count: int = 18, slides: Sequence[int] = (1, 2, 3)) -> str:
    slides = list(slides) or [1]
    return json.dumps({"cards": [card(n, [slides[n % len(slides)]]) for n in range(1, count + 1)]})


def mc_question(number: int = 1, **overrides: Any) -> dict:
    data = {
        "type": "multiple_choice",
        "prompt": f"Which statement about topic {number} is correct?",
        "choices": [f"Right answer {number}", f"Swapped conditional {number}",
                    f"Forgotten term {number}", f"Sign error {number}"],
        "answer": f"Right answer {number}",
        "explanation": f"The first idea holds because of the definition (Slide 1). Number {number}.",
        "slide_numbers": [1],
        "difficulty": "medium",
    }
    data.update(overrides)
    return data


def tf_question(number: int = 1, **overrides: Any) -> dict:
    data = {
        "type": "true_false",
        "prompt": f"Statement {number}: demand usually falls when the price rises.",
        "answer": True,
        "explanation": f"This is the law of demand (Slide 2). Number {number}.",
        "slide_numbers": [2],
        "difficulty": "medium",
    }
    data.update(overrides)
    return data


def short_question(number: int = 1, **overrides: Any) -> dict:
    data = {
        "type": "short_answer",
        "prompt": f"In one sentence, what is scarcity ({number})?",
        "answer": "Scarcity means wants exceed the available resources.",
        "rubric": ["Mentions limited resources", "Mentions unlimited wants"],
        "explanation": "See the definition on the slide (Slide 1).",
        "slide_numbers": [1],
        "difficulty": "medium",
    }
    data.update(overrides)
    return data


def conceptual_question(number: int = 1, **overrides: Any) -> dict:
    data = {
        "type": "conceptual",
        "prompt": f"Explain why a price ceiling can cause a shortage ({number}).",
        "answer": "Below the equilibrium price, quantity demanded exceeds quantity supplied.",
        "rubric": "Compares quantity demanded and supplied; names the equilibrium price.",
        "explanation": "Compare both sides of the market (Slide 3).",
        "slide_numbers": [3],
        "difficulty": "medium",
    }
    data.update(overrides)
    return data


def computational_question(number: int = 1, **overrides: Any) -> dict:
    data = {
        "type": "computational",
        "prompt": (f"A test detects 95% of cases, 1% of patients are ill and 5% of healthy patients test "
                   f"positive. What is $P(D \\mid +)$ as a decimal to 3 significant figures? (variant {number})"),
        "answer": 0.161,
        "computation": "0.95*0.01 / (0.95*0.01 + 0.05*0.99)",
        "explanation": "Apply Bayes' theorem (Slide 2).",
        "slide_numbers": [2],
        "difficulty": "medium",
    }
    data.update(overrides)
    return data


BUILDERS = {
    "multiple_choice": mc_question, "true_false": tf_question, "short_answer": short_question,
    "computational": computational_question, "conceptual": conceptual_question,
}


def quiz_reply(questions: List[dict]) -> str:
    return json.dumps({"questions": questions})


class StudyBedrockRuntime(FakeBedrockRuntime):
    """The fake model of fakes.py, extended to answer flashcard and quiz prompts sensibly."""

    def __init__(self) -> None:
        super().__init__()
        self._serial = 0
        # Scripted outcomes (reply text or an exception) used only for flashcard / quiz prompts,
        # so a test can let slides and the study guide succeed and still control these calls.
        self.flashcard_replies: List[Any] = []
        self.quiz_replies: List[Any] = []

    @staticmethod
    def _system(request: dict) -> str:
        return request["system"][0]["text"]

    def converse(self, **request: Any) -> dict:
        if not self.script:
            system = self._system(request)
            queue = (self.flashcard_replies if system == study_prompts.FLASHCARDS_SYSTEM_PROMPT
                     else self.quiz_replies if system == study_prompts.QUIZ_SYSTEM_PROMPT else [])
            if queue:
                self.script.append(queue.pop(0))
        return super().converse(**request)

    def _default_reply(self, request: dict) -> str:
        prompt = self.prompt_text(request)
        slides = [int(n) for n in re.findall(r"### Slide (\d+):", prompt)]
        if self._system(request) == study_prompts.FLASHCARDS_SYSTEM_PROMPT:
            target = int(re.search(r"Write about (\d+) flashcards", prompt).group(1))
            return flashcards_reply(target, slides)
        if self._system(request) == study_prompts.QUIZ_SYSTEM_PROMPT:
            mix = re.search(r"Aim for this mix: ([^.]+)\.", prompt).group(1)
            questions = []
            for part in mix.split(", "):
                number, kind = part.split(" ")
                for _ in range(int(number)):
                    self._serial += 1
                    questions.append(BUILDERS[kind](self._serial, slide_numbers=slides[:1]))
            return quiz_reply(questions)
        return super()._default_reply(request)

    def flashcard_requests(self) -> List[dict]:
        return [r for r in self.requests if self._system(r) == study_prompts.FLASHCARDS_SYSTEM_PROMPT]

    def quiz_requests(self) -> List[dict]:
        return [r for r in self.requests if self._system(r) == study_prompts.QUIZ_SYSTEM_PROMPT]


# --- fixtures that replace the ones in conftest.py ----------------------------------------

@pytest.fixture
def bedrock_runtime() -> StudyBedrockRuntime:
    return StudyBedrockRuntime()


@pytest.fixture
def processor(cfg, storage, repo, bedrock, lambda_client) -> Processor:
    processor = Processor(cfg, storage, repo, bedrock,
                          LambdaInvoker(cfg.process_function_name, client=lambda_client))
    StudyJobs.attach(processor, StudySettings())
    return processor


@pytest.fixture
def api(cfg, storage, repo, auth, lambda_client) -> Api:
    api = Api(cfg, storage, repo, auth)
    api.invoker = LambdaInvoker(cfg.process_function_name, client=lambda_client)
    api.study_settings = StudySettings()
    return api


# --- helpers --------------------------------------------------------------------------------

def completed_lecture(pipeline: Any, client: Any, course_id: str, pages: Optional[List[str]] = None,
                      flashcards: bool = True, title: str = "Supply and demand") -> str:
    """Upload and process a small PDF. `flashcards=False` skips the cards made at the end of processing."""
    study = pipeline.processor.study
    before = study.settings
    study.settings = StudySettings(**{**before.__dict__, "flashcards_on_finalize": flashcards})
    try:
        lecture = pipeline.process(client, course_id, make_pdf(pages or ["text", "math", "text"]), title=title)
    finally:
        study.settings = before
    assert client.get(f"/lectures/{lecture['lecture_id']}")[1]["status"] == "completed"
    return lecture["lecture_id"]


def stored_quiz(s3: Any, client: Any, lecture_id: str, quiz_id: str) -> Dict[str, Any]:
    from studypartner.study.store import quiz_key

    return s3.json(quiz_key(client.user["user_id"], lecture_id, quiz_id))
