"""Fixes from the 2026-12-18 review: input limits, the AI time budget, and
production defaults on Render."""

import uuid

import pytest
from fastapi.testclient import TestClient

from ai import resilience
from main import app
from utils.config import Settings, settings


@pytest.fixture
def api(firebase):
    with TestClient(app) as client:
        client.firebase = firebase
        yield client


def _login(api) -> dict:
    headers = api.firebase.headers(email=f"driver-{uuid.uuid4().hex[:8]}@example.com")
    assert api.get("/auth/me", headers=headers).status_code == 200
    return headers


def _vehicle(api, headers) -> str:
    r = api.post("/vehicles/", headers=headers, json={"make": "Toyota", "model": "Fielder", "year": 2012})
    assert r.status_code == 200, r.text
    return r.json()["id"]


@pytest.mark.parametrize(
    "body",
    [
        {"make": "T" * 61, "model": "Fielder", "year": 2012},
        {"make": "", "model": "Fielder", "year": 2012},
        {"make": "Toyota", "model": "Fielder", "year": 1800},
        {"make": "Toyota", "model": "Fielder", "year": 2012, "nickname": "n" * 61},
        {"make": "Toyota", "model": "Fielder", "year": 2012, "vin": "V" * 33},
    ],
)
def test_vehicle_input_is_limited(api, body):
    assert api.post("/vehicles/", headers=_login(api), json=body).status_code == 422


def test_service_and_fuel_input_is_limited(api):
    headers = _login(api)
    vid = _vehicle(api, headers)
    service = {"vehicle_id": vid, "type": "oil_change", "performed_at": "2026-12-01"}
    assert api.post("/maintenance/", headers=headers, json=service).status_code == 200
    for bad in ({"notes": "x" * 2001}, {"type": "t" * 61}, {"cost": -1}, {"odometer": -5}):
        assert api.post("/maintenance/", headers=headers, json={**service, **bad}).status_code == 422

    fill = {"vehicle_id": vid, "liters_or_gallons": 40, "recorded_at": "2026-12-01"}
    assert api.post("/fuel/", headers=headers, json=fill).status_code == 200
    for bad in ({"liters_or_gallons": 0}, {"liters_or_gallons": 5000}, {"cost": -3}):
        assert api.post("/fuel/", headers=headers, json={**fill, **bad}).status_code == 422


def test_render_defaults_to_production(monkeypatch):
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.setenv("RENDER", "true")
    with pytest.raises(ValueError, match="FIREBASE_CREDENTIALS_JSON"):
        Settings(_env_file=None, firebase_credentials_path="/nope.json")


def test_local_defaults_to_development(monkeypatch):
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.delenv("RENDER", raising=False)
    assert Settings(_env_file=None).environment == "development"


def test_retries_stop_when_the_time_budget_is_spent(monkeypatch):
    monkeypatch.setattr(settings, "llm_max_retries", 2)
    monkeypatch.setattr(settings, "llm_retry_base_delay_s", 0)
    monkeypatch.setattr(settings, "llm_timeout_s", 30)
    monkeypatch.setattr(settings, "llm_total_budget_s", 55)
    clock = {"now": 0.0}
    monkeypatch.setattr(resilience.time, "monotonic", lambda: clock["now"])
    monkeypatch.setattr(resilience.time, "sleep", lambda s: None)
    calls = []

    def slow_timeout():
        calls.append(1)
        clock["now"] += 30  # each attempt runs into the 30 s timeout
        raise resilience.TransientError("timed out")

    breaker = resilience.CircuitBreaker(threshold=99, cooldown_s=1)
    with pytest.raises(resilience.ProviderUnavailable):
        resilience.call_with_retry(slow_timeout, breaker=breaker, label="test")
    # 30 s used; another 30 s attempt would end at 60 s, past the 55 s budget.
    assert len(calls) == 1


def test_quick_failures_are_still_retried(monkeypatch):
    monkeypatch.setattr(settings, "llm_max_retries", 2)
    monkeypatch.setattr(settings, "llm_retry_base_delay_s", 0)
    monkeypatch.setattr(resilience.time, "sleep", lambda s: None)
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise resilience.TransientError("429")
        return "ok"

    breaker = resilience.CircuitBreaker(threshold=99, cooldown_s=1)
    assert resilience.call_with_retry(flaky, breaker=breaker, label="test") == "ok"
    assert len(calls) == 3
