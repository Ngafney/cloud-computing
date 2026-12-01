"""In-memory stand-ins for the AWS clients, used only by the tests.

They copy the parts of the real behaviour the app relies on: S3 ETags with
If-Match / If-None-Match, list pagination, the Bedrock Converse response
shape, and Lambda asynchronous invokes. No network, no AWS account.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
from typing import Any, Callable, Dict, List, Optional

from botocore.exceptions import ClientError


def client_error(code: str, status: int, operation: str = "Operation", message: str = "") -> ClientError:
    return ClientError(
        {"Error": {"Code": code, "Message": message or code},
         "ResponseMetadata": {"HTTPStatusCode": status}},
        operation,
    )


class FakeS3Client:
    """A dict-backed S3 with conditional writes."""

    def __init__(self, page_size: int = 1000):
        self.objects: Dict[str, Dict[str, Any]] = {}
        self.page_size = page_size
        self.calls: List[str] = []
        self.presigned_posts: List[dict] = []
        self.presigned_urls: List[dict] = []
        self.upload_url: Optional[str] = None       # where presigned POSTs should point (tests with a local server)
        # Optional hook called at the start of every put_object(Key): lets a test
        # simulate "someone else wrote in between".
        self.before_put: Optional[Callable[[str], None]] = None

    # -- helpers --
    @staticmethod
    def _etag(data: bytes) -> str:
        return '"' + hashlib.md5(data).hexdigest() + '"'

    def keys(self, prefix: str = "") -> List[str]:
        return sorted(key for key in self.objects if key.startswith(prefix))

    def json(self, key: str) -> Any:
        return json.loads(self.objects[key]["Body"].decode("utf-8"))

    # -- object API --
    def put_object(self, Bucket: str, Key: str, Body: Any = b"", ContentType: str = "binary/octet-stream",
                   IfNoneMatch: Optional[str] = None, IfMatch: Optional[str] = None, **_: Any) -> dict:
        self.calls.append("put_object")
        if self.before_put is not None:
            hook, self.before_put = self.before_put, None
            hook(Key)
        data = Body.encode("utf-8") if isinstance(Body, str) else bytes(Body)
        current = self.objects.get(Key)
        if IfNoneMatch == "*" and current is not None:
            raise client_error("PreconditionFailed", 412, "PutObject")
        if IfMatch is not None:
            if current is None:
                raise client_error("NoSuchKey", 404, "PutObject")
            if current["ETag"] != IfMatch:
                raise client_error("PreconditionFailed", 412, "PutObject")
        etag = self._etag(data)
        self.objects[Key] = {"Body": data, "ETag": etag, "ContentType": ContentType}
        return {"ETag": etag}

    def get_object(self, Bucket: str, Key: str, **_: Any) -> dict:
        self.calls.append("get_object")
        current = self.objects.get(Key)
        if current is None:
            raise client_error("NoSuchKey", 404, "GetObject")
        return {"Body": io.BytesIO(current["Body"]), "ETag": current["ETag"],
                "ContentLength": len(current["Body"]), "ContentType": current["ContentType"]}

    def head_object(self, Bucket: str, Key: str, **_: Any) -> dict:
        self.calls.append("head_object")
        current = self.objects.get(Key)
        if current is None:
            raise client_error("404", 404, "HeadObject", "Not Found")
        return {"ContentLength": len(current["Body"]), "ETag": current["ETag"]}

    def delete_object(self, Bucket: str, Key: str, **_: Any) -> dict:
        self.calls.append("delete_object")
        self.objects.pop(Key, None)
        return {}

    def delete_objects(self, Bucket: str, Delete: dict, **_: Any) -> dict:
        self.calls.append("delete_objects")
        assert len(Delete["Objects"]) <= 1000
        for item in Delete["Objects"]:
            self.objects.pop(item["Key"], None)
        return {}

    def copy_object(self, Bucket: str, Key: str, CopySource: dict, **_: Any) -> dict:
        self.calls.append("copy_object")
        source = self.objects.get(CopySource["Key"])
        if source is None:
            raise client_error("NoSuchKey", 404, "CopyObject")
        self.objects[Key] = dict(source)
        return {}

    def list_objects_v2(self, Bucket: str, Prefix: str = "", Delimiter: Optional[str] = None,
                        ContinuationToken: Optional[str] = None, **_: Any) -> dict:
        self.calls.append("list_objects_v2")
        entries: List[tuple] = []
        seen_prefixes = set()
        for key in self.keys(Prefix):
            rest = key[len(Prefix):]
            if Delimiter and Delimiter in rest:
                common = Prefix + rest.split(Delimiter, 1)[0] + Delimiter
                if common not in seen_prefixes:
                    seen_prefixes.add(common)
                    entries.append(("prefix", common))
            else:
                entries.append(("key", key))
        start = int(ContinuationToken) if ContinuationToken else 0
        page = entries[start:start + self.page_size]
        truncated = start + self.page_size < len(entries)
        response: Dict[str, Any] = {
            "Contents": [{"Key": value, "Size": len(self.objects[value]["Body"])}
                         for kind, value in page if kind == "key"],
            "CommonPrefixes": [{"Prefix": value} for kind, value in page if kind == "prefix"],
            "IsTruncated": truncated,
        }
        if truncated:
            response["NextContinuationToken"] = str(start + self.page_size)
        return response

    # -- presigning (recorded so tests can inspect the arguments) --
    def generate_presigned_post(self, Bucket: str, Key: str, Fields: dict, Conditions: list,
                                ExpiresIn: int) -> dict:
        self.presigned_posts.append({"Bucket": Bucket, "Key": Key, "Fields": dict(Fields),
                                     "Conditions": list(Conditions), "ExpiresIn": ExpiresIn})
        url = self.upload_url or f"https://{Bucket}.s3.test/"
        return {"url": url, "fields": {**Fields, "key": Key, "policy": "fake"}}

    def generate_presigned_url(self, operation: str, Params: dict, ExpiresIn: int) -> str:
        self.presigned_urls.append({"operation": operation, "Params": dict(Params), "ExpiresIn": ExpiresIn})
        return f"https://{Params['Bucket']}.s3.test/{Params['Key']}?signed=1&expires={ExpiresIn}"


def slide_reply(number: int, **overrides: Any) -> str:
    """What a well-behaved model returns for one slide."""
    data = {
        "title": f"Topic {number}",
        "explanation": f"This slide introduces topic {number} and why it matters. (Slide {number}) "
                       "**Supplemental:** an everyday analogy helps to remember it.",
        "definitions": [{"term": f"term {number}", "definition": "what the term means"}],
        "formulas": [{"latex": "E = mc^2", "meaning": "energy and mass are equivalent",
                      "variables": [{"symbol": "E", "meaning": "energy"}]}],
        "worked_examples": [{"title": "Example", "problem": "Compute E.", "steps": ["Multiply."],
                             "answer": "E", "source": "supplemental"}],
        "key_takeaways": ["Remember the main idea."],
        "questions": ["What does the formula say?"],
        "visual_description": "",
        "unreadable_notes": "",
    }
    data.update(overrides)
    return json.dumps(data)


GUIDE_REPLY = (
    "# Study Guide: Test lecture\n\n## Lecture overview\nThe lecture covers several topics (Slides 1-3).\n\n"
    "## Major topics and concepts\n### Topic one\nA detailed explanation of the first idea (Slide 1).\n\n"
    "## Key definitions\n- **term 1**: what the term means (Slide 1)\n\n"
    "## Formulas and what the variables mean\n$$E = mc^2$$ where $E$ is energy (Slide 2).\n\n"
    "## Worked examples\n**Supplemental:** compute $E$ for a small mass.\n\n"
    "## Common mistakes and misconceptions\n**Supplemental:** forgetting to square $c$.\n\n"
    "## How the ideas connect\nThe topics build on each other (Slides 1-3).\n\n"
    "## Exam preparation takeaways\n- Know the formula (Slide 2).\n"
)


class FakeBedrockRuntime:
    """Answers `converse` like Amazon Bedrock would, with scripted replies or errors."""

    def __init__(self) -> None:
        self.requests: List[dict] = []
        # One scripted outcome per call, in order: an exception to raise, reply text,
        # or a full response dict. When the script is empty a sensible reply is made up.
        # `errors` and `replies` are the same list under two readable names.
        self.script: List[Any] = []
        self.errors = self.replies = self.script
        self.input_tokens = 1000
        self.output_tokens = 500

    def converse(self, **request: Any) -> dict:
        self.requests.append(request)
        reply = self.script.pop(0) if self.script else self._default_reply(request)
        if isinstance(reply, BaseException):
            raise reply
        if isinstance(reply, dict):
            return reply
        return {
            "output": {"message": {"role": "assistant", "content": [{"text": reply}]}},
            "stopReason": "end_turn",
            "usage": {"inputTokens": self.input_tokens, "outputTokens": self.output_tokens,
                      "totalTokens": self.input_tokens + self.output_tokens},
            "metrics": {"latencyMs": 1234},
        }

    @staticmethod
    def prompt_text(request: dict) -> str:
        return "".join(block.get("text", "") for block in request["messages"][0]["content"])

    @staticmethod
    def has_image(request: dict) -> bool:
        return any("image" in block for block in request["messages"][0]["content"])

    def _default_reply(self, request: dict) -> str:
        match = re.search(r"This is slide (\d+) of (\d+)", self.prompt_text(request))
        return slide_reply(int(match.group(1))) if match else GUIDE_REPLY

    def slide_requests(self) -> List[dict]:
        return [r for r in self.requests if "This is slide" in self.prompt_text(r)]

    def guide_requests(self) -> List[dict]:
        return [r for r in self.requests if "This is slide" not in self.prompt_text(r)]

    def invoke_model(self, **request: Any) -> dict:
        """Embeddings (InvokeModel). This fake answers like an account where the embedding model
        is not enabled, so the pipeline tests keep their exact token and cost numbers; the
        tutor tests use `tutor_fakes.EmbeddingBedrockRuntime`, which really returns vectors."""
        raise client_error("AccessDeniedException", 403, "InvokeModel")


class FakeLambdaClient:
    """Records asynchronous invokes instead of running them."""

    def __init__(self) -> None:
        self.pending: List[dict] = []
        self.sent: List[dict] = []
        self.fail_next: List[BaseException] = []

    def invoke(self, FunctionName: str, InvocationType: str, Payload: bytes) -> dict:
        if self.fail_next:
            raise self.fail_next.pop(0)
        assert InvocationType == "Event"
        message = json.loads(Payload)
        self.pending.append(message)
        self.sent.append(message)
        return {"StatusCode": 202}


class FakeContext:
    """The Lambda context object: a request id and the time left."""

    _counter = 0

    def __init__(self, remaining_ms: Any = 300_000, request_id: Optional[str] = None):
        FakeContext._counter += 1
        self.aws_request_id = request_id or f"request-{FakeContext._counter}"
        # an int, or a list of values returned by successive calls (the last one repeats)
        self._remaining = list(remaining_ms) if isinstance(remaining_ms, (list, tuple)) else [remaining_ms]

    def get_remaining_time_in_millis(self) -> int:
        return self._remaining.pop(0) if len(self._remaining) > 1 else self._remaining[0]


def s3_event(key: str, bucket: str = "test-bucket", event_name: str = "ObjectCreated:Post") -> dict:
    return {"Records": [{
        "eventSource": "aws:s3", "eventName": event_name,
        "s3": {"bucket": {"name": bucket}, "object": {"key": key, "size": 1234}},
    }]}


def http_event(method: str, path: str, body: Any = None, token: Optional[str] = None,
               headers: Optional[dict] = None) -> dict:
    """A Lambda Function URL (payload format 2.0) request."""
    all_headers = {"content-type": "application/json"}
    if token:
        all_headers["authorization"] = f"Bearer {token}"
    all_headers.update(headers or {})
    event = {
        "version": "2.0", "rawPath": path, "headers": all_headers,
        "requestContext": {"http": {"method": method, "path": path}},
        "isBase64Encoded": False,
    }
    if body is not None:
        event["body"] = body if isinstance(body, str) else json.dumps(body)
    return event
