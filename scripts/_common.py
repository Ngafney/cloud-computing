"""Helpers shared by the scripts in this folder. Nothing here is deployed.

The scripts use YOUR AWS credentials (CloudShell, or a profile on your computer).
They are run by the repo owner, never by an AI agent (see AGENTS.md).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Dict, NoReturn, Optional

REPO_ROOT = Path(os.path.abspath(__file__)).parent.parent
DEFAULT_REGION = "us-east-1"
DEFAULT_STACK = "studypartner"

EXPIRED_HINT = (
    "Your AWS session credentials have expired or are not valid.\n"
    "  - AWS Academy / lab account: copy fresh credentials from the lab's \"AWS Details\" panel\n"
    "    (or simply reopen CloudShell) and run the command again.\n"
    "  - Own computer: refresh the profile you pass with --profile."
)
NO_CREDENTIALS_HINT = (
    "No AWS credentials were found.\n"
    "  - Easiest: run this script in AWS CloudShell.\n"
    "  - Own computer: run `aws configure --profile studypartner` and pass --profile studypartner."
)
_EXPIRED_CODES = {
    "ExpiredToken", "ExpiredTokenException", "RequestExpired", "InvalidClientTokenId",
    "UnrecognizedClientException", "InvalidSignatureException", "SignatureDoesNotMatch", "AuthFailure",
}


def use_backend_code() -> None:
    """Make `import studypartner` work, so scripts reuse the real prompts and PDF code."""
    source = str(REPO_ROOT / "backend" / "src")
    if source not in sys.path:
        sys.path.insert(0, source)


def default_profile() -> Optional[str]:
    return os.environ.get("AWS_PROFILE") or None


def default_region() -> str:
    return os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or DEFAULT_REGION


def default_stack() -> str:
    return os.environ.get("STUDYPARTNER_STACK") or DEFAULT_STACK


def add_aws_arguments(parser: Any) -> None:
    parser.add_argument("--profile", default=default_profile(),
                        help="AWS CLI profile to use (default: the AWS_PROFILE environment variable)")
    parser.add_argument("--region", default=default_region(), help="AWS region (default: us-east-1)")


def make_session(profile: Optional[str], region: str) -> Any:
    try:
        import boto3
    except ImportError:
        fail("boto3 is not installed. Run:  pip install -r scripts/requirements.txt")
    try:
        return boto3.Session(profile_name=profile or None, region_name=region)
    except Exception as exc:  # e.g. ProfileNotFound
        fail(f"Could not use AWS profile {profile!r}: {exc}\n{NO_CREDENTIALS_HINT}")


def aws_error_code(exc: BaseException) -> str:
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        return str((response.get("Error") or {}).get("Code") or "")
    return ""


def root_cause(exc: BaseException) -> BaseException:
    """The original AWS error behind one of the backend's wrapper exceptions."""
    seen = set()
    while exc.__cause__ is not None and id(exc) not in seen:
        seen.add(id(exc))
        exc = exc.__cause__
    return exc


def credential_hint(exc: BaseException) -> Optional[str]:
    """A plain-English hint if `exc` is about missing or expired credentials."""
    exc = root_cause(exc)
    name = type(exc).__name__
    if aws_error_code(exc) in _EXPIRED_CODES or "expired" in str(exc).lower():
        return EXPIRED_HINT
    if name in ("NoCredentialsError", "PartialCredentialsError", "ProfileNotFound", "CredentialRetrievalError"):
        return NO_CREDENTIALS_HINT
    if name in ("EndpointConnectionError", "ConnectTimeoutError", "ReadTimeoutError"):
        return "Could not reach AWS. Check your internet connection and the --region value."
    return None


def stack_outputs(session: Any, stack_name: str) -> Dict[str, str]:
    """Outputs of the deployed CloudFormation stack (read-only call)."""
    try:
        stacks = session.client("cloudformation").describe_stacks(StackName=stack_name)["Stacks"]
    except Exception as exc:
        hint = credential_hint(exc)
        if hint:
            fail(hint)
        fail(f"Could not read the stack '{stack_name}': {exc}\n"
             "Has it been deployed (sam deploy)? Is --stack / --region right?")
    return {item["OutputKey"]: item["OutputValue"] for item in stacks[0].get("Outputs", [])}


def fail(message: str, code: int = 1) -> NoReturn:
    print(f"\nERROR: {message}", file=sys.stderr)
    sys.exit(code)
