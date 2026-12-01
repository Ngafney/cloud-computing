#!/usr/bin/env python3
"""End-to-end test against the DEPLOYED stack (SPEC.md section 20, step 5).

Signs in, creates a course, uploads a PDF, waits for processing and prints the
first slide explanation, the start of the study guide and the cost/latency metrics.
This spends real (small) Bedrock money: roughly $0.0003 per slide with Nova Lite.

    python scripts/try_pipeline.py path/to/five-slides.pdf --email you@example.com
    python scripts/try_pipeline.py lecture.pdf --email you@example.com --mode hybrid --cleanup

Create the account first with scripts/create_user.py. The password is typed at a hidden prompt.
The API address is read from the stack outputs (needs AWS credentials) or given with --api-url.
"""
from __future__ import annotations

import argparse
import getpass
import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common  # noqa: E402

FINAL_STATUSES = ("completed", "failed")


class ApiClient:
    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")
        self.token: Optional[str] = None

    def call(self, method: str, path: str, body: Any = None, expect: Tuple[int, ...] = (200, 201, 204)) -> Any:
        headers = {"accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["content-type"] = "application/json"
        if self.token:
            headers["authorization"] = f"Bearer {self.token}"
        request = urllib.request.Request(self.base_url + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                status, raw = response.status, response.read()
        except urllib.error.HTTPError as exc:
            status, raw = exc.code, exc.read()
        except urllib.error.URLError as exc:
            _common.fail(f"Could not reach the API at {self.base_url}: {exc.reason}")
        text = raw.decode("utf-8", "replace")
        try:
            payload = json.loads(text) if text else None
        except ValueError:
            payload = text
        if status not in expect:
            message = payload
            if isinstance(payload, dict) and "error" in payload:
                message = f"{payload['error'].get('code')}: {payload['error'].get('message')}"
            _common.fail(f"{method} {path} returned HTTP {status}: {message}")
        return payload


def multipart_body(fields: Dict[str, str], filename: str, content: bytes) -> Tuple[bytes, str]:
    """multipart/form-data with every presigned field first and the file last (as S3 requires)."""
    boundary = "----studypartner" + uuid.uuid4().hex
    parts = []
    for name, value in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode("utf-8"))
    safe_name = filename.replace('"', "")
    parts.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{safe_name}"\r\n'
        "Content-Type: application/pdf\r\n\r\n".encode("utf-8") + content + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def upload_to_s3(upload: dict, filename: str, content: bytes) -> None:
    """POST the file to the presigned URL, with `requests` if installed, else the standard library."""
    try:
        import requests
    except ImportError:
        requests = None
    if requests is not None:
        response = requests.post(upload["url"], data=upload["fields"],
                                 files={"file": (filename, content, "application/pdf")}, timeout=300)
        status, detail = response.status_code, response.text
    else:
        body, content_type = multipart_body(upload["fields"], filename, content)
        request = urllib.request.Request(upload["url"], data=body, method="POST",
                                         headers={"content-type": content_type})
        try:
            with urllib.request.urlopen(request, timeout=300) as response:
                status, detail = response.status, ""
        except urllib.error.HTTPError as exc:
            status, detail = exc.code, exc.read().decode("utf-8", "replace")
    if status not in (200, 201, 204):
        _common.fail(f"S3 refused the upload (HTTP {status}).\n{detail[:600]}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run one PDF through the deployed StudyPartner pipeline.")
    parser.add_argument("pdf", help="path to a small lecture PDF (start with about five slides)")
    parser.add_argument("--email", required=True, help="e-mail of an account made with scripts/create_user.py")
    parser.add_argument("--stack", default=_common.default_stack(), help="stack name (default: studypartner)")
    parser.add_argument("--api-url", default=None, help="API base URL (skips the stack lookup)")
    parser.add_argument("--mode", choices=["text", "multimodal", "hybrid"], default=None,
                        help="processing mode (default: the stack's default)")
    parser.add_argument("--course-name", default="Pipeline test")
    parser.add_argument("--timeout", type=int, default=900, help="seconds to wait for processing (default 900)")
    parser.add_argument("--cleanup", action="store_true", help="delete the test course and lecture afterwards")
    _common.add_aws_arguments(parser)
    args = parser.parse_args()

    path = Path(args.pdf)
    if not path.is_file():
        _common.fail(f"File not found: {path}")
    content = path.read_bytes()
    if not content.startswith(b"%PDF-"):
        _common.fail(f"{path.name} does not look like a PDF.")

    api_url = args.api_url
    if not api_url:
        outputs = _common.stack_outputs(_common.make_session(args.profile, args.region), args.stack)
        api_url = outputs.get("ApiUrl")
        if not api_url:
            _common.fail(f"The stack '{args.stack}' has no ApiUrl output. Pass --api-url instead.")
    api = ApiClient(api_url)
    print(f"API: {api.base_url}")

    password = getpass.getpass(f"Password for {args.email}: ")
    login = api.call("POST", "/auth/login", {"email": args.email, "password": password})
    api.token = login["token"]
    print(f"Signed in as {login['user']['email']} (session valid until {login['expires_at']}).")

    course = api.call("POST", "/courses", {"name": args.course_name, "description": "Created by try_pipeline.py"})
    print(f"Course created: {course['course_id']}")

    body = {"course_id": course["course_id"], "title": path.stem, "filename": path.name, "file_size": len(content)}
    if args.mode:
        body["processing_mode"] = args.mode
    created = api.call("POST", "/lectures/upload", body)
    lecture_id = created["lecture"]["lecture_id"]
    print(f"Lecture created: {lecture_id} (mode {created['lecture']['processing_mode']}). "
          f"Uploading {len(content) / 1024:.0f} KB ...")
    upload_to_s3(created["upload"], path.name, content)
    print("Upload finished. Processing starts automatically.\n")

    started = time.time()
    last = None
    status: Dict[str, Any] = {}
    while True:
        status = api.call("GET", f"/lectures/{lecture_id}/status")
        line = (status["status"], status["processed_slides"], status["slide_count"])
        if line != last:
            total = status["slide_count"] if status["slide_count"] is not None else "?"
            print(f"  [{time.time() - started:5.0f}s] {status['status']:<24} {status['processed_slides']}/{total} slides")
            last = line
        if status["status"] in FINAL_STATUSES:
            break
        if time.time() - started > args.timeout:
            _common.fail(f"Still '{status['status']}' after {args.timeout} s. Check the processing function's "
                         "logs in CloudWatch (log group /aws/lambda/<stack>-process).")
        time.sleep(3)

    if status["status"] == "failed":
        print(f"\nProcessing FAILED: {status['error_message']}")
    else:
        slide = api.call("GET", f"/lectures/{lecture_id}/slides/1")
        print("\n" + "=" * 78)
        print(f"SLIDE 1 ({slide['processing_method']}): {slide['title']}\n")
        print(slide["explanation"])
        guide = api.call("GET", f"/lectures/{lecture_id}/study-guide")
        print("\n" + "=" * 78)
        print(f"STUDY GUIDE (first 40 lines; model {guide['model_id']})\n")
        print("\n".join(guide["markdown"].splitlines()[:40]))
        print("=" * 78)

    lecture = api.call("GET", f"/lectures/{lecture_id}")
    metrics = lecture["metrics"]
    print("\nMETRICS (also available from GET /metrics and /metrics.csv)")
    for key in ("model_id", "text_slides", "multimodal_slides", "model_invocations", "input_tokens",
                "output_tokens", "inference_ms", "processing_ms", "retries", "estimated_cost_usd",
                "deduplicated_from"):
        print(f"  {key:<20} {metrics.get(key)}")
    print(f"  {'wall clock (script)':<20} {time.time() - started:.0f} s")

    if args.cleanup:
        api.call("DELETE", f"/courses/{course['course_id']}")
        print("\nTest course and lecture deleted.")
    else:
        print(f"\nThe course '{args.course_name}' was kept so you can open it in the website. "
              "Run again with --cleanup to remove test data.")
    return 0 if status["status"] == "completed" else 1


if __name__ == "__main__":
    sys.exit(main())
