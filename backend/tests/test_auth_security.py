"""Authentication hardening: token parsing, revocation, input bounds, rate limits."""

import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from main import app
from routes import auth as auth_routes
from utils import rate_limit
from utils.config import settings

PASSWORD = "correct-horse-9"


@pytest.fixture
def api():
    with TestClient(app) as client:
        yield client


def _register(api, email=None, password=PASSWORD):
    email = email or f"a-{uuid.uuid4().hex[:8]}@example.com"
    response = api.post("/auth/register", json={"email": email, "password": password})
    return email, response


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _forge(**claims) -> str:
    now = datetime.now(timezone.utc)
    payload = {"iss": settings.jwt_issuer, "iat": now, "exp": now + timedelta(minutes=5), "ver": 0, **claims}
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


# --- token parsing -----------------------------------------------------------


@pytest.mark.parametrize("sub", ["not-a-uuid", "123", "", None])
def test_malformed_subject_is_401_not_500(api, sub):
    response = api.get("/vehicles/", headers=_headers(_forge(sub=sub)))
    assert response.status_code == 401


def test_unknown_user_is_401(api):
    assert api.get("/vehicles/", headers=_headers(_forge(sub=str(uuid.uuid4())))).status_code == 401


def test_token_without_expiry_is_rejected(api):
    _email, registered = _register(api)
    user_id = registered.json()["user"]["id"]
    token = jwt.encode(
        {"sub": user_id, "iss": settings.jwt_issuer, "iat": datetime.now(timezone.utc), "ver": 0},
        settings.jwt_secret,
        algorithm="HS256",
    )
    assert api.get("/vehicles/", headers=_headers(token)).status_code == 401


def test_wrong_issuer_and_wrong_key_are_rejected(api):
    _email, registered = _register(api)
    user_id = registered.json()["user"]["id"]
    assert api.get("/vehicles/", headers=_headers(_forge(sub=user_id, iss="someone-else"))).status_code == 401
    other_key = jwt.encode(
        {"sub": user_id, "iss": settings.jwt_issuer, "iat": datetime.now(timezone.utc),
         "exp": datetime.now(timezone.utc) + timedelta(minutes=5)},
        "a-different-secret-that-is-long-enough",
        algorithm="HS256",
    )
    assert api.get("/vehicles/", headers=_headers(other_key)).status_code == 401


def test_unsigned_token_is_rejected(api):
    _email, registered = _register(api)
    token = jwt.encode({"sub": registered.json()["user"]["id"]}, key="", algorithm="none")
    assert api.get("/vehicles/", headers=_headers(token)).status_code == 401


def test_expired_token_is_rejected(api):
    _email, registered = _register(api)
    past = datetime.now(timezone.utc) - timedelta(hours=1)
    token = _forge(sub=registered.json()["user"]["id"], iat=past - timedelta(hours=1), exp=past)
    response = api.get("/vehicles/", headers=_headers(token))
    assert response.status_code == 401
    assert response.json()["detail"] == "Token expired"


# --- revocation --------------------------------------------------------------


def test_logout_revokes_every_existing_token(api):
    email, registered = _register(api)
    first = registered.json()["access_token"]
    second = api.post("/auth/login", json={"email": email, "password": PASSWORD}).json()["access_token"]
    assert api.get("/auth/me", headers=_headers(first)).status_code == 200

    assert api.post("/auth/logout", headers=_headers(second)).status_code == 204
    assert api.get("/auth/me", headers=_headers(first)).status_code == 401
    assert api.get("/auth/me", headers=_headers(second)).status_code == 401

    fresh = api.post("/auth/login", json={"email": email, "password": PASSWORD}).json()["access_token"]
    assert api.get("/auth/me", headers=_headers(fresh)).status_code == 200


def test_change_password_signs_out_other_sessions(api):
    email, registered = _register(api)
    old_token = registered.json()["access_token"]
    changed = api.post(
        "/auth/change-password",
        headers=_headers(old_token),
        json={"current_password": PASSWORD, "new_password": "a-brand-new-pass"},
    )
    assert changed.status_code == 200, changed.text
    assert api.get("/auth/me", headers=_headers(old_token)).status_code == 401
    assert api.get("/auth/me", headers=_headers(changed.json()["access_token"])).status_code == 200
    assert api.post("/auth/login", json={"email": email, "password": PASSWORD}).status_code == 401
    assert api.post("/auth/login", json={"email": email, "password": "a-brand-new-pass"}).status_code == 200


def test_change_password_requires_the_current_one(api):
    _email, registered = _register(api)
    response = api.post(
        "/auth/change-password",
        headers=_headers(registered.json()["access_token"]),
        json={"current_password": "wrong-password", "new_password": "a-brand-new-pass"},
    )
    assert response.status_code == 401


# --- input normalisation and bounds -----------------------------------------


def test_email_is_normalised_for_register_and_login(api):
    local = uuid.uuid4().hex[:8]
    _email, registered = _register(api, email=f"  Driver.{local}@Example.COM ")
    assert registered.status_code == 201
    assert registered.json()["user"]["email"] == f"driver.{local}@example.com"
    login = api.post("/auth/login", json={"email": f"DRIVER.{local}@example.com", "password": PASSWORD})
    assert login.status_code == 200
    _again, duplicate = _register(api, email=f"driver.{local}@EXAMPLE.com")
    assert duplicate.status_code == 409


@pytest.mark.parametrize("email", ["no-at-sign", "a@b", "two@@example.com", "sp ace@example.com", "x" * 250 + "@ex.com"])
def test_invalid_emails_are_rejected(api, email):
    assert _register(api, email=email)[1].status_code == 422


@pytest.mark.parametrize("password", ["short", "1234567", " " * 10, "x" * 129])
def test_password_bounds(api, password):
    assert _register(api, password=password)[1].status_code == 422


def test_huge_login_password_is_a_plain_failure(api):
    email, _ = _register(api)
    assert api.post("/auth/login", json={"email": email, "password": "x" * 1000}).status_code == 401
    assert api.post("/auth/login", json={"email": email, "password": "x" * 5000}).status_code == 422


def test_unknown_account_and_wrong_password_look_the_same(api):
    email, _ = _register(api)
    wrong = api.post("/auth/login", json={"email": email, "password": "nope-nope"})
    missing = api.post("/auth/login", json={"email": "nobody@example.com", "password": "nope-nope"})
    assert wrong.status_code == missing.status_code == 401
    assert wrong.json() == missing.json()


# --- rate limiting -----------------------------------------------------------


def test_login_is_rate_limited_per_account(api):
    email, _ = _register(api)
    for _ in range(settings.login_attempts_per_email):
        assert api.post("/auth/login", json={"email": email, "password": "wrong-pass"}).status_code == 401
    blocked = api.post("/auth/login", json={"email": email, "password": PASSWORD})
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1


def test_successful_login_resets_the_account_counter(api):
    email, _ = _register(api)
    for _ in range(settings.login_attempts_per_email - 1):
        api.post("/auth/login", json={"email": email, "password": "wrong-pass"})
    assert api.post("/auth/login", json={"email": email, "password": PASSWORD}).status_code == 200
    assert api.post("/auth/login", json={"email": email, "password": "wrong-pass"}).status_code == 401


def test_login_is_rate_limited_per_ip(api, monkeypatch):
    monkeypatch.setattr(auth_routes.login_ip_limiter, "limit", 3)
    for index in range(3):
        api.post("/auth/login", json={"email": f"x{index}@example.com", "password": "whatever-1"})
    assert api.post("/auth/login", json={"email": "y@example.com", "password": "whatever-1"}).status_code == 429


def test_registration_is_rate_limited_per_ip(api, monkeypatch):
    monkeypatch.setattr(auth_routes.register_ip_limiter, "limit", 2)
    assert _register(api)[1].status_code == 201
    assert _register(api)[1].status_code == 201
    assert _register(api)[1].status_code == 429


def test_account_deletion_password_checks_are_rate_limited(api):
    _email, registered = _register(api)
    headers = _headers(registered.json()["access_token"])
    for _ in range(settings.login_attempts_per_email):
        assert api.request("DELETE", "/auth/me", headers=headers, json={"password": "guess-123"}).status_code == 401
    assert api.request("DELETE", "/auth/me", headers=headers, json={"password": PASSWORD}).status_code == 429


def _request(headers: dict, client=("10.0.0.1", 1234)) -> Request:
    raw = [(key.lower().encode(), value.encode()) for key, value in headers.items()]
    return Request({"type": "http", "headers": raw, "client": client})


def test_forwarded_for_is_ignored_unless_trusted(monkeypatch):
    request = _request({"X-Forwarded-For": "6.6.6.6, 1.2.3.4"})
    monkeypatch.setattr(settings, "trust_proxy_headers", False)
    assert rate_limit.client_ip(request) == "10.0.0.1"
    monkeypatch.setattr(settings, "trust_proxy_headers", True)
    # Only the hop the proxy appended counts; the client controls the rest.
    assert rate_limit.client_ip(request) == "1.2.3.4"


def test_limiter_window_and_reset():
    limiter = rate_limit.SlidingWindowLimiter(limit=2, window_s=60)
    assert limiter.check_and_hit("k") is None
    assert limiter.check_and_hit("k") is None
    assert limiter.check_and_hit("k") is not None
    limiter.reset("k")
    assert limiter.check_and_hit("k") is None
    assert rate_limit.SlidingWindowLimiter(limit=0, window_s=60).check_and_hit("k") is None


def test_validation_errors_do_not_echo_the_input(api):
    response = api.post("/auth/register", json={"email": "ok@example.com", "password": "secret7"})
    assert response.status_code == 422
    assert "secret7" not in response.text
