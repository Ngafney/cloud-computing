"""Start the next processing step by invoking the processing Lambda asynchronously.

SQS is blocked in the lab account, so the processor hands work to itself:
each step ends by sending the next step as an asynchronous Lambda invocation.
Lambda queues such events internally and retries failed ones (see
EventInvokeConfig in template.yaml).
"""
from __future__ import annotations

import json
from typing import Any

from .errors import TransientError


class LambdaInvoker:
    def __init__(self, function_name: str, region: str = "us-east-1", client: Any = None):
        self._function_name = function_name
        if client is None:
            import boto3

            client = boto3.client("lambda", region_name=region)
        self._lambda = client

    def send(self, message: dict) -> None:
        """Queue `message` for the processing function (returns immediately)."""
        if not self._function_name:
            raise TransientError("PROCESS_FUNCTION_NAME is not configured")
        response = self._lambda.invoke(
            FunctionName=self._function_name,
            InvocationType="Event",
            Payload=json.dumps(message).encode("utf-8"),
        )
        status = int(response.get("StatusCode") or 0)
        if status not in (200, 202):
            raise TransientError(f"asynchronous invoke was not accepted (status {status})")
