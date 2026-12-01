"""Shared fixtures: the real application code wired to in-memory AWS fakes."""
from __future__ import annotations

import json
from typing import Any, Callable, List, Optional

import pymupdf
import pytest

from fakes import FakeBedrockRuntime, FakeContext, FakeLambdaClient, FakeS3Client, http_event, s3_event
from studypartner import auth as auth_module
from studypartner import storage as keys
from studypartner.auth import AuthService
from studypartner.bedrock import BedrockClient
from studypartner.config import Config
from studypartner.handlers.api import Api
from studypartner.handlers.process import Processor
from studypartner.invoker import LambdaInvoker
from studypartner.repo import S3Repo
from studypartner.storage import S3Storage
from studypartner.util import new_id, now_iso

PASSWORD = "correct horse battery"


class Clock:
    """A clock the tests can move forward."""

    def __init__(self, start: float = 1_800_000_000.0):
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def cfg() -> Config:
    return Config(data_bucket="test-bucket", process_function_name="test-process")


@pytest.fixture
def s3() -> FakeS3Client:
    return FakeS3Client()


@pytest.fixture
def storage(s3: FakeS3Client, cfg: Config) -> S3Storage:
    return S3Storage(cfg.data_bucket, cfg.region, client=s3)


@pytest.fixture
def repo(storage: S3Storage) -> S3Repo:
    return S3Repo(storage, sleep=lambda seconds: None)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def auth(repo: S3Repo, cfg: Config, clock: Clock) -> AuthService:
    return AuthService(repo, cfg, clock=clock)


@pytest.fixture
def lambda_client() -> FakeLambdaClient:
    return FakeLambdaClient()


@pytest.fixture
def api(cfg: Config, storage: S3Storage, repo: S3Repo, auth: AuthService,
        lambda_client: FakeLambdaClient) -> Api:
    # The API uses the real wall clock for "is this lecture stuck?" checks.
    api = Api(cfg, storage, repo, auth)
    # The API may start a waiting lecture itself (the queue's safety net): never the real Lambda.
    api.invoker = LambdaInvoker(cfg.process_function_name, client=lambda_client)
    return api


@pytest.fixture
def bedrock_runtime() -> FakeBedrockRuntime:
    return FakeBedrockRuntime()


@pytest.fixture
def bedrock(cfg: Config, repo: S3Repo, bedrock_runtime: FakeBedrockRuntime) -> BedrockClient:
    return BedrockClient(cfg, repo, client=bedrock_runtime, sleep=lambda seconds: None, jitter=lambda: 0.0)


@pytest.fixture
def processor(cfg: Config, storage: S3Storage, repo: S3Repo, bedrock: BedrockClient,
              lambda_client: FakeLambdaClient) -> Processor:
    invoker = LambdaInvoker(cfg.process_function_name, client=lambda_client)
    return Processor(cfg, storage, repo, bedrock, invoker)


# --- helpers -----------------------------------------------------------------

def add_user(repo: S3Repo, email: str, password: str = PASSWORD) -> dict:
    """Create a sign-in profile quickly (few hash rounds; verification reads the count from the hash)."""
    user = {"user_id": new_id(), "email": email,
            "password_hash": auth_module.hash_password(password, iterations=1000),
            "created_at": now_iso()}
    assert repo.create_user(user)
    return user


@pytest.fixture
def make_user(repo: S3Repo) -> Callable[..., dict]:
    return lambda email, password=PASSWORD: add_user(repo, email, password)


class Client:
    """Calls the API handler like a signed-in browser would."""

    def __init__(self, api: Api, token: Optional[str], user: Optional[dict] = None):
        self.api, self.token, self.user = api, token, user

    def call(self, method: str, path: str, body: Any = None) -> tuple:
        response = self.api.handle(http_event(method, path, body, token=self.token))
        payload = response.get("body") or ""
        is_json = response.get("headers", {}).get("content-type", "").startswith("application/json")
        return response["statusCode"], (json.loads(payload) if payload and is_json else payload)

    def get(self, path: str) -> tuple:
        return self.call("GET", path)

    def post(self, path: str, body: Any = None) -> tuple:
        return self.call("POST", path, body)

    def patch(self, path: str, body: Any = None) -> tuple:
        return self.call("PATCH", path, body)

    def delete(self, path: str) -> tuple:
        return self.call("DELETE", path)


@pytest.fixture
def sign_in(api: Api, repo: S3Repo) -> Callable[..., Client]:
    def _sign_in(email: str = "alice@example.com") -> Client:
        user = repo.get_user(email) or add_user(repo, email)
        response = api.handle(http_event("POST", "/auth/login", {"email": email, "password": PASSWORD}))
        assert response["statusCode"] == 200, response
        return Client(api, json.loads(response["body"])["token"], user)

    return _sign_in


@pytest.fixture
def anonymous(api: Api) -> Client:
    return Client(api, None)


def make_pdf(pages: List[str]) -> bytes:
    """Build a small PDF. Each entry is a page kind: 'text', 'math', 'image' or 'blank'."""
    document = pymupdf.open()
    for index, kind in enumerate(pages, start=1):
        page = document.new_page(width=960, height=540)
        if kind == "blank":
            continue
        if kind == "image":
            pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 200, 120), False)
            pixmap.set_rect(pixmap.irect, (200, 30, 30))
            page.insert_image(pymupdf.Rect(100, 100, 700, 460), pixmap=pixmap)
            continue
        page.insert_text((60, 80), f"Topic {index}: supply and demand", fontsize=28)
        page.insert_text(
            (60, 140),
            "- Markets match buyers and sellers\n- Prices carry information about scarcity\n"
            "- Demand usually falls when the price rises",
            fontsize=18,
        )
        if kind == "math":
            for bar in range(20):  # a bar chart made of vector lines
                page.draw_line((100 + bar * 30, 500), (100 + bar * 30, 480 - (bar % 7) * 20), width=2)
            page.draw_rect(pymupdf.Rect(90, 300, 720, 510))
            page.insert_htmlbox(
                pymupdf.Rect(60, 220, 900, 290),
                "<p>f(x) = (1/σ√(2π)) e^(−(x−μ)²/2σ²), ∑ p_i = 1, ∫ f(x) dx = 1, α ≤ β</p>",
            )
    data = document.tobytes()
    document.close()
    return data


@pytest.fixture
def pdf_factory() -> Callable[[List[str]], bytes]:
    return make_pdf


class Pipeline:
    """Uploads PDFs and runs the processing chain the way S3 and Lambda would."""

    def __init__(self, processor: Processor, lambda_client: FakeLambdaClient, storage: S3Storage,
                 s3: FakeS3Client):
        self.processor, self.lambda_client, self.storage, self.s3 = processor, lambda_client, storage, s3
        self.invocations: List[dict] = []

    def upload(self, client: Client, course_id: str, pdf_bytes: bytes, title: str = "Lecture",
               mode: Optional[str] = None) -> dict:
        body = {"course_id": course_id, "title": title, "filename": "slides.pdf",
                "file_size": len(pdf_bytes)}
        if mode:
            body["processing_mode"] = mode
        status, payload = client.post("/lectures/upload", body)
        assert status == 201, payload
        lecture = payload["lecture"]
        self.storage.put(keys.pdf_key(client.user["user_id"], lecture["lecture_id"]), pdf_bytes,
                         "application/pdf")
        return lecture

    def start(self, client: Client, lecture_id: str, context: Optional[FakeContext] = None) -> dict:
        key = keys.pdf_key(client.user["user_id"], lecture_id)
        return self.processor.handle(s3_event(key), context or FakeContext())

    def step(self, context: Optional[FakeContext] = None) -> dict:
        """Deliver the oldest pending asynchronous invocation."""
        message = self.lambda_client.pending.pop(0)
        self.invocations.append(message)
        self.processor.handle(message, context or FakeContext())
        return message

    def drain(self, limit: int = 100) -> List[dict]:
        delivered = []
        while self.lambda_client.pending:
            assert len(delivered) < limit, "processing chain did not finish"
            delivered.append(self.step())
        return delivered

    def process(self, client: Client, course_id: str, pdf_bytes: bytes, **kwargs: Any) -> dict:
        lecture = self.upload(client, course_id, pdf_bytes, **kwargs)
        self.start(client, lecture["lecture_id"])
        self.drain()
        return lecture


@pytest.fixture
def pipeline(processor: Processor, lambda_client: FakeLambdaClient, storage: S3Storage,
             s3: FakeS3Client) -> Pipeline:
    return Pipeline(processor, lambda_client, storage, s3)


@pytest.fixture
def course(sign_in: Callable[..., Client]) -> tuple:
    """A signed-in user with one course: (client, course_id)."""
    client = sign_in()
    status, payload = client.post("/courses", {"name": "Stochastic Modeling"})
    assert status == 201
    return client, payload["course_id"]
