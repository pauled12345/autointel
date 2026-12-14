"""Firebase sign-in as the API sees it: token checks, first-time setup,
linking old accounts, email verification, deletion and sign-out everywhere."""

import uuid

import pytest
from fastapi.testclient import TestClient

from database.database import SessionLocal
from main import app
from models.auth_identity import AuthIdentity
from models.user import User
from models.vehicle import Vehicle
from utils.config import settings


@pytest.fixture
def api(firebase):
    with TestClient(app) as client:
        client.firebase = firebase
        yield client


def _email() -> str:
    return f"driver-{uuid.uuid4().hex[:8]}@example.com"


# --- rejecting bad callers -------------------------------------------------


def test_no_token_is_rejected(api):
    response = api.get("/auth/me")
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize("token", ["forged", "x" * 5000])
def test_tokens_firebase_did_not_issue_are_rejected(api, token):
    assert api.get("/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_expired_token_asks_to_sign_in_again(api):
    response = api.get("/auth/me", headers=api.firebase.headers(expired=True))
    assert response.status_code == 401
    assert "expired" in response.json()["detail"]


def test_unreachable_firebase_keys_are_a_503_not_a_401(api):
    # A 401 would make the app sign the driver out for our outage.
    api.firebase.keys_unreachable = True
    assert api.get("/auth/me", headers=api.firebase.headers()).status_code == 503


def test_misconfigured_service_account_is_a_503(api, monkeypatch):
    from services import firebase_service

    def broken(token, check_revoked):
        raise firebase_service.FirebaseConfigError("no service account")

    monkeypatch.setattr(firebase_service, "_verify", broken)
    assert api.get("/auth/me", headers={"Authorization": "Bearer anything"}).status_code == 503


def test_account_without_email_is_refused(api):
    assert api.get("/auth/me", headers=api.firebase.headers(email=None)).status_code == 401


# --- first sign-in and returning drivers ------------------------------------


def test_first_sign_in_creates_the_profile_once(api):
    email = _email()
    token = api.firebase.issue(uid="uid-first", email=email, name="Wanjiru K")
    headers = {"Authorization": f"Bearer {token}"}

    first = api.get("/auth/me", headers=headers)
    assert first.status_code == 200, first.text
    assert first.json()["email"] == email
    assert first.json()["display_name"] == "Wanjiru K"

    # A new token for the same Firebase account (next day, new phone) is the same driver.
    again = api.get("/auth/me", headers=api.firebase.headers(uid="uid-first", email=email))
    assert again.json()["id"] == first.json()["id"]

    with SessionLocal() as db:
        assert db.query(User).filter(User.email == email).count() == 1
        assert db.get(AuthIdentity, "uid-first").provider == "password"


def test_email_is_matched_case_insensitively(api):
    email = _email()
    created = api.get("/auth/me", headers=api.firebase.headers(email=email.upper()))
    assert created.json()["email"] == email


def test_google_sign_in_works(api):
    response = api.get("/auth/me", headers=api.firebase.headers(provider="google.com", name="Otieno"))
    assert response.status_code == 200
    assert response.json()["display_name"] == "Otieno"


def test_unverified_email_is_held_at_the_door(api):
    response = api.get("/vehicles/", headers=api.firebase.headers(uid="uid-unverified", verified=False))
    assert response.status_code == 403
    assert response.headers["X-Auth-Error"] == "email_not_verified"
    with SessionLocal() as db:
        assert db.get(AuthIdentity, "uid-unverified") is None  # nothing created for them


def test_verification_can_be_switched_off(api, monkeypatch):
    monkeypatch.setattr(settings, "firebase_require_verified_email", False)
    assert api.get("/auth/me", headers=api.firebase.headers(verified=False)).status_code == 200


# --- drivers from the old email/password login --------------------------------


def _legacy_driver_with_a_car(email: str) -> uuid.UUID:
    with SessionLocal() as db:
        user = User(email=email, password_hash="pbkdf2_sha256$1$x$y")
        db.add(user)
        db.flush()
        db.add(Vehicle(user_id=user.id, make="Toyota", model="Probox", year=2010))
        db.commit()
        return user.id


def test_old_account_is_linked_by_verified_email_and_keeps_its_car(api):
    email = _email()
    old_id = _legacy_driver_with_a_car(email)

    headers = api.firebase.headers(email=email, verified=True)
    me = api.get("/auth/me", headers=headers)
    assert me.json()["id"] == str(old_id)
    assert [v["model"] for v in api.get("/vehicles/", headers=headers).json()] == ["Probox"]


def test_old_account_is_not_handed_to_an_unverified_stranger(api, monkeypatch):
    # Even with verification off for new accounts, linking needs proof.
    monkeypatch.setattr(settings, "firebase_require_verified_email", False)
    email = _email()
    _legacy_driver_with_a_car(email)

    response = api.get("/vehicles/", headers=api.firebase.headers(uid="uid-stranger", email=email, verified=False))
    assert response.status_code == 403
    with SessionLocal() as db:
        assert db.get(AuthIdentity, "uid-stranger") is None


# --- profile -------------------------------------------------------------------


def test_driver_can_rename_themselves(api):
    headers = api.firebase.headers()
    response = api.patch("/auth/me", headers=headers, json={"display_name": "  Mama   Njeri "})
    assert response.status_code == 200
    assert response.json()["display_name"] == "Mama Njeri"
    assert api.patch("/auth/me", headers=headers, json={"display_name": "x" * 61}).status_code == 422


def test_drivers_only_see_their_own_cars(api):
    mine = api.firebase.headers()
    api.post("/vehicles/", headers=mine, json={"make": "Mazda", "model": "Axela", "year": 2016})
    theirs = api.firebase.headers()
    assert api.get("/vehicles/", headers=theirs).json() == []


# --- deletion and sign-out everywhere -------------------------------------------


def test_delete_needs_a_recent_sign_in(api):
    headers = api.firebase.headers(signed_in_ago=settings.reauth_max_age_s + 60)
    api.get("/auth/me", headers=headers)
    response = api.delete("/auth/me", headers=headers)
    assert response.status_code == 401
    assert response.headers["X-Auth-Error"] == "reauth_required"
    assert api.firebase.deleted == []


def test_delete_checks_revocation(api):
    token = api.firebase.issue()
    uid = api.firebase._tokens[token]["uid"]
    headers = {"Authorization": f"Bearer {token}"}
    api.get("/auth/me", headers=headers)
    api.firebase.revoked.append(uid)
    assert api.delete("/auth/me", headers=headers).status_code == 401


def test_delete_removes_profile_and_firebase_login(api):
    token = api.firebase.issue(uid="uid-leaving")
    headers = {"Authorization": f"Bearer {token}"}
    api.post("/vehicles/", headers=headers, json={"make": "Subaru", "model": "Forester", "year": 2013})

    assert api.delete("/auth/me", headers=headers).status_code == 204
    assert api.firebase.deleted == ["uid-leaving"]
    with SessionLocal() as db:
        assert db.get(AuthIdentity, "uid-leaving") is None
        assert db.query(Vehicle).filter(Vehicle.model == "Forester").count() == 0


def test_delete_reports_when_the_firebase_login_could_not_be_removed(api):
    headers = api.firebase.headers()
    api.get("/auth/me", headers=headers)
    api.firebase.delete_fails = True
    response = api.delete("/auth/me", headers=headers)
    assert response.status_code == 502
    assert "data was deleted" in response.json()["detail"]


def test_sign_out_everywhere_revokes_firebase_sessions(api):
    token = api.firebase.issue(uid="uid-lost-phone")
    response = api.post("/auth/sign-out-everywhere", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 204
    assert api.firebase.revoked == ["uid-lost-phone"]


def test_old_password_endpoints_are_gone(api):
    body = {"email": _email(), "password": "correct-horse-9"}
    assert api.post("/auth/register", json=body).status_code in (404, 405)
    assert api.post("/auth/login", json=body).status_code in (404, 405)


# --- local development bypass -----------------------------------------------------


def test_auth_disabled_acts_as_one_dev_user(api, monkeypatch):
    monkeypatch.setattr(settings, "auth_disabled", True)
    response = api.get("/auth/me")
    assert response.status_code == 200
    assert response.json()["email"] == "dev@autointel.local"
