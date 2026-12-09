"""Diagnostic data integrity: ownership, idempotency, validation, invariants."""

import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from database.database import SessionLocal
from main import app
from models.diagnostic import DiagnosticSession, FaultCode, SensorReading
from services import llm_service, usage
from utils.config import settings


class FakeClient:
    calls = 0

    def explain(self, prompt, system_prompt):
        FakeClient.calls += 1
        # A model that "corrects" the code must not be able to change it.
        return json.dumps(
            {
                "plain_explanation": "Actually this is P0300, a random misfire.",
                "likely_causes": ["guess"],
                "severity": "low",
                "code": "P0300",
            }
        )


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setattr(settings, "rag_enabled", True)
    monkeypatch.setattr(settings, "beta_all_pro", True)
    monkeypatch.setattr(llm_service, "get_llm_client", lambda: FakeClient())
    FakeClient.calls = 0
    with TestClient(app) as client:
        yield client


def _user(api) -> dict:
    email = f"d-{uuid.uuid4().hex[:8]}@example.com"
    token = api.post("/auth/register", json={"email": email, "password": "pw-1234567"}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _vehicle(api, headers) -> str:
    response = api.post("/vehicles/", headers=headers, json={"make": "Toyota", "model": "Axio", "year": 2013})
    assert response.status_code == 200, response.text
    return response.json()["id"]


def _session(api, headers, **extra) -> str:
    response = api.post("/diagnostics/sessions", headers=headers, json={"vehicle_id": _vehicle(api, headers), **extra})
    assert response.status_code == 200, response.text
    return response.json()["id"]


def _reading(**overrides) -> dict:
    return {
        "pid": "RPM",
        "value": 850,
        "unit": "rpm",
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        **overrides,
    }


# --- fault codes ------------------------------------------------------------


def test_stored_code_is_what_the_vehicle_reported(api):
    headers = _user(api)
    session_id = _session(api, headers)
    stored = api.post("/diagnostics/fault-codes", headers=headers, json={"session_id": session_id, "code": " p0171 "})
    assert stored.status_code == 200
    assert stored.json()["code"] == "P0171"
    listed = api.get(f"/diagnostics/sessions/{session_id}/fault-codes", headers=headers).json()
    assert [fault["code"] for fault in listed] == ["P0171"]


def test_resubmitting_a_code_returns_the_same_record_without_an_llm_call(api):
    headers = _user(api)
    session_id = _session(api, headers)
    first = api.post("/diagnostics/fault-codes", headers=headers, json={"session_id": session_id, "code": "P0420"})
    second = api.post("/diagnostics/fault-codes", headers=headers, json={"session_id": session_id, "code": "p0420"})
    assert first.json()["id"] == second.json()["id"]
    assert FakeClient.calls == 1
    with SessionLocal() as db:
        assert db.query(FaultCode).filter(FaultCode.session_id == uuid.UUID(session_id)).count() == 1


def test_concurrent_duplicate_submissions_store_one_row(api):
    headers = _user(api)
    session_id = _session(api, headers)
    body = {"session_id": session_id, "code": "P0301"}
    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(lambda _: api.post("/diagnostics/fault-codes", headers=headers, json=body), range(4)))
    assert all(response.status_code == 200 for response in responses), [r.text for r in responses]
    assert len({response.json()["id"] for response in responses}) == 1
    with SessionLocal() as db:
        assert db.query(FaultCode).filter(FaultCode.session_id == uuid.UUID(session_id)).count() == 1


def test_cannot_report_into_someone_elses_session(api):
    owner = _user(api)
    session_id = _session(api, owner)
    intruder = _user(api)
    assert api.post("/diagnostics/fault-codes", headers=intruder, json={"session_id": session_id, "code": "P0171"}).status_code == 404
    assert api.post("/diagnostics/sensor-readings", headers=intruder, json={"session_id": session_id, **_reading()}).status_code == 404
    assert api.post("/diagnostics/sensor-readings/batch", headers=intruder, json={"session_id": session_id, "readings": [_reading()]}).status_code == 404
    assert api.post(f"/diagnostics/sessions/{session_id}/end", headers=intruder).status_code == 404
    assert FakeClient.calls == 0


def test_cannot_start_a_session_on_someone_elses_vehicle(api):
    owner = _user(api)
    vehicle_id = _vehicle(api, owner)
    intruder = _user(api)
    assert api.post("/diagnostics/sessions", headers=intruder, json={"vehicle_id": vehicle_id}).status_code == 404


def test_daily_cap_falls_back_to_the_free_answer(api, monkeypatch):
    monkeypatch.setattr(usage.diagnosis_limiter, "limit", 1)
    headers = _user(api)
    session_id = _session(api, headers)
    pro = api.post("/diagnostics/fault-codes", headers=headers, json={"session_id": session_id, "code": "P0171"})
    capped = api.post("/diagnostics/fault-codes", headers=headers, json={"session_id": session_id, "code": "P0420"})
    assert json.loads(pro.json()["ai_explanation"])["tier"] == "pro"
    assert json.loads(capped.json()["ai_explanation"])["tier"] == "free"
    assert FakeClient.calls == 1


# --- sessions ---------------------------------------------------------------


def test_session_start_is_idempotent_with_a_client_id(api):
    headers = _user(api)
    vehicle_id = _vehicle(api, headers)
    body = {"vehicle_id": vehicle_id, "client_id": "scan-0001-abcdef"}
    first = api.post("/diagnostics/sessions", headers=headers, json=body).json()
    second = api.post("/diagnostics/sessions", headers=headers, json=body).json()
    assert first["id"] == second["id"]
    assert api.post("/diagnostics/sessions", headers=headers, json={**body, "client_id": "bad id!"}).status_code == 422


def test_ending_twice_keeps_the_first_end_time(api):
    headers = _user(api)
    session_id = _session(api, headers)
    first = api.post(f"/diagnostics/sessions/{session_id}/end", headers=headers).json()["ended_at"]
    second = api.post(f"/diagnostics/sessions/{session_id}/end", headers=headers).json()["ended_at"]
    assert first == second


def test_abandoned_sessions_are_closed_when_a_new_one_starts(api):
    headers = _user(api)
    vehicle_id = _vehicle(api, headers)
    old_id = api.post("/diagnostics/sessions", headers=headers, json={"vehicle_id": vehicle_id}).json()["id"]
    long_ago = datetime.now(timezone.utc) - timedelta(days=2)
    with SessionLocal() as db:
        db.get(DiagnosticSession, uuid.UUID(old_id)).started_at = long_ago
        db.commit()
    api.post("/diagnostics/sessions", headers=headers, json={"vehicle_id": vehicle_id})
    with SessionLocal() as db:
        assert db.get(DiagnosticSession, uuid.UUID(old_id)).ended_at is not None


# --- sensor readings --------------------------------------------------------


@pytest.mark.parametrize(
    "name, expected",
    [("RPM", "RPM"), ("010C", "RPM"), ("Coolant Temp", "COOLANT_TEMP"), ("coolant_temp", "COOLANT_TEMP"),
     ("Fuel Economy", "FUEL_ECONOMY"), ("DERIVED_KM_L", "FUEL_ECONOMY")],
)
def test_pid_names_are_canonicalised(api, name, expected):
    headers = _user(api)
    session_id = _session(api, headers)
    value = {"RPM": 900, "COOLANT_TEMP": 85, "FUEL_ECONOMY": 14}[expected]
    response = api.post(
        "/diagnostics/sensor-readings", headers=headers,
        json={"session_id": session_id, **_reading(pid=name, value=value, unit=None)},
    )
    assert response.status_code == 200, response.text
    with SessionLocal() as db:
        assert db.query(SensorReading.pid).filter(SensorReading.session_id == uuid.UUID(session_id)).scalar() == expected


@pytest.mark.parametrize(
    "reading",
    [
        _reading(pid="NOT_A_PID"),
        _reading(value=-5),                       # RPM can't be negative
        _reading(value=20000),                    # beyond the J1979 formula
        _reading(pid="Coolant Temp", value=-41, unit="°C"),
        _reading(unit="km/h"),                    # wrong unit for RPM
        _reading(recorded_at=(datetime.now(timezone.utc) + timedelta(days=1)).isoformat()),
        _reading(recorded_at="1999-01-01T00:00:00Z"),
    ],
)
def test_invalid_readings_are_rejected(api, reading):
    headers = _user(api)
    session_id = _session(api, headers)
    response = api.post("/diagnostics/sensor-readings", headers=headers, json={"session_id": session_id, **reading})
    assert response.status_code == 422


def test_non_finite_values_are_rejected(api):
    headers = _user(api)
    session_id = _session(api, headers)
    body = '{"session_id": "%s", "pid": "RPM", "value": NaN, "recorded_at": "%s"}' % (
        session_id, datetime.now(timezone.utc).isoformat())
    response = api.post("/diagnostics/sensor-readings", headers={**headers, "Content-Type": "application/json"}, content=body)
    assert response.status_code == 422


def test_batch_upload_skips_readings_already_stored(api):
    headers = _user(api)
    session_id = _session(api, headers)
    readings = [_reading(client_id=f"reading-{index:04d}", value=800 + index) for index in range(5)]
    first = api.post("/diagnostics/sensor-readings/batch", headers=headers, json={"session_id": session_id, "readings": readings})
    assert first.json() == {"status": "ok", "stored": 5, "skipped": 0}
    # The app retries after a lost response, plus two new readings.
    retry = readings + [_reading(client_id="reading-0005"), _reading(client_id="reading-0006")]
    second = api.post("/diagnostics/sensor-readings/batch", headers=headers, json={"session_id": session_id, "readings": retry})
    assert second.json() == {"status": "ok", "stored": 2, "skipped": 5}
    with SessionLocal() as db:
        assert db.query(SensorReading).filter(SensorReading.session_id == uuid.UUID(session_id)).count() == 7


def test_batch_is_bounded(api):
    headers = _user(api)
    session_id = _session(api, headers)
    too_many = [_reading() for _ in range(501)]
    assert api.post("/diagnostics/sensor-readings/batch", headers=headers, json={"session_id": session_id, "readings": too_many}).status_code == 422
    assert api.post("/diagnostics/sensor-readings/batch", headers=headers, json={"session_id": session_id, "readings": []}).status_code == 422


def test_one_bad_reading_rejects_the_whole_batch(api):
    headers = _user(api)
    session_id = _session(api, headers)
    response = api.post(
        "/diagnostics/sensor-readings/batch", headers=headers,
        json={"session_id": session_id, "readings": [_reading(), _reading(value=-1)]},
    )
    assert response.status_code == 422
    with SessionLocal() as db:
        assert db.query(SensorReading).filter(SensorReading.session_id == uuid.UUID(session_id)).count() == 0


# --- vehicles and logs ------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        {"make": "", "model": "Fit", "year": 2015},
        {"make": "Honda", "model": "Fit", "year": 1800},
        {"make": "Honda", "model": "Fit", "year": 2015, "vin": "TOO-SHORT"},
        {"make": "Honda", "model": "Fit", "year": 2015, "vin": "1HGCM82633A00435O"},  # contains O
        {"make": "H" * 61, "model": "Fit", "year": 2015},
    ],
)
def test_vehicle_validation(api, body):
    assert api.post("/vehicles/", headers=_user(api), json=body).status_code == 422


def test_vin_is_normalised(api):
    response = api.post(
        "/vehicles/", headers=_user(api),
        json={"make": " Honda ", "model": "Fit", "year": 2015, "vin": "1hgcm82633a004352"},
    )
    assert response.status_code == 200
    assert response.json()["vin"] == "1HGCM82633A004352"
    assert response.json()["make"] == "Honda"


def test_fuel_log_rejects_zero_volume(api):
    headers = _user(api)
    vehicle_id = _vehicle(api, headers)
    body = {"vehicle_id": vehicle_id, "liters_or_gallons": 0, "recorded_at": "2026-12-01"}
    assert api.post("/fuel/", headers=headers, json=body).status_code == 422
