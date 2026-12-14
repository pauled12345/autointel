"""Push notifications: devices, settings, inbox, fault alerts, reminders.
FCM is faked; nothing reaches Firebase."""

import json
import uuid
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from database.database import SessionLocal
from main import app
from models.maintenance import MaintenanceLog
from models.notification import DeviceToken, Notification
from services import llm_service, notification_service
from utils.config import settings

TOKEN = "fcm-token-" + "a" * 40


class FakeFcm:
    def __init__(self):
        self.sent = []
        self.dead: set[str] = set()
        self.down = False

    def __call__(self, tokens, title, body, data):
        if self.down:
            raise RuntimeError("FCM unreachable")
        self.sent.append({"tokens": list(tokens), "title": title, "body": body, "data": data})
        return [(False, "UNREGISTERED") if t in self.dead else (True, None) for t in tokens]


class SevereClient:
    severity = "critical"

    def explain(self, prompt, system_prompt):
        return json.dumps(
            {
                "plain_explanation": "Engine misfire.",
                "likely_causes": ["coil"],
                "severity": SevereClient.severity,
                "recommended_action": "Stop driving and get it checked.",
            }
        )

    def chat(self, messages, system_prompt):
        return "ok"


@pytest.fixture
def fcm(monkeypatch):
    fake = FakeFcm()
    monkeypatch.setattr(notification_service, "_send_multicast", fake)
    return fake


@pytest.fixture
def api(monkeypatch, firebase, fcm):
    monkeypatch.setattr(settings, "rag_enabled", False)
    monkeypatch.setattr(settings, "beta_all_pro", True)
    monkeypatch.setattr(settings, "ai_diagnosis_daily_limit", 0)
    monkeypatch.setattr(llm_service, "get_llm_client", lambda: SevereClient())
    SevereClient.severity = "critical"
    with TestClient(app) as client:
        client.firebase = firebase
        yield client


def _user(api):
    return api.firebase.headers(email=f"n-{uuid.uuid4().hex[:8]}@example.com")


def _vehicle(api, headers):
    return api.post("/vehicles/", headers=headers, json={"make": "Toyota", "model": "Vitz", "year": 2012}).json()


def _report(api, headers, vehicle, code="P0301"):
    session = api.post("/diagnostics/sessions", headers=headers, json={"vehicle_id": vehicle["id"]}).json()["id"]
    response = api.post("/diagnostics/fault-codes", headers=headers, json={"session_id": session, "code": code})
    assert response.status_code == 200
    return response


def _register(api, headers, token=TOKEN):
    assert api.post("/notifications/devices", headers=headers, json={"token": token}).status_code == 204


def test_critical_fault_pushes_and_lands_in_the_inbox(api, fcm):
    headers = _user(api)
    _register(api, headers)
    _report(api, headers, _vehicle(api, headers))

    assert len(fcm.sent) == 1
    assert fcm.sent[0]["tokens"] == [TOKEN]
    assert "P0301 on 2012 Toyota Vitz" in fcm.sent[0]["body"]
    assert fcm.sent[0]["data"]["kind"] == "fault"

    inbox = api.get("/notifications/", headers=headers).json()
    assert [n["title"] for n in inbox] == ["Stop and check your car"]
    assert inbox[0]["read"] is False


def test_medium_faults_do_not_alert(api, fcm):
    SevereClient.severity = "medium"
    headers = _user(api)
    _register(api, headers)
    _report(api, headers, _vehicle(api, headers))
    assert fcm.sent == []
    assert api.get("/notifications/", headers=headers).json() == []


def test_turning_alerts_off_is_respected(api, fcm):
    headers = _user(api)
    _register(api, headers)
    body = {"maintenance_reminders": True, "critical_alerts": False, "fuel_tips": False}
    assert api.put("/notifications/settings", headers=headers, json=body).json() == body
    assert api.get("/notifications/settings", headers=headers).json() == body
    _report(api, headers, _vehicle(api, headers))
    assert fcm.sent == []


def test_default_settings(api):
    assert api.get("/notifications/settings", headers=_user(api)).json() == {
        "maintenance_reminders": True,
        "critical_alerts": True,
        "fuel_tips": False,
    }


def test_push_failure_never_fails_the_scan(api, fcm):
    fcm.down = True
    headers = _user(api)
    _register(api, headers)
    _report(api, headers, _vehicle(api, headers))
    assert len(api.get("/notifications/", headers=headers).json()) == 1


def test_dead_tokens_are_removed(api, fcm):
    headers = _user(api)
    dead = "fcm-token-" + "d" * 40
    _register(api, headers)
    _register(api, headers, dead)
    fcm.dead.add(dead)
    _report(api, headers, _vehicle(api, headers))
    with SessionLocal() as db:
        assert db.get(DeviceToken, dead) is None
        assert db.get(DeviceToken, TOKEN) is not None


def test_a_shared_phone_token_moves_to_the_new_driver(api, fcm):
    first, second = _user(api), _user(api)
    _register(api, first)
    _register(api, second)
    _report(api, first, _vehicle(api, first))
    assert fcm.sent == []  # the phone now belongs to the second driver


def test_unregister_only_removes_your_own_token(api):
    owner, other = _user(api), _user(api)
    _register(api, owner)
    assert api.delete(f"/notifications/devices/{TOKEN}", headers=other).status_code == 204
    with SessionLocal() as db:
        assert db.get(DeviceToken, TOKEN) is not None
    api.delete(f"/notifications/devices/{TOKEN}", headers=owner)
    with SessionLocal() as db:
        assert db.get(DeviceToken, TOKEN) is None


def test_device_tokens_are_capped_per_user(api):
    headers = _user(api)
    for i in range(12):
        _register(api, headers, f"fcm-token-{i:02d}-" + "x" * 30)
    me = api.get("/auth/me", headers=headers).json()["id"]
    with SessionLocal() as db:
        assert db.query(DeviceToken).filter(DeviceToken.user_id == uuid.UUID(me)).count() == 10


def test_mark_read_and_read_all(api):
    headers = _user(api)
    vehicle = _vehicle(api, headers)
    _report(api, headers, vehicle, "P0301")
    _report(api, headers, vehicle, "P0302")
    inbox = api.get("/notifications/", headers=headers).json()
    assert api.post(f"/notifications/{inbox[0]['id']}/read", headers=headers).status_code == 204
    assert sum(n["read"] for n in api.get("/notifications/", headers=headers).json()) == 1
    assert api.post("/notifications/read-all", headers=headers).status_code == 204
    assert all(n["read"] for n in api.get("/notifications/", headers=headers).json())


def test_cannot_touch_someone_elses_notification(api):
    owner, other = _user(api), _user(api)
    _report(api, owner, _vehicle(api, owner))
    note_id = api.get("/notifications/", headers=owner).json()[0]["id"]
    assert api.post(f"/notifications/{note_id}/read", headers=other).status_code == 404
    assert api.get("/notifications/", headers=other).json() == []


def test_overdue_maintenance_reminder_goes_out_once(api, fcm):
    headers = _user(api)
    _register(api, headers)
    vehicle = _vehicle(api, headers)
    today = date(2026, 12, 14)
    with SessionLocal() as db:
        db.add(MaintenanceLog(vehicle_id=uuid.UUID(vehicle["id"]), type="oil_change", performed_at=today - timedelta(days=200)))
        db.add(MaintenanceLog(vehicle_id=uuid.UUID(vehicle["id"]), type="tire_rotation", performed_at=today - timedelta(days=30)))
        db.commit()
        assert notification_service.send_due_maintenance_reminders(db, today) == 1
        assert notification_service.send_due_maintenance_reminders(db, today) == 0  # not twice
    assert fcm.sent[-1]["data"]["kind"] == "maintenance"
    assert "oil and filter change on Toyota Vitz" in fcm.sent[-1]["body"]


def test_newer_service_clears_the_reminder(api, fcm):
    headers = _user(api)
    vehicle = _vehicle(api, headers)
    today = date(2026, 12, 14)
    with SessionLocal() as db:
        db.add(MaintenanceLog(vehicle_id=uuid.UUID(vehicle["id"]), type="oil_change", performed_at=today - timedelta(days=400)))
        db.add(MaintenanceLog(vehicle_id=uuid.UUID(vehicle["id"]), type="oil_change", performed_at=today - timedelta(days=10)))
        db.commit()
        assert notification_service.send_due_maintenance_reminders(db, today) == 0


def test_deleting_the_account_removes_notifications_and_devices(api):
    headers = _user(api)
    _register(api, headers)
    _report(api, headers, _vehicle(api, headers))
    api.put("/notifications/settings", headers=headers, json={"critical_alerts": True})
    me = uuid.UUID(api.get("/auth/me", headers=headers).json()["id"])
    assert api.delete("/auth/me", headers=headers).status_code == 204
    with SessionLocal() as db:
        assert db.query(Notification).filter(Notification.user_id == me).count() == 0
        assert db.query(DeviceToken).filter(DeviceToken.user_id == me).count() == 0


def test_sign_out_everywhere_stops_pushes(api, fcm):
    headers = _user(api)
    _register(api, headers)
    assert api.post("/auth/sign-out-everywhere", headers=headers).status_code == 204
    with SessionLocal() as db:
        assert db.get(DeviceToken, TOKEN) is None
