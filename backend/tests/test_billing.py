"""Free vs Pro, and Google Play purchase verification (Google is faked)."""

import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from database.database import SessionLocal
from main import app
from models.entitlement import Entitlement
from services import entitlements, llm_service
from utils.config import settings


class CountingClient:
    calls = 0

    def explain(self, prompt, system_prompt):
        CountingClient.calls += 1
        return json.dumps({"plain_explanation": "AI text", "likely_causes": ["x"], "severity": "medium"})

    def chat(self, messages, system_prompt):
        CountingClient.calls += 1
        return "AI chat reply"


@pytest.fixture
def api(monkeypatch, firebase):
    monkeypatch.setattr(settings, "rag_enabled", True)
    monkeypatch.setattr(settings, "beta_all_pro", False)
    monkeypatch.setattr(llm_service, "get_llm_client", lambda: CountingClient())
    CountingClient.calls = 0
    with TestClient(app) as client:
        client.firebase = firebase
        yield client


def _user(api) -> dict:
    return api.firebase.headers(email=f"u-{uuid.uuid4().hex[:8]}@example.com")


def _session(api, headers) -> str:
    vehicle = api.post("/vehicles/", headers=headers, json={"make": "Toyota", "model": "Vitz", "year": 2012}).json()
    return api.post("/diagnostics/sessions", headers=headers, json={"vehicle_id": vehicle["id"]}).json()["id"]


def _fake_google(monkeypatch, *, state="SUBSCRIPTION_STATE_ACTIVE", days=30, product="autointel_pro_monthly"):
    expiry = (datetime.now(timezone.utc) + timedelta(days=days)).isoformat().replace("+00:00", "Z")
    monkeypatch.setattr(
        entitlements,
        "_fetch_subscription",
        lambda token: {"subscriptionState": state, "lineItems": [{"productId": product, "expiryTime": expiry}]},
    )


def test_free_user_gets_a_cited_answer_without_any_llm_call(api):
    headers = _user(api)
    fault = api.post(
        "/diagnostics/fault-codes", headers=headers, json={"session_id": _session(api, headers), "code": "P0420"}
    )
    assert fault.status_code == 200
    diagnosis = json.loads(fault.json()["ai_explanation"])

    assert diagnosis["tier"] == "free"
    assert diagnosis["sources"][0]["citation"].startswith("OBDex P0420")
    assert diagnosis["likely_causes"]
    assert CountingClient.calls == 0


def test_free_user_unknown_code_is_honest(api):
    headers = _user(api)
    fault = api.post(
        "/diagnostics/fault-codes", headers=headers, json={"session_id": _session(api, headers), "code": "P1234"}
    )
    diagnosis = json.loads(fault.json()["ai_explanation"])
    assert diagnosis["confidence"] == "low" and diagnosis["likely_causes"] == []


def test_free_user_chat_asks_for_upgrade(api):
    response = api.post("/chat/", headers=_user(api), json={"messages": [{"role": "user", "content": "hi"}]})
    assert response.status_code == 402
    assert CountingClient.calls == 0


def test_plan_defaults_to_free(api):
    assert api.get("/billing/plan", headers=_user(api)).json()["plan"] == "free"


def test_billing_fails_closed_when_not_configured(api, monkeypatch):
    monkeypatch.setattr(settings, "play_service_account_json", "")
    response = api.post(
        "/billing/play/verify",
        headers=_user(api),
        json={"product_id": "autointel_pro_monthly", "purchase_token": "token-" + "x" * 20},
    )
    assert response.status_code == 503


def test_verified_purchase_unlocks_pro(api, monkeypatch):
    _fake_google(monkeypatch)
    headers = _user(api)
    verified = api.post(
        "/billing/play/verify",
        headers=headers,
        json={"product_id": "autointel_pro_monthly", "purchase_token": "token-" + uuid.uuid4().hex},
    )
    assert verified.status_code == 200, verified.text
    assert verified.json()["plan"] == "pro"

    fault = api.post(
        "/diagnostics/fault-codes", headers=headers, json={"session_id": _session(api, headers), "code": "P0171"}
    )
    assert json.loads(fault.json()["ai_explanation"])["tier"] == "pro"
    assert CountingClient.calls == 1
    assert api.post("/chat/", headers=headers, json={"messages": [{"role": "user", "content": "hi"}]}).status_code == 200


@pytest.mark.parametrize(
    "google",
    [
        {"state": "SUBSCRIPTION_STATE_EXPIRED"},
        {"state": "SUBSCRIPTION_STATE_PENDING"},
        {"days": -1},
        {"product": "some_other_product"},
    ],
    ids=["expired-state", "pending", "past-expiry", "wrong-product"],
)
def test_inactive_purchases_do_not_unlock(api, monkeypatch, google):
    _fake_google(monkeypatch, **google)
    headers = _user(api)
    response = api.post(
        "/billing/play/verify",
        headers=headers,
        json={"product_id": "autointel_pro_monthly", "purchase_token": "token-" + uuid.uuid4().hex},
    )
    assert response.status_code == 402
    assert api.get("/billing/plan", headers=headers).json()["plan"] == "free"


def test_unknown_product_id_is_rejected_before_calling_google(api, monkeypatch):
    monkeypatch.setattr(entitlements, "_fetch_subscription", lambda token: pytest.fail("must not call Google"))
    response = api.post(
        "/billing/play/verify",
        headers=_user(api),
        json={"product_id": "free_money", "purchase_token": "token-" + "y" * 20},
    )
    assert response.status_code == 402


def test_one_purchase_cannot_unlock_two_accounts(api, monkeypatch):
    _fake_google(monkeypatch)
    token = "token-" + uuid.uuid4().hex
    body = {"product_id": "autointel_pro_monthly", "purchase_token": token}
    assert api.post("/billing/play/verify", headers=_user(api), json=body).status_code == 200
    assert api.post("/billing/play/verify", headers=_user(api), json=body).status_code == 402


def _subscribe(api, monkeypatch) -> dict:
    """A Pro user whose stored subscription has just passed its expiry, as
    happens every month before Google's renewal is seen."""
    _fake_google(monkeypatch)
    headers = _user(api)
    body = {"product_id": "autointel_pro_monthly", "purchase_token": "token-" + uuid.uuid4().hex}
    assert api.post("/billing/play/verify", headers=headers, json=body).status_code == 200
    with SessionLocal() as db:
        row = db.query(Entitlement).filter(Entitlement.purchase_token == body["purchase_token"]).one()
        row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
        row.updated_at = datetime.now(timezone.utc) - timedelta(days=30)
        db.commit()
    return headers


def _count_google_calls(monkeypatch, response: dict) -> list:
    calls = []

    def fetch(token):
        calls.append(token)
        return response

    monkeypatch.setattr(entitlements, "_fetch_subscription", fetch)
    return calls


def _google_response(*, state="SUBSCRIPTION_STATE_ACTIVE", days=30) -> dict:
    expiry = (datetime.now(timezone.utc) + timedelta(days=days)).isoformat().replace("+00:00", "Z")
    return {"subscriptionState": state, "lineItems": [{"productId": "autointel_pro_monthly", "expiryTime": expiry}]}


def test_monthly_renewal_keeps_pro_without_a_restore(api, monkeypatch):
    headers = _subscribe(api, monkeypatch)
    calls = _count_google_calls(monkeypatch, _google_response(days=31))

    plan = api.get("/billing/plan", headers=headers).json()

    assert plan["plan"] == "pro"
    assert datetime.fromisoformat(plan["expires_at"]) > datetime.now(timezone.utc) + timedelta(days=30)
    assert len(calls) == 1
    # The new expiry is stored: later requests don't ask Google again.
    assert api.get("/billing/plan", headers=headers).json()["plan"] == "pro"
    assert len(calls) == 1


@pytest.mark.parametrize("state", ["SUBSCRIPTION_STATE_EXPIRED", "SUBSCRIPTION_STATE_ON_HOLD"])
def test_ended_subscription_drops_to_free_and_is_not_rechecked_every_request(api, monkeypatch, state):
    headers = _subscribe(api, monkeypatch)
    calls = _count_google_calls(monkeypatch, _google_response(state=state))

    assert api.get("/billing/plan", headers=headers).json()["plan"] == "free"
    assert api.get("/billing/plan", headers=headers).json()["plan"] == "free"
    assert len(calls) == 1  # the second request waits for the next check window


def test_lapsed_subscription_is_rechecked_after_the_window(api, monkeypatch):
    headers = _subscribe(api, monkeypatch)
    _count_google_calls(monkeypatch, _google_response(state="SUBSCRIPTION_STATE_EXPIRED"))
    assert api.get("/billing/plan", headers=headers).json()["plan"] == "free"

    # An hour later the driver fixed their payment method and Play recovered it.
    user_id = uuid.UUID(api.get("/auth/me", headers=headers).json()["id"])
    with SessionLocal() as db:
        row = db.get(Entitlement, user_id)
        row.updated_at = datetime.now(timezone.utc) - entitlements.RECHECK_LAPSED_AFTER - timedelta(minutes=1)
        db.commit()
    _count_google_calls(monkeypatch, _google_response(days=30))
    assert api.get("/billing/plan", headers=headers).json()["plan"] == "pro"


def test_recheck_fails_closed_when_google_is_unreachable(api, monkeypatch):
    headers = _subscribe(api, monkeypatch)

    def down(token):
        raise RuntimeError("network down")

    monkeypatch.setattr(entitlements, "_fetch_subscription", down)
    assert api.get("/billing/plan", headers=headers).json()["plan"] == "free"
    chat = api.post("/chat/", headers=headers, json={"messages": [{"role": "user", "content": "hi"}]})
    assert chat.status_code == 402


def test_manual_grants_are_never_sent_to_google(api, monkeypatch):
    monkeypatch.setattr(entitlements, "_fetch_subscription", lambda token: pytest.fail("must not call Google"))
    headers = _user(api)
    user_id = api.get("/auth/me", headers=headers).json()["id"]
    with SessionLocal() as db:
        db.add(Entitlement(
            user_id=uuid.UUID(user_id), plan="pro", source="manual",
            expires_at=datetime.now(timezone.utc) - timedelta(days=1),
        ))
        db.commit()
    assert api.get("/billing/plan", headers=headers).json()["plan"] == "free"


def test_beta_switch_gives_everyone_pro(api, monkeypatch):
    monkeypatch.setattr(settings, "beta_all_pro", True)
    plan = api.get("/billing/plan", headers=_user(api)).json()
    assert plan == {"plan": "pro", "expires_at": None, "reason": "beta"}
