"""Test helpers for the AI tutor: a Bedrock fake whose embedding model works, and sample lectures.

Import the fixtures you need into a test module, for example:

    from tutor_fakes import api, bedrock_runtime, tutor  # noqa: F401

They replace the fixtures of the same name in conftest.py for that module, so
the pipeline, the API and the tutor all talk to the same fake Bedrock.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import re
from typing import Any, Dict, List, Optional

import pytest

from fakes import FakeBedrockRuntime
from studypartner import storage as keys
from studypartner.bedrock import BedrockClient
from studypartner.handlers.api import Api
from studypartner.invoker import LambdaInvoker
from studypartner.repo import empty_metrics
from studypartner.tutor import index as tutor_index
from studypartner.tutor.service import TutorService, tutor_model_config
from studypartner.util import new_id

_WORD_RE = re.compile(r"[a-z0-9]+")
_COMMON = frozenset("a an and are as at be by for from how in is it of on or that the this to what "
                    "which with does do can me my your you we i about slide slides".split())
_SOURCE_RE = re.compile(r"=== SOURCE \d+ \| lecture_id: (\S+) \| lecture: (.*?) \| slide: (\d+) ===")


def fake_embedding(text: str, dims: int = 512) -> List[float]:
    """A deterministic stand-in for Titan: a normalised bag of words, hashed into `dims` buckets.

    Texts that share words get a high cosine similarity, which is all the
    retrieval tests need.
    """
    vector = [0.0] * dims
    for word in _WORD_RE.findall(text.lower()):
        if word in _COMMON:
            continue
        word = word[:-1] if len(word) > 3 and word.endswith("s") else word
        bucket = int(hashlib.md5(word.encode("utf-8")).hexdigest(), 16) % dims
        vector[bucket] += 1.0
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / norm for value in vector]


def tutor_reply(answer: str, cited: Optional[List[Any]] = None, supported: Any = True) -> str:
    """What a well-behaved model returns for a tutor question."""
    return json.dumps({"answer": answer, "cited_slides": cited or [], "supported": supported})


class EmbeddingBedrockRuntime(FakeBedrockRuntime):
    """FakeBedrockRuntime with a working embedding model and sensible tutor answers."""

    def __init__(self, dims: int = 512) -> None:
        super().__init__()
        self.dims = dims
        self.embedding_requests: List[dict] = []
        # One entry per coming invoke_model call: an exception to raise, or None for "this one works".
        self.embedding_errors: List[Optional[BaseException]] = []
        self.embeddings_enabled = True
        self.report_token_count = True

    def invoke_model(self, **request: Any) -> dict:
        self.embedding_requests.append(request)
        error = self.embedding_errors.pop(0) if self.embedding_errors else None
        if error is not None:
            raise error
        if not self.embeddings_enabled:
            return super().invoke_model(**request)          # AccessDeniedException
        body = json.loads(request["body"])
        payload: Dict[str, Any] = {"embedding": fake_embedding(body["inputText"], body["dimensions"])}
        if self.report_token_count:
            payload["inputTextTokenCount"] = max(1, len(body["inputText"]) // 4)
        return {"body": io.BytesIO(json.dumps(payload).encode("utf-8")), "contentType": "application/json"}

    def embedded_texts(self) -> List[str]:
        return [json.loads(request["body"])["inputText"] for request in self.embedding_requests]

    def tutor_requests(self) -> List[dict]:
        return [r for r in self.requests if "The student's question:" in self.prompt_text(r)]

    @classmethod
    def sources_in(cls, request: dict) -> List[tuple]:
        """(lecture_id, slide_number) of every SOURCE block in a tutor prompt, in order."""
        return [(lecture_id, int(number))
                for lecture_id, _, number in _SOURCE_RE.findall(cls.prompt_text(request))]

    def _default_reply(self, request: dict) -> str:
        if "The student's question:" not in self.prompt_text(request):
            return super()._default_reply(request)
        sources = self.sources_in(request)
        if not sources:
            return tutor_reply("Your lecture materials don't cover this.", [], supported=False)
        lecture_id, number = sources[0]
        return tutor_reply(f"The slide explains the idea step by step [Slide {number}].",
                           [{"lecture_id": lecture_id, "slide_number": number}])


# --- fixtures ---------------------------------------------------------------------------

@pytest.fixture
def bedrock_runtime() -> EmbeddingBedrockRuntime:
    return EmbeddingBedrockRuntime()


def make_tutor(cfg, storage, repo, bedrock_runtime, lambda_client, clock=None) -> TutorService:
    bedrock = BedrockClient(tutor_model_config(cfg), repo, client=bedrock_runtime,
                            sleep=lambda seconds: None, jitter=lambda: 0.0)
    invoker = LambdaInvoker(cfg.process_function_name, client=lambda_client)
    return TutorService(cfg, storage, repo, bedrock, invoker, **({"clock": clock} if clock else {}))


@pytest.fixture
def tutor(cfg, storage, repo, bedrock_runtime, lambda_client) -> TutorService:
    return make_tutor(cfg, storage, repo, bedrock_runtime, lambda_client)


@pytest.fixture
def api(cfg, storage, repo, auth, tutor) -> Api:
    return Api(cfg, storage, repo, auth, tutor=tutor)


# --- sample lectures ----------------------------------------------------------------------

def make_slide(number: int, title: str, explanation: str, **fields: Any) -> dict:
    """A stored Slide (docs/API.md) with the given content."""
    slide = {
        "slide_number": number, "title": title, "processing_method": "text", "explanation": explanation,
        "definitions": [], "formulas": [], "worked_examples": [], "key_takeaways": [], "questions": [],
        "visual_description": "", "unreadable_notes": "",
    }
    slide.update(fields)
    return slide


def stochastic_slides() -> List[dict]:
    """A small lecture with clearly different topics per slide."""
    return [
        make_slide(1, "Stochastic Modeling", "Welcome to the course. Lecture by Prof. Example.",
                   slide_kind="title"),
        make_slide(2, "Markov chains",
                   "A Markov chain moves between states. The next state depends only on the current "
                   "state, which is called the memoryless Markov property.",
                   key_takeaways=["Transitions are described by a transition matrix."],
                   definitions=[{"term": "Transition matrix", "definition": "Row i holds the probabilities "
                                 "of moving from state i to every other state."}]),
        make_slide(3, "Stationary distributions",
                   "A stationary distribution does not change when the chain takes a step. It gives the "
                   "long-run proportion of time spent in each state.",
                   formulas=[{"latex": "\\pi P = \\pi", "meaning": "the stationary distribution is "
                              "unchanged by one step of the chain", "variables": []}],
                   key_takeaways=["Solve pi P = pi together with the entries summing to one."]),
        make_slide(4, "Poisson processes",
                   "A Poisson process counts random arrivals over time. Interarrival times are "
                   "exponential with rate lambda.",
                   processing_method="multimodal",
                   visual_description="A graph of arrival counts rising in steps over time.",
                   key_takeaways=["Arrivals in disjoint intervals are independent."]),
        make_slide(5, "Queueing theory",
                   "An M/M/1 queue has Poisson arrivals and exponential service at a single server. "
                   "The utilisation is the arrival rate divided by the service rate.",
                   key_takeaways=["The queue is stable only when utilisation is below one."]),
    ]


def add_lecture(repo, storage, user_id: str, course_id: str, title: str, slides: List[dict], *,
                status: str = "completed", created_at: str = "2026-01-01T00:00:00.000Z",
                lecture_id: Optional[str] = None, **fields: Any) -> str:
    """Store a lecture and its slide explanations directly (no processing run)."""
    lecture_id = lecture_id or new_id()
    lecture = {
        "user_id": user_id, "lecture_id": lecture_id, "course_id": course_id, "title": title,
        "original_filename": "slides.pdf", "status": status, "processing_mode": "text",
        "slide_count": len(slides), "processed_slides": len(slides), "error_message": None,
        "created_at": created_at, "updated_at": created_at, "completed_at": created_at,
        "metrics": empty_metrics("model-x"), "attempts": {}, "lease": None,
    }
    lecture.update(fields)
    repo.put_lecture(lecture)
    for slide in slides:
        storage.put_json(keys.slide_key(user_id, lecture_id, slide["slide_number"]), slide)
    return lecture_id


def build_index(tutor: TutorService, user_id: str, lecture_id: str) -> dict:
    """Build a lecture's search index the way the processing function does."""
    return tutor_index.build_index(tutor.storage, tutor.repo, tutor.bedrock, tutor.cfg, user_id, lecture_id)
