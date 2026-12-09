"""Free vs Pro, and Google Play purchase verification (Google is faked)."""

import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from main import app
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
def api(monkeypatch):
    monkeypatch.setattr(settings, "rag_enabled", True)
    monkeypatch.setattr(settings, "beta_all_pro", False)
    monkeypatch.setattr(llm_service, "get_llm_client", lambda: CountingClient())
    CountingClient.calls = 0
    with TestClient(app) as client:
        yield client


def _user(api) -> dict:
    email = f"u-{uuid.uuid4().hex[:8]}@example.com"
    token = api.post("/auth/register", json={"email": email, "password": "pw-1234567"}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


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


def test_beta_switch_gives_everyone_pro(api, monkeypatch):
    monkeypatch.setattr(settings, "beta_all_pro", True)
    plan = api.get("/billing/plan", headers=_user(api)).json()
    assert {key: plan[key] for key in ("plan", "expires_at", "reason")} == {
        "plan": "pro", "expires_at": None, "reason": "beta"}
