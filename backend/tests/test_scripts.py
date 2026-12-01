"""The owner's command-line scripts, run completely offline.

AWS is replaced by the same fakes as everywhere else, and try_pipeline.py talks
to a small local HTTP server that wraps the real API handler.
"""
import importlib.util
import os
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from conftest import PASSWORD, add_user, make_pdf
from fakes import FakeBedrockRuntime, FakeContext, client_error, s3_event
from studypartner import auth

SCRIPTS = Path(os.path.abspath(__file__)).parents[2] / "scripts"


def load_script(name):
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    spec = importlib.util.spec_from_file_location(f"studypartner_script_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeSession:
    def __init__(self, **clients):
        self.clients = clients
        self.requested = []

    def client(self, name, **kwargs):
        self.requested.append(name)
        return self.clients[name]


def run(module, monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", [module.__name__ + ".py", *argv])
    return module.main()


# --- bedrock_smoke_test.py ----------------------------------------------------------------

@pytest.fixture
def smoke(monkeypatch):
    module = load_script("bedrock_smoke_test")
    runtime = FakeBedrockRuntime()
    session = FakeSession(**{"bedrock-runtime": runtime})
    used = {}

    def make_session(profile, region):
        used.update(profile=profile, region=region)
        return session

    monkeypatch.setattr(module._common, "make_session", make_session)
    return module, runtime, used


@pytest.fixture
def deck(tmp_path):
    path = tmp_path / "deck.pdf"
    path.write_bytes(make_pdf(["text", "math"]))
    return path


def test_smoke_test_explains_one_slide_and_reports_cost(smoke, deck, monkeypatch, capsys, tmp_path):
    module, runtime, used = smoke
    image_path = tmp_path / "slide.jpg"
    assert run(module, monkeypatch, str(deck), "--page", "2", "--save-image", str(image_path),
               "--profile", "studypartner") == 0
    out = capsys.readouterr().out
    assert "TITLE: Topic 2" in out and "This slide introduces topic 2" in out
    assert "Input tokens   : 1000" in out and "Output tokens  : 500" in out
    assert "Estimated cost : $0.000180" in out and "Latency" in out
    assert "vector drawings" in out                                    # the hybrid-mode verdict is shown
    assert used == {"profile": "studypartner", "region": "us-east-1"}
    (request,) = runtime.requests
    assert request["modelId"] == "us.amazon.nova-lite-v1:0" and FakeBedrockRuntime.has_image(request)
    assert "This is slide 2 of 2." in FakeBedrockRuntime.prompt_text(request)
    assert image_path.read_bytes()[:3] == b"\xff\xd8\xff"


def test_smoke_test_text_mode_and_model_override(smoke, deck, monkeypatch, capsys):
    module, runtime, _ = smoke
    assert run(module, monkeypatch, str(deck), "--mode", "text", "--model-id", "amazon.nova-lite-v1:0",
               "--max-tokens", "300") == 0
    (request,) = runtime.requests
    assert request["modelId"] == "amazon.nova-lite-v1:0" and not FakeBedrockRuntime.has_image(request)
    assert request["inferenceConfig"]["maxTokens"] == 300
    assert "amazon.nova-lite-v1:0" in capsys.readouterr().out


@pytest.mark.parametrize("error,expected", [
    (client_error("AccessDeniedException", 403, "Converse", "not authorized"), "--model-id amazon.nova-lite-v1:0"),
    (client_error("ResourceNotFoundException", 404, "Converse"), "does not know the model"),
    (client_error("ValidationException", 400, "Converse", "on-demand throughput isn't supported"),
     "--model-id us.amazon.nova-lite-v1:0"),
    (client_error("ExpiredTokenException", 403, "Converse"), "AWS Details"),
    (client_error("UnrecognizedClientException", 403, "Converse"), "AWS Details"),
    (client_error("ThrottlingException", 429, "Converse"), "throttling"),
])
def test_smoke_test_gives_a_helpful_hint_for_common_failures(smoke, deck, monkeypatch, capsys, error, expected):
    module, runtime, _ = smoke
    runtime.script += [error] * 5
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    with pytest.raises(SystemExit) as exit_info:
        run(module, monkeypatch, str(deck))
    assert exit_info.value.code == 1
    assert expected in capsys.readouterr().err


def test_smoke_test_checks_its_arguments(smoke, deck, monkeypatch, capsys, tmp_path):
    module, runtime, _ = smoke
    for argv, expected in (([str(tmp_path / "missing.pdf")], "File not found"),
                           ([str(deck), "--page", "9"], "between 1 and 2")):
        with pytest.raises(SystemExit):
            run(module, monkeypatch, *argv)
        assert expected in capsys.readouterr().err
    not_pdf = tmp_path / "notes.pdf"
    not_pdf.write_text("hello")
    with pytest.raises(SystemExit):
        run(module, monkeypatch, str(not_pdf))
    assert "doesn't look like a PDF" in capsys.readouterr().err
    assert runtime.requests == []                                      # nothing was sent to AWS


def test_smoke_test_reports_an_unusable_reply(smoke, deck, monkeypatch, capsys):
    module, runtime, _ = smoke
    runtime.script.append("I would rather write prose.")
    assert run(module, monkeypatch, str(deck)) == 2
    assert "not with usable JSON" in capsys.readouterr().out


# --- create_user.py -----------------------------------------------------------------------

@pytest.fixture
def create_user(monkeypatch, s3):
    module = load_script("create_user")
    monkeypatch.setattr(module._common, "make_session", lambda profile, region: FakeSession(s3=s3))
    answers = []
    monkeypatch.setattr(module.getpass, "getpass", lambda prompt="": answers.pop(0))
    return module, answers


def test_create_user_stores_only_a_hash(create_user, monkeypatch, s3, capsys):
    module, answers = create_user
    answers += ["a long password", "a long password"]
    assert run(module, monkeypatch, "--email", "Student@Example.com", "--bucket", "test-bucket") == 0
    record = s3.json("db/users/student@example.com.json")
    assert set(record) == {"user_id", "email", "password_hash", "created_at"}
    assert record["email"] == "student@example.com"
    assert record["password_hash"].startswith("pbkdf2_sha256$310000$")
    assert auth.verify_password("a long password", record["password_hash"])
    assert "a long password" not in str(s3.objects) and "a long password" not in capsys.readouterr().out


def test_create_user_never_overwrites_unless_reset(create_user, monkeypatch, s3, capsys):
    module, answers = create_user
    answers += ["first password!", "first password!"]
    run(module, monkeypatch, "--email", "student@example.com", "--bucket", "test-bucket")
    original = s3.json("db/users/student@example.com.json")

    with pytest.raises(SystemExit):
        run(module, monkeypatch, "--email", "student@example.com", "--bucket", "test-bucket")
    assert "already exists" in capsys.readouterr().err
    assert s3.json("db/users/student@example.com.json") == original

    s3.put_object(Bucket="test-bucket", Key="db/loginfail/student@example.com.json", Body=b'{"failed": 10}')
    answers += ["second password", "second password"]
    assert run(module, monkeypatch, "--email", "student@example.com", "--bucket", "test-bucket", "--reset") == 0
    updated = s3.json("db/users/student@example.com.json")
    assert updated["user_id"] == original["user_id"] and updated["created_at"] == original["created_at"]
    assert auth.verify_password("second password", updated["password_hash"])
    assert not auth.verify_password("first password!", updated["password_hash"])
    assert "db/loginfail/student@example.com.json" not in s3.objects   # the lockout is lifted too


@pytest.mark.parametrize("answers,expected", [
    (["short"], "at least 10 characters"),
    (["a long password", "a different one"], "not the same"),
])
def test_create_user_rejects_bad_passwords(create_user, monkeypatch, s3, capsys, answers, expected):
    module, queue = create_user
    queue += answers
    with pytest.raises(SystemExit):
        run(module, monkeypatch, "--email", "student@example.com", "--bucket", "test-bucket")
    assert expected in capsys.readouterr().err and s3.keys("db/users/") == []


def test_create_user_rejects_a_bad_email(create_user, monkeypatch, capsys):
    module, _ = create_user
    with pytest.raises(SystemExit):
        run(module, monkeypatch, "--email", "not-an-email", "--bucket", "test-bucket")
    assert "does not look like an e-mail" in capsys.readouterr().err


def test_expired_lab_credentials_get_a_clear_hint(create_user, monkeypatch, s3, capsys):
    module, _ = create_user

    def expired(**kwargs):
        raise client_error("ExpiredToken", 400, "GetObject")

    s3.get_object = expired
    with pytest.raises(SystemExit):
        run(module, monkeypatch, "--email", "student@example.com", "--bucket", "test-bucket")
    assert "AWS Details" in capsys.readouterr().err


# --- try_pipeline.py against a local server --------------------------------------------------

def parse_multipart(content_type, body):
    boundary = content_type.split("boundary=")[1].strip('"').encode()
    parts = []
    for part in body.split(b"--" + boundary)[1:-1]:
        part = part[2:] if part.startswith(b"\r\n") else part       # exactly one CRLF on each side,
        part = part[:-2] if part.endswith(b"\r\n") else part         # so binary content stays intact
        head, _, data = part.partition(b"\r\n\r\n")
        parts.append((re.search(rb'name="([^"]*)"', head).group(1).decode(), data))
    return parts


@pytest.fixture
def local_stack(api, processor, lambda_client, storage, s3):
    """Serve the real API handler over HTTP and act as S3 for the presigned upload."""
    uploads = []

    class Handler(BaseHTTPRequestHandler):
        def _serve(self):
            body = self.rfile.read(int(self.headers.get("content-length") or 0))
            if self.path == "/s3-upload":
                parts = parse_multipart(self.headers["content-type"], body)
                fields = {name: value.decode("utf-8") for name, value in parts[:-1]}
                uploads.append({"order": [name for name, _ in parts], "fields": fields})
                if parts[-1][0] != "file" or fields.get("Content-Type") != "application/pdf":
                    self.send_response(403)
                    self.end_headers()
                    return
                storage.put(fields["key"], parts[-1][1], "application/pdf")
                processor.handle(s3_event(fields["key"]), FakeContext())           # the S3 trigger
                while lambda_client.pending:                                       # the async invocations
                    processor.handle(lambda_client.pending.pop(0), FakeContext())
                self.send_response(204)
                self.end_headers()
                return
            event = {"rawPath": self.path, "isBase64Encoded": False,
                     "headers": {name.lower(): value for name, value in self.headers.items()},
                     "requestContext": {"http": {"method": self.command, "path": self.path}}}
            if body:
                event["body"] = body.decode("utf-8")
            response = api.handle(event)
            payload = (response.get("body") or "").encode("utf-8")
            self.send_response(response["statusCode"])
            for name, value in response.get("headers", {}).items():
                self.send_header(name, value)
            self.send_header("content-length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        do_GET = do_POST = do_PATCH = do_DELETE = _serve

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_address[1]}"
    s3.upload_url = base_url + "/s3-upload"
    yield base_url + "/", uploads                 # Function URLs end with a slash
    server.shutdown()
    server.server_close()


@pytest.fixture
def try_pipeline(monkeypatch):
    module = load_script("try_pipeline")
    monkeypatch.setattr(module.getpass, "getpass", lambda prompt="": PASSWORD)
    monkeypatch.setattr(module.time, "sleep", lambda seconds: None)
    return module


@pytest.mark.parametrize("with_requests", [True, False])
def test_try_pipeline_end_to_end(try_pipeline, local_stack, repo, s3, monkeypatch, capsys, tmp_path, with_requests):
    base_url, uploads = local_stack
    if not with_requests:
        monkeypatch.setitem(sys.modules, "requests", None)            # force the standard-library upload
    add_user(repo, "alice@example.com")
    pdf_bytes = make_pdf(["text", "math", "text"])
    path = tmp_path / "five slides.pdf"
    path.write_bytes(pdf_bytes)

    code = run(try_pipeline, monkeypatch, str(path), "--email", "alice@example.com", "--api-url", base_url,
               "--mode", "hybrid")
    out = capsys.readouterr().out
    assert code == 0, out
    assert "Signed in as alice@example.com" in out
    assert re.search(r"completed\s+3/3 slides", out)
    assert "SLIDE 1 (text): Topic 1" in out and "STUDY GUIDE (first 40 lines" in out
    assert "# Study Guide:" in out
    assert re.search(r"model_invocations\s+4", out) and re.search(r"multimodal_slides\s+1", out)
    assert "estimated_cost_usd" in out and PASSWORD not in out

    (upload,) = uploads
    assert upload["order"][-1] == "file" and upload["fields"]["Content-Type"] == "application/pdf"
    assert s3.objects[upload["fields"]["key"]]["Body"] == pdf_bytes   # the file arrived intact
    assert len(s3.keys("users/")) > 5                                 # kept for the website by default


def test_try_pipeline_cleanup_and_failures(try_pipeline, local_stack, repo, s3, monkeypatch, capsys, tmp_path):
    base_url, _ = local_stack
    add_user(repo, "alice@example.com")
    path = tmp_path / "deck.pdf"
    path.write_bytes(make_pdf(["text"]))
    assert run(try_pipeline, monkeypatch, str(path), "--email", "alice@example.com", "--api-url", base_url,
               "--cleanup") == 0
    assert "Test course and lecture deleted." in capsys.readouterr().out
    assert s3.keys("users/") == []

    # A PDF the pipeline rejects: the script reports the failure and exits with 1.
    too_long = tmp_path / "long.pdf"
    too_long.write_bytes(make_pdf(["blank"] * 51))
    assert run(try_pipeline, monkeypatch, str(too_long), "--email", "alice@example.com", "--api-url", base_url) == 1
    assert "Processing FAILED" in capsys.readouterr().out

    # Wrong password: a readable error, not a stack trace.
    monkeypatch.setattr(try_pipeline.getpass, "getpass", lambda prompt="": "wrong password")
    with pytest.raises(SystemExit):
        run(try_pipeline, monkeypatch, str(path), "--email", "alice@example.com", "--api-url", base_url)
    assert "invalid_credentials: Invalid email or password." in capsys.readouterr().err


def test_multipart_body_puts_the_file_last(try_pipeline):
    body, content_type = try_pipeline.multipart_body(
        {"key": "users/u/lectures/l/original.pdf", "Content-Type": "application/pdf", "policy": "abc"},
        'my "slides".pdf', b"%PDF-1.7\r\n\x00\xff binary")
    parts = parse_multipart(content_type, body)
    assert [name for name, _ in parts] == ["key", "Content-Type", "policy", "file"]
    assert parts[-1][1] == b"%PDF-1.7\r\n\x00\xff binary"
    assert b'filename="my slides.pdf"' in body and content_type.startswith("multipart/form-data; boundary=")
