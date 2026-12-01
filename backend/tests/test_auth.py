"""Password hashing, signed tokens, login and lockout."""
import base64
import hashlib
import hmac
import json

import pytest

from conftest import PASSWORD, add_user
from fakes import http_event
from studypartner import auth as auth_module
from studypartner.auth import (AuthService, hash_password, normalise_email, sign_token, verify_password,
                               verify_token)
from studypartner.errors import BadRequest, LimitReached, Unauthorized

SECRET = b"0123456789abcdef0123456789abcdef"
USER_ID = "11111111-1111-4111-8111-111111111111"


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


# --- passwords -----------------------------------------------------------------------

def test_hash_uses_pbkdf2_sha256_with_310000_rounds_and_a_16_byte_salt():
    stored = hash_password("correct horse battery")
    prefix, rounds, salt, digest = stored.split("$")
    assert (prefix, rounds) == ("pbkdf2_sha256", "310000")
    assert len(base64.b64decode(salt)) == 16 and len(base64.b64decode(digest)) == 32
    expected = hashlib.pbkdf2_hmac("sha256", b"correct horse battery", base64.b64decode(salt), 310000)
    assert base64.b64decode(digest) == expected
    assert "correct horse" not in stored


def test_hashes_are_salted_and_verifiable():
    first, second = hash_password("pw-one-1234", iterations=1000), hash_password("pw-one-1234", iterations=1000)
    assert first != second                                             # random salt
    assert verify_password("pw-one-1234", first) and verify_password("pw-one-1234", second)
    assert not verify_password("pw-one-1235", first)
    assert not verify_password("", first)
    assert verify_password("pässwörd ∑ 12", hash_password("pässwörd ∑ 12", iterations=1000))


@pytest.mark.parametrize("stored", [None, "", "plaintext", "md5$1$abc$def", "pbkdf2_sha256$x$abc$def",
                                    "pbkdf2_sha256$1000$!!!$???", "pbkdf2_sha256$0$YQ==$YQ=="])
def test_malformed_hashes_never_verify(stored):
    assert verify_password("anything", stored) is False


def test_email_normalisation():
    assert normalise_email("  Alice.Smith+Lab@Example.COM ") == "alice.smith+lab@example.com"
    for bad in (None, 42, "", "no-at-sign", "a@b", "a b@example.com", "a/b@example.com",
                "../x@example.com", "a@exa mple.com", "a..b@example.com", "x" * 250 + "@example.com"):
        assert normalise_email(bad) is None


# --- tokens --------------------------------------------------------------------------

def claims(**extra):
    base = {"sub": USER_ID, "email": "a@example.com", "iat": 1000, "exp": 2000}
    base.update(extra)
    return base


def test_token_is_a_standard_hs256_jwt():
    token = sign_token(claims(), SECRET)
    header, payload, signature = token.split(".")
    pad = lambda part: part + "=" * (-len(part) % 4)
    assert json.loads(base64.urlsafe_b64decode(pad(header))) == {"alg": "HS256", "typ": "JWT"}
    assert json.loads(base64.urlsafe_b64decode(pad(payload))) == claims()
    expected = hmac.new(SECRET, f"{header}.{payload}".encode(), hashlib.sha256).digest()
    assert base64.urlsafe_b64decode(pad(signature)) == expected
    assert verify_token(token, SECRET, now=1500) == claims()


def test_expired_token_is_rejected():
    token = sign_token(claims(), SECRET)
    verify_token(token, SECRET, now=1999)
    for now in (2000, 2001, 10**10):
        with pytest.raises(Unauthorized, match="expired"):
            verify_token(token, SECRET, now=now)


def test_tampered_tokens_are_rejected():
    token = sign_token(claims(), SECRET)
    header, payload, signature = token.split(".")
    other_payload = _b64(json.dumps(claims(sub="99999999-9999-4999-8999-999999999999")).encode())
    forged = [
        f"{header}.{other_payload}.{signature}",                       # changed claims, old signature
        f"{header}.{payload}.{signature[:-2]}AA",                      # changed signature
        sign_token(claims(), b"some other secret"),                    # signed with another key
        f"{header}.{payload}",                                         # missing part
        f"{header}.{payload}.",                                        # empty signature
        "not-a-token", "", None, 12345, "a.b.c", "x" * 5000,
    ]
    for bad in forged:
        with pytest.raises(Unauthorized):
            verify_token(bad, SECRET, now=1500)


def test_alg_none_and_other_algorithms_are_rejected():
    payload = _b64(json.dumps(claims()).encode())
    for header in ({"alg": "none", "typ": "JWT"}, {"alg": "HS512", "typ": "JWT"}, {"typ": "JWT"}):
        head = _b64(json.dumps(header).encode())
        unsigned = f"{head}.{payload}."
        signed = f"{head}.{payload}." + _b64(hmac.new(SECRET, f"{head}.{payload}".encode(), hashlib.sha256).digest())
        for token in (unsigned, signed):
            with pytest.raises(Unauthorized):
                verify_token(token, SECRET, now=1500)


@pytest.mark.parametrize("bad_claims", [
    {"email": "a@example.com", "exp": 2000},                           # no subject
    {"sub": "../../etc", "exp": 2000},                                 # subject is not an id
    {"sub": USER_ID},                                                  # no expiry
    {"sub": USER_ID, "exp": "2000"},                                   # expiry is not a number
    {"sub": USER_ID, "exp": True},
])
def test_tokens_with_bad_claims_are_rejected(bad_claims):
    with pytest.raises(Unauthorized):
        verify_token(sign_token(bad_claims, SECRET), SECRET, now=1500)


# --- login -----------------------------------------------------------------------------

def test_login_returns_a_working_token(auth, repo, clock, cfg):
    user = add_user(repo, "alice@example.com")
    result = auth.login("  Alice@Example.com ", PASSWORD)
    assert result["user"] == {"user_id": user["user_id"], "email": "alice@example.com"}
    assert result["expires_at"].endswith("Z")
    identity = auth.authenticate({"Authorization": "Bearer " + result["token"]})
    assert identity == {"user_id": user["user_id"], "email": "alice@example.com"}
    assert auth.current_user(identity) == identity
    payload = json.loads(base64.urlsafe_b64decode(result["token"].split(".")[1] + "=="))
    assert payload["exp"] - payload["iat"] == cfg.token_ttl_s == 12 * 3600
    assert set(payload) == {"sub", "email", "iat", "exp"}             # nothing sensitive in the token


def test_token_expires_after_twelve_hours(auth, repo, clock, cfg):
    add_user(repo, "alice@example.com")
    headers = {"authorization": "Bearer " + auth.login("alice@example.com", PASSWORD)["token"]}
    clock.advance(cfg.token_ttl_s - 1)
    auth.authenticate(headers)
    clock.advance(2)
    with pytest.raises(Unauthorized, match="expired"):
        auth.authenticate(headers)


def test_wrong_password_and_unknown_email_give_the_same_generic_error(auth, repo):
    add_user(repo, "alice@example.com")
    errors = []
    for email, password in (("alice@example.com", "wrong password"), ("nobody@example.com", PASSWORD),
                            ("not an email", PASSWORD)):
        with pytest.raises(Unauthorized) as error:
            auth.login(email, password)
        errors.append((error.value.status, error.value.code, error.value.message))
    assert len(set(errors)) == 1
    assert errors[0] == (401, "invalid_credentials", "Invalid email or password.")


def test_missing_fields_are_a_validation_error(auth):
    for email, password in ((None, "x"), ("a@example.com", None), ("", ""), (5, 5)):
        with pytest.raises(BadRequest):
            auth.login(email, password)


def test_account_is_locked_for_15_minutes_after_10_failures(auth, repo, clock, cfg):
    add_user(repo, "alice@example.com")
    for _ in range(cfg.max_failed_logins):
        with pytest.raises(Unauthorized):
            auth.login("alice@example.com", "wrong password")
    # Now even the correct password is refused...
    with pytest.raises(LimitReached) as locked:
        auth.login("alice@example.com", PASSWORD)
    assert locked.value.status == 429 and locked.value.code == "locked"
    assert "15 minute" in locked.value.message
    # ...and a locked-out attempt does not extend the lock.
    clock.advance(cfg.login_lockout_s - 5)
    with pytest.raises(LimitReached):
        auth.login("alice@example.com", PASSWORD)
    clock.advance(10)
    assert auth.login("alice@example.com", PASSWORD)["token"]


def test_lockout_also_applies_to_unknown_emails_so_it_reveals_nothing(auth, cfg):
    for _ in range(cfg.max_failed_logins):
        with pytest.raises(Unauthorized):
            auth.login("ghost@example.com", "wrong password")
    with pytest.raises(LimitReached):
        auth.login("ghost@example.com", "wrong password")


def test_successful_login_clears_the_failure_counter(auth, repo, cfg):
    add_user(repo, "alice@example.com")
    for _ in range(cfg.max_failed_logins - 1):
        with pytest.raises(Unauthorized):
            auth.login("alice@example.com", "wrong password")
    auth.login("alice@example.com", PASSWORD)
    assert repo.get_login_failures("alice@example.com") is None
    for _ in range(cfg.max_failed_logins - 1):                         # the count started again from zero
        with pytest.raises(Unauthorized):
            auth.login("alice@example.com", "wrong password")
    assert auth.login("alice@example.com", PASSWORD)["token"]


def test_one_users_lockout_does_not_affect_another(auth, repo, cfg):
    add_user(repo, "alice@example.com")
    add_user(repo, "bob@example.com")
    for _ in range(cfg.max_failed_logins):
        with pytest.raises(Unauthorized):
            auth.login("alice@example.com", "wrong password")
    assert auth.login("bob@example.com", PASSWORD)["token"]


def test_signing_secret_is_created_once_and_shared_between_containers(repo, cfg, clock, s3):
    add_user(repo, "alice@example.com")
    first, second = AuthService(repo, cfg, clock), AuthService(repo, cfg, clock)
    token = first.login("alice@example.com", PASSWORD)["token"]
    assert second.authenticate({"authorization": f"Bearer {token}"})["email"] == "alice@example.com"
    secret = base64.b64decode(s3.json("db/config/auth_secret.json")["secret_b64"])
    assert len(secret) == 32
    assert s3.calls.count("get_object") < 20                           # cached, not re-read per request


@pytest.mark.parametrize("headers", [
    None, {}, {"authorization": ""}, {"authorization": "Bearer"}, {"authorization": "Bearer   "},
    {"authorization": "Basic abc"}, {"authorization": "token-without-scheme"},
    {"x-other": "Bearer abc"},
])
def test_missing_or_malformed_authorization_header(auth, headers):
    with pytest.raises(Unauthorized):
        auth.authenticate(headers)


def test_deleted_or_recreated_user_fails_the_me_check(auth, repo, s3):
    add_user(repo, "alice@example.com")
    identity = auth.authenticate({"authorization": "Bearer " + auth.login("alice@example.com", PASSWORD)["token"]})
    del s3.objects["db/users/alice@example.com.json"]
    with pytest.raises(Unauthorized):
        auth.current_user(identity)
    add_user(repo, "alice@example.com")                                # same e-mail, new user id
    with pytest.raises(Unauthorized):
        auth.current_user(identity)


def test_new_user_record_shape():
    record = auth_module.new_user_record("a@example.com", "a long password")
    assert set(record) == {"user_id", "email", "password_hash", "created_at"}
    assert verify_password("a long password", record["password_hash"])
    assert auth_module.new_user_record("a@example.com", "pw", user_id="keep-me")["user_id"] == "keep-me"


# --- through the API -------------------------------------------------------------------

def test_login_endpoint_and_me(api, repo):
    user = add_user(repo, "alice@example.com")
    response = api.handle(http_event("POST", "/auth/login", {"email": "alice@example.com", "password": PASSWORD}))
    body = json.loads(response["body"])
    assert response["statusCode"] == 200 and set(body) == {"token", "user", "expires_at"}
    me = api.handle(http_event("GET", "/auth/me", token=body["token"]))
    assert me["statusCode"] == 200
    assert json.loads(me["body"]) == {"user_id": user["user_id"], "email": "alice@example.com"}


def test_login_endpoint_errors(api, repo):
    add_user(repo, "alice@example.com")
    wrong = api.handle(http_event("POST", "/auth/login", {"email": "alice@example.com", "password": "nope"}))
    assert wrong["statusCode"] == 401
    assert json.loads(wrong["body"]) == {"error": {"code": "invalid_credentials",
                                                   "message": "Invalid email or password."}}
    assert api.handle(http_event("POST", "/auth/login", "{not json"))["statusCode"] == 400
    assert api.handle(http_event("POST", "/auth/login", {"email": "alice@example.com"}))["statusCode"] == 400
    assert api.handle(http_event("GET", "/auth/login"))["statusCode"] == 405


def test_every_other_route_requires_a_valid_token(api, repo, auth, clock):
    add_user(repo, "alice@example.com")
    routes = [
        ("GET", "/auth/me"), ("GET", "/courses"), ("POST", "/courses"), ("PATCH", "/courses/abc"),
        ("DELETE", "/courses/abc"), ("GET", "/courses/abc/lectures"), ("POST", "/lectures/upload"),
        ("GET", "/lectures/abc"), ("GET", "/lectures/abc/status"), ("GET", "/lectures/abc/pdf"),
        ("GET", "/lectures/abc/slides"), ("GET", "/lectures/abc/slides/1"),
        ("GET", "/lectures/abc/study-guide"), ("DELETE", "/lectures/abc"),
        ("GET", "/metrics"), ("GET", "/metrics.csv"),
    ]
    expired = auth.login("alice@example.com", PASSWORD)["token"]
    clock.advance(13 * 3600)
    for method, path in routes:
        for token in (None, "garbage", expired):
            response = api.handle(http_event(method, path, {"name": "x"}, token=token))
            assert response["statusCode"] == 401, (method, path, token)
            assert json.loads(response["body"])["error"]["code"] == "unauthorized"
