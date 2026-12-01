"""E-mail + password sign-in (Amazon Cognito is blocked in the lab account).

- Accounts are created by an admin only (scripts/create_user.py). No self sign-up.
- Passwords are stored as PBKDF2-HMAC-SHA256 hashes with a random salt.
- A successful login returns a signed token (HS256 JWT, 12 hours) that the
  frontend sends as `Authorization: Bearer <token>`.
- Ten wrong passwords for one e-mail lock that e-mail for 15 minutes.

Only the Python standard library is used.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
import secrets
import time
from typing import Any, Callable, Mapping, Optional

from .config import Config
from .errors import BadRequest, LimitReached, Unauthorized
from .util import epoch_to_iso, is_valid_id, log_event, new_id, now_iso

PBKDF2_ITERATIONS = 310_000
SALT_BYTES = 16
SECRET_BYTES = 32
MIN_PASSWORD_LENGTH = 10
MAX_PASSWORD_LENGTH = 256
_HASH_PREFIX = "pbkdf2_sha256"
_EMAIL_RE = re.compile(r"^[a-z0-9][a-z0-9._%+\-]{0,63}@[a-z0-9](?:[a-z0-9.\-]{0,180}[a-z0-9])?\.[a-z]{2,24}$")
_JWT_HEADER = {"alg": "HS256", "typ": "JWT"}

INVALID_LOGIN = "Invalid email or password."


# --- helpers -----------------------------------------------------------------

def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def normalise_email(value: Any) -> Optional[str]:
    """Lower-cased e-mail, or None if it is not a plausible address.

    The address is used inside an S3 key, so the allowed characters are strict.
    """
    if not isinstance(value, str):
        return None
    email = value.strip().lower()
    if len(email) > 254 or ".." in email or not _EMAIL_RE.match(email):
        return None
    return email


# --- passwords ---------------------------------------------------------------

def hash_password(password: str, *, iterations: int = PBKDF2_ITERATIONS,
                  salt: Optional[bytes] = None) -> str:
    """Return 'pbkdf2_sha256$<iterations>$<salt b64>$<hash b64>'."""
    salt = secrets.token_bytes(SALT_BYTES) if salt is None else salt
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return "$".join([
        _HASH_PREFIX, str(iterations),
        base64.b64encode(salt).decode("ascii"),
        base64.b64encode(digest).decode("ascii"),
    ])


def verify_password(password: str, stored: Any) -> bool:
    """Constant-time check of a password against a stored hash string."""
    try:
        prefix, iterations, salt_b64, digest_b64 = str(stored).split("$")
        if prefix != _HASH_PREFIX:
            return False
        salt = base64.b64decode(salt_b64, validate=True)
        expected = base64.b64decode(digest_b64, validate=True)
        rounds = int(iterations)
    except (ValueError, binascii.Error):
        return False
    if not 1 <= rounds <= 5_000_000 or not isinstance(password, str):
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, rounds)
    return hmac.compare_digest(actual, expected)


def new_user_record(email: str, password: str, user_id: Optional[str] = None) -> dict:
    """The document stored at db/users/{email}.json."""
    return {
        "user_id": user_id or new_id(),
        "email": email,
        "password_hash": hash_password(password),
        "created_at": now_iso(),
    }


# --- tokens (HS256 JWT) ------------------------------------------------------

def sign_token(claims: Mapping[str, Any], secret: bytes) -> str:
    header = _b64url(json.dumps(_JWT_HEADER, separators=(",", ":")).encode("utf-8"))
    payload = _b64url(json.dumps(dict(claims), separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header}.{payload}".encode("ascii")
    signature = hmac.new(secret, signing_input, hashlib.sha256).digest()
    return f"{header}.{payload}.{_b64url(signature)}"


def verify_token(token: Any, secret: bytes, now: Optional[float] = None) -> dict:
    """Return the claims of a valid token. Raises Unauthorized for anything else."""
    invalid = Unauthorized("Your session is invalid. Please sign in again.")
    if not isinstance(token, str) or len(token) > 4096:
        raise invalid
    parts = token.split(".")
    if len(parts) != 3:
        raise invalid
    try:
        header = json.loads(_b64url_decode(parts[0]))
        signature = _b64url_decode(parts[2])
    except (ValueError, binascii.Error, UnicodeDecodeError):
        raise invalid
    # Only HS256 is accepted: never trust the token to pick its own algorithm.
    if not isinstance(header, dict) or header.get("alg") != "HS256":
        raise invalid
    expected = hmac.new(secret, f"{parts[0]}.{parts[1]}".encode("ascii", "ignore"), hashlib.sha256).digest()
    if not hmac.compare_digest(signature, expected):
        raise invalid
    try:
        claims = json.loads(_b64url_decode(parts[1]))
    except (ValueError, binascii.Error, UnicodeDecodeError):
        raise invalid
    if not isinstance(claims, dict) or not is_valid_id(claims.get("sub")):
        raise invalid
    now = time.time() if now is None else now
    expires = claims.get("exp")
    if not isinstance(expires, (int, float)) or isinstance(expires, bool) or expires <= now:
        raise Unauthorized("Your session has expired. Please sign in again.")
    return claims


# --- service -----------------------------------------------------------------

class AuthService:
    def __init__(self, repo: Any, cfg: Config, clock: Callable[[], float] = time.time):
        self._repo = repo
        self._cfg = cfg
        self._clock = clock
        self._secret: Optional[bytes] = None
        self._dummy_hash: Optional[str] = None

    def _signing_secret(self) -> bytes:
        """The HMAC key: created once, kept in S3, cached while this Lambda container lives."""
        if self._secret is None:
            candidate = base64.b64encode(secrets.token_bytes(SECRET_BYTES)).decode("ascii")
            self._secret = base64.b64decode(self._repo.get_or_create_secret(candidate))
        return self._secret

    def login(self, email: Any, password: Any) -> dict:
        if not isinstance(email, str) or not isinstance(password, str) or not email.strip() or not password:
            raise BadRequest("Please enter your email and password.")
        normalised = normalise_email(email)
        if normalised is None or len(password) > MAX_PASSWORD_LENGTH:
            raise Unauthorized(INVALID_LOGIN, code="invalid_credentials")

        now = self._clock()
        failures = self._repo.get_login_failures(normalised)
        if (failures and float(failures.get("expires_at") or 0) > now
                and int(failures.get("failed") or 0) >= self._cfg.max_failed_logins):
            minutes = max(1, int((float(failures["expires_at"]) - now + 59) // 60))
            raise LimitReached(
                f"Too many failed sign-in attempts. Please try again in {minutes} minute(s).",
                code="locked",
            )

        user = self._repo.get_user(normalised)
        if user is None:
            # Hash anyway so unknown e-mails take as long as known ones.
            if self._dummy_hash is None:
                self._dummy_hash = hash_password(secrets.token_hex(16))
            verify_password(password, self._dummy_hash)
            valid = False
        else:
            valid = verify_password(password, user.get("password_hash"))

        if not valid:
            failed = self._repo.record_login_failure(normalised, now, self._cfg.login_lockout_s)
            log_event("login_failed", failed_attempts=failed, locked=failed >= self._cfg.max_failed_logins)
            raise Unauthorized(INVALID_LOGIN, code="invalid_credentials")

        if failures:
            self._repo.clear_login_failures(normalised)
        issued = int(now)
        expires = issued + self._cfg.token_ttl_s
        token = sign_token(
            {"sub": user["user_id"], "email": user["email"], "iat": issued, "exp": expires},
            self._signing_secret(),
        )
        log_event("login_ok", user_id=user["user_id"])
        return {
            "token": token,
            "user": {"user_id": user["user_id"], "email": user["email"]},
            "expires_at": epoch_to_iso(expires),
        }

    def authenticate(self, headers: Optional[Mapping[str, str]]) -> dict:
        """Check the Authorization header. Returns {"user_id", "email"} or raises Unauthorized."""
        value = ""
        for name, header_value in (headers or {}).items():
            if isinstance(name, str) and name.lower() == "authorization":
                value = header_value or ""
                break
        scheme, _, token = value.strip().partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            raise Unauthorized("Please sign in.")
        claims = verify_token(token.strip(), self._signing_secret(), self._clock())
        return {"user_id": claims["sub"], "email": str(claims.get("email") or "")}

    def current_user(self, identity: dict) -> dict:
        """`GET /auth/me`: the signed-in user, checked against the stored profile."""
        user = self._repo.get_user(normalise_email(identity.get("email")) or "")
        if not user or user.get("user_id") != identity.get("user_id"):
            raise Unauthorized("This account is no longer available. Please sign in again.")
        return {"user_id": user["user_id"], "email": user["email"]}
