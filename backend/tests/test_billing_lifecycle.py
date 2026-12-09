"""Subscription lifecycle after the first verification (Google is faked)."""

import base64
import json
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from database.database import SessionLocal
from main import app
from models.entitlement import Entitlement
from models.user import User
from services import entitlements
from utils.config import settings

PRODUCT = "autointel_pro_monthly"
REAL_FETCH = entitlements._fetch_subscription  # captured before the fixture fakes it
RTDN_TOKEN = "rtdn-secret-for-tests"


class FakeGoogle:
    """subscriptionsv2 responses by purchase token."""

    def __init__(self):
        self.subscriptions: dict[str, dict] = {}
        self.calls = 0
        self.fail_with: Exception | None = None

    def set(self, token, *, state="SUBSCRIPTION_STATE_ACTIVE", days=30, account=None, linked=None):
        expiry = (datetime.now(timezone.utc) + timedelta(days=days)).isoformat().replace("+00:00", "Z")
        body = {"subscriptionState": state, "lineItems": [{"productId": PRODUCT, "expiryTime": expiry}]}
        if account:
            body["externalAccountIdentifiers"] = {"obfuscatedExternalAccountId": account}
        if linked:
            body["linkedPurchaseToken"] = linked
        self.subscriptions[token] = body

    def fetch(self, token):
        self.calls += 1
        if self.fail_with:
            raise self.fail_with
        if token not in self.subscriptions:
            raise entitlements.PurchaseInvalid("Google Play does not recognise this purchase")
        return self.subscriptions[token]


@pytest.fixture
def google(monkeypatch):
    fake = FakeGoogle()
    monkeypatch.setattr(entitlements, "_fetch_subscription", fake.fetch)
    return fake


@pytest.fixture
def api(monkeypatch, google):
    monkeypatch.setattr(settings, "beta_all_pro", False)
    monkeypatch.setattr(settings, "play_rtdn_token", RTDN_TOKEN)
    with TestClient(app) as client:
        yield client


def _user(api):
    email = f"b-{uuid.uuid4().hex[:8]}@example.com"
    body = api.post("/auth/register", json={"email": email, "password": "pw-1234567"}).json()
    return {"Authorization": f"Bearer {body['access_token']}"}, body["user"]["id"]


def _verify(api, headers, token):
    return api.post("/billing/play/verify", headers=headers, json={"product_id": PRODUCT, "purchase_token": token})


def _plan(api, headers):
    return api.get("/billing/plan", headers=headers).json()


def _push(api, notification, token=RTDN_TOKEN):
    data = base64.b64encode(json.dumps({"packageName": settings.play_package_name, **notification}).encode()).decode()
    return api.post(f"/billing/play/rtdn?token={token}", json={"message": {"data": data, "messageId": "1"}})


def _sub_notification(token, kind=2):
    return {"subscriptionNotification": {"version": "1.0", "notificationType": kind, "purchaseToken": token,
                                         "subscriptionId": PRODUCT}}


def _row(user_id) -> Entitlement:
    with SessionLocal() as db:
        return db.get(Entitlement, uuid.UUID(user_id))


def _ref(user_id) -> str:
    with SessionLocal() as db:
        return entitlements.account_ref(db.get(User, uuid.UUID(user_id)))


def _token():
    return "tok." + uuid.uuid4().hex


# --- verification -------------------------------------------------------------


def test_google_outage_is_503_not_402(api, google):
    headers, _ = _user(api)
    google.fail_with = entitlements.BillingUnavailable("down")
    response = _verify(api, headers, _token())
    assert response.status_code == 503
    assert response.headers["Retry-After"]


def test_network_errors_never_leak_the_token(monkeypatch, caplog):
    class Creds:
        token = "access-token"

        def refresh(self, request):
            pass

    monkeypatch.setattr(entitlements, "_credentials", lambda: Creds())

    def boom(*args, **kwargs):
        raise httpx.ConnectError("failed to connect to https://play/tokens/SECRET-TOKEN")

    monkeypatch.setattr(httpx, "get", boom)
    with pytest.raises(entitlements.BillingUnavailable) as caught:
        REAL_FETCH("SECRET-TOKEN")
    assert "SECRET-TOKEN" not in str(caught.value)
    assert "SECRET-TOKEN" not in caplog.text


@pytest.mark.parametrize("status, error", [(404, "PurchaseInvalid"), (410, "PurchaseInvalid"),
                                           (403, "BillingUnavailable"), (500, "BillingUnavailable"),
                                           (503, "BillingUnavailable")])
def test_play_http_errors_are_classified(monkeypatch, status, error):
    class Creds:
        token = "access-token"

        def refresh(self, request):
            pass

    monkeypatch.setattr(entitlements, "_credentials", lambda: Creds())
    monkeypatch.setattr(httpx, "get", lambda *a, **k: httpx.Response(status, json={}))
    with pytest.raises(getattr(entitlements, error)):
        REAL_FETCH("some-token-value")


def test_verification_is_idempotent(api, google):
    headers, user_id = _user(api)
    token = _token()
    google.set(token)
    assert _verify(api, headers, token).status_code == 200
    assert _verify(api, headers, token).status_code == 200
    with SessionLocal() as db:
        assert db.query(Entitlement).filter(Entitlement.purchase_token == token).count() == 1


def test_purchase_bound_to_another_account_is_refused(api, google):
    headers, _ = _user(api)
    _, other_id = _user(api)
    token = _token()
    google.set(token, account=_ref(other_id))
    response = _verify(api, headers, token)
    assert response.status_code == 402
    assert "different AutoIntel account" in response.json()["detail"]


def test_purchase_bound_to_this_account_is_accepted(api, google):
    headers, user_id = _user(api)
    token = _token()
    google.set(token, account=_ref(user_id))
    assert _verify(api, headers, token).status_code == 200
    assert _plan(api, headers)["account_ref"] == _ref(user_id)


def test_grace_period_keeps_access(api, google):
    headers, _ = _user(api)
    token = _token()
    google.set(token, state="SUBSCRIPTION_STATE_IN_GRACE_PERIOD", days=-1)
    assert _verify(api, headers, token).status_code == 200
    assert _plan(api, headers)["plan"] == "pro"


@pytest.mark.parametrize("token", ["short", "has spaces in it", "x" * 5000])
def test_malformed_tokens_never_reach_google(api, google, token):
    headers, _ = _user(api)
    assert _verify(api, headers, token).status_code == 422
    assert google.calls == 0


# --- renewal without a notification -------------------------------------------


def test_lapsed_plan_is_rechecked_and_renewal_picked_up(api, google):
    headers, user_id = _user(api)
    token = _token()
    google.set(token)
    _verify(api, headers, token)
    with SessionLocal() as db:
        row = db.get(Entitlement, uuid.UUID(user_id))
        row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        row.last_verified_at = datetime.now(timezone.utc) - timedelta(hours=2)
        db.commit()
    google.set(token, days=30)  # Google renewed it
    assert _plan(api, headers)["plan"] == "pro"


def test_recheck_is_throttled(api, google):
    headers, user_id = _user(api)
    token = _token()
    google.set(token)
    _verify(api, headers, token)
    with SessionLocal() as db:
        row = db.get(Entitlement, uuid.UUID(user_id))
        row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()  # last_verified_at is "just now"
    calls = google.calls
    assert _plan(api, headers)["plan"] == "free"
    assert google.calls == calls


def test_outage_during_recheck_does_not_break_plan(api, google):
    headers, user_id = _user(api)
    token = _token()
    google.set(token)
    _verify(api, headers, token)
    with SessionLocal() as db:
        row = db.get(Entitlement, uuid.UUID(user_id))
        row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        row.last_verified_at = datetime.now(timezone.utc) - timedelta(hours=2)
        db.commit()
    google.fail_with = entitlements.BillingUnavailable("down")
    response = api.get("/billing/plan", headers=headers)
    assert response.status_code == 200
    assert response.json()["plan"] == "free"


# --- real-time developer notifications ----------------------------------------


def test_rtdn_requires_the_shared_secret(api):
    assert _push(api, {"testNotification": {}}, token="wrong").status_code == 403
    assert _push(api, {"testNotification": {}}).status_code == 204


def test_rtdn_is_disabled_without_a_secret(api, monkeypatch):
    monkeypatch.setattr(settings, "play_rtdn_token", "")
    assert _push(api, {"testNotification": {}}, token="").status_code == 404


def test_rtdn_malformed_body_is_400(api):
    response = api.post(f"/billing/play/rtdn?token={RTDN_TOKEN}", json={"message": {"data": "%%%not-base64"}})
    assert response.status_code == 400


@pytest.mark.parametrize(
    "state, kind, expected_plan",
    [
        ("SUBSCRIPTION_STATE_ACTIVE", 2, "pro"),          # renewed
        ("SUBSCRIPTION_STATE_CANCELED", 3, "pro"),        # cancelled, paid through expiry
        ("SUBSCRIPTION_STATE_ON_HOLD", 5, "free"),        # account hold
        ("SUBSCRIPTION_STATE_PAUSED", 10, "free"),
        ("SUBSCRIPTION_STATE_EXPIRED", 13, "free"),
        ("SUBSCRIPTION_STATE_EXPIRED", 12, "free"),       # revoked
    ],
)
def test_rtdn_applies_googles_state(api, google, state, kind, expected_plan):
    headers, user_id = _user(api)
    token = _token()
    google.set(token)
    _verify(api, headers, token)
    google.set(token, state=state, days=30 if expected_plan == "pro" else -1)
    assert _push(api, _sub_notification(token, kind)).status_code == 204
    assert _plan(api, headers)["plan"] == expected_plan
    assert _row(user_id).subscription_state == state


def test_rtdn_never_trusts_the_message_only_google(api, google):
    headers, _ = _user(api)
    token = _token()
    google.set(token)
    _verify(api, headers, token)
    google.set(token, state="SUBSCRIPTION_STATE_EXPIRED", days=-1)
    # "RENEWED" notification, but Google says expired.
    _push(api, _sub_notification(token, kind=2))
    assert _plan(api, headers)["plan"] == "free"


def test_voided_purchase_revokes_immediately(api, google):
    headers, user_id = _user(api)
    token = _token()
    google.set(token)
    _verify(api, headers, token)
    response = _push(api, {"voidedPurchaseNotification": {"purchaseToken": token, "orderId": "GPA.1"}})
    assert response.status_code == 204
    assert _plan(api, headers)["plan"] == "free"
    assert _row(user_id).subscription_state == "VOIDED"


def test_upgrade_moves_to_the_linked_new_token(api, google):
    headers, user_id = _user(api)
    old, new = _token(), _token()
    google.set(old)
    _verify(api, headers, old)
    google.set(new, linked=old, days=60)
    assert _push(api, _sub_notification(new, kind=4)).status_code == 204
    assert _row(user_id).purchase_token == new


def test_rtdn_for_unknown_token_is_acknowledged(api, google):
    google.set("tok.unknown-123")
    assert _push(api, _sub_notification("tok.unknown-123")).status_code == 204


def test_rtdn_google_outage_asks_pubsub_to_retry(api, google):
    headers, _ = _user(api)
    token = _token()
    google.set(token)
    _verify(api, headers, token)
    google.fail_with = entitlements.BillingUnavailable("down")
    assert _push(api, _sub_notification(token)).status_code == 503


# --- reconciliation ------------------------------------------------------------


def test_reconcile_updates_every_subscription(api, google):
    users = [_user(api) for _ in range(3)]
    tokens = [_token() for _ in users]
    for (headers, _), token in zip(users, tokens):
        google.set(token)
        _verify(api, headers, token)
    google.set(tokens[0], state="SUBSCRIPTION_STATE_EXPIRED", days=-1)
    del google.subscriptions[tokens[1]]  # Google forgot it entirely
    with SessionLocal() as db:
        counts = entitlements.reconcile_all(db)
    assert counts["failed"] == 0
    assert counts["changed"] >= 2
    assert _plan(api, users[0][0])["plan"] == "free"
    assert _plan(api, users[1][0])["plan"] == "free"
    assert _plan(api, users[2][0])["plan"] == "pro"
