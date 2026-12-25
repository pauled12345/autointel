"""Deleting a car: it goes with all its data, and only its owner can do it."""

import uuid

import pytest
from fastapi.testclient import TestClient

from database.database import SessionLocal
from main import app
from models.diagnostic import DiagnosticSession, FaultCode, SensorReading
from models.fuel import FuelLog
from models.maintenance import MaintenanceLog
from models.vehicle import Vehicle


@pytest.fixture
def api(firebase):
    with TestClient(app) as client:
        client.firebase = firebase
        yield client


def _login(api) -> dict:
    headers = api.firebase.headers(email=f"driver-{uuid.uuid4().hex[:8]}@example.com")
    assert api.get("/auth/me", headers=headers).status_code == 200
    return headers


def _vehicle(api, headers, model="Fielder") -> str:
    r = api.post("/vehicles/", headers=headers, json={"make": "Toyota", "model": model, "year": 2012})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _fill_with_data(api, headers, vid) -> str:
    session = api.post("/diagnostics/sessions", headers=headers, json={"vehicle_id": vid})
    assert session.status_code == 200, session.text
    sid = session.json()["id"]
    code = api.post("/diagnostics/fault-codes", headers=headers, json={"session_id": sid, "code": "P0420"})
    assert code.status_code == 200, code.text
    reading = api.post(
        "/diagnostics/sensor-readings",
        headers=headers,
        json={"session_id": sid, "pid": "RPM", "value": 800, "unit": "rpm", "recorded_at": "2026-12-01T08:00:00Z"},
    )
    assert reading.status_code in (200, 201), reading.text
    service = {"vehicle_id": vid, "type": "oil_change", "performed_at": "2026-12-01"}
    assert api.post("/maintenance/", headers=headers, json=service).status_code == 200
    fill = {"vehicle_id": vid, "liters_or_gallons": 40, "recorded_at": "2026-12-01"}
    assert api.post("/fuel/", headers=headers, json=fill).status_code == 200
    return sid


def _counts(vid: str, sid: str) -> dict:
    vehicle_id, session_id = uuid.UUID(vid), uuid.UUID(sid)
    with SessionLocal() as db:
        return {
            "vehicle": db.query(Vehicle).filter(Vehicle.id == vehicle_id).count(),
            "sessions": db.query(DiagnosticSession).filter(DiagnosticSession.vehicle_id == vehicle_id).count(),
            "codes": db.query(FaultCode).filter(FaultCode.session_id == session_id).count(),
            "readings": db.query(SensorReading).filter(SensorReading.session_id == session_id).count(),
            "services": db.query(MaintenanceLog).filter(MaintenanceLog.vehicle_id == vehicle_id).count(),
            "fills": db.query(FuelLog).filter(FuelLog.vehicle_id == vehicle_id).count(),
        }


def test_delete_removes_the_car_and_everything_logged_for_it(api):
    headers = _login(api)
    vid = _vehicle(api, headers)
    keep = _vehicle(api, headers, model="Harrier")
    sid = _fill_with_data(api, headers, vid)
    assert all(n >= 1 for n in _counts(vid, sid).values())

    assert api.delete(f"/vehicles/{vid}", headers=headers).status_code == 204

    assert all(n == 0 for n in _counts(vid, sid).values())
    assert api.get(f"/vehicles/{vid}", headers=headers).status_code == 404
    assert [v["id"] for v in api.get("/vehicles/", headers=headers).json()] == [keep]


def test_cannot_delete_someone_elses_car(api):
    owner = _login(api)
    vid = _vehicle(api, owner)
    stranger = _login(api)

    assert api.delete(f"/vehicles/{vid}", headers=stranger).status_code == 404
    assert api.get(f"/vehicles/{vid}", headers=owner).status_code == 200


def test_delete_needs_sign_in_and_a_real_car(api):
    headers = _login(api)
    assert api.delete(f"/vehicles/{uuid.uuid4()}").status_code == 401
    assert api.delete(f"/vehicles/{uuid.uuid4()}", headers=headers).status_code == 404
