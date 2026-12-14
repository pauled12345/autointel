"""Sends push notifications through Firebase Cloud Messaging (FCM) and keeps
an inbox copy the app lists on its Notifications screen.

Sending never breaks the request that caused it: a failed push is logged and
the inbox row is still saved. Tokens FCM reports as gone are deleted.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from models.maintenance import MaintenanceLog
from models.notification import DeviceToken, Notification, NotificationSettings
from models.vehicle import Vehicle
from services import firebase_service

logger = logging.getLogger(__name__)

# Which setting controls each kind of notification.
_SETTING_FOR_KIND = {
    "fault": "critical_alerts",
    "maintenance": "maintenance_reminders",
    "fuel": "fuel_tips",
}

# How often each service is due, in days, when the app records it.
MAINTENANCE_INTERVAL_DAYS = {
    "oil_change": 180,
    "tire_rotation": 180,
    "brake_pads": 365,
}
_MAINTENANCE_LABELS = {
    "oil_change": "oil and filter change",
    "tire_rotation": "tire rotation",
    "brake_pads": "brake pad check",
}
# Don't repeat the same overdue reminder more often than this.
REMINDER_REPEAT_DAYS = 14


@dataclass
class SendResult:
    sent: int = 0
    failed: int = 0
    removed_tokens: int = 0


def get_settings(db: Session, user_id) -> NotificationSettings:
    row = db.get(NotificationSettings, user_id)
    if row is None:
        row = NotificationSettings(
            user_id=user_id, maintenance_reminders=True, critical_alerts=True, fuel_tips=False
        )
    return row


def wants(db: Session, user_id, kind: str) -> bool:
    return bool(getattr(get_settings(db, user_id), _SETTING_FOR_KIND[kind]))


# --- thin SDK wrapper (replaced in tests) ----------------------------------


def _send_multicast(tokens: list[str], title: str, body: str, data: dict[str, str]):
    """Returns one (ok, error_code) pair per token."""
    from firebase_admin import messaging

    firebase_service._ensure_app()
    message = messaging.MulticastMessage(
        tokens=tokens,
        notification=messaging.Notification(title=title, body=body),
        data=data,
        android=messaging.AndroidConfig(priority="high"),
    )
    response = messaging.send_each_for_multicast(message)
    results = []
    for r in response.responses:
        if r.success:
            results.append((True, None))
        else:
            code = getattr(r.exception, "code", None) or type(r.exception).__name__
            results.append((False, str(code)))
    return results


# Codes that mean the token will never work again.
_DEAD_TOKEN_CODES = {"UNREGISTERED", "NOT_FOUND", "UnregisteredError", "SenderIdMismatchError", "SENDER_ID_MISMATCH"}


def push(db: Session, user_id, title: str, body: str, data: dict[str, str]) -> SendResult:
    tokens = [t.token for t in db.query(DeviceToken).filter(DeviceToken.user_id == user_id).all()]
    result = SendResult()
    if not tokens:
        return result
    try:
        outcomes = _send_multicast(tokens, title, body, data)
    except Exception as exc:  # no credentials, network, quota...
        logger.warning("Push to user %s failed: %s", user_id, exc)
        result.failed = len(tokens)
        return result
    dead = []
    for token, (ok, code) in zip(tokens, outcomes):
        if ok:
            result.sent += 1
        else:
            result.failed += 1
            if code in _DEAD_TOKEN_CODES:
                dead.append(token)
    if dead:
        db.query(DeviceToken).filter(DeviceToken.token.in_(dead)).delete(synchronize_session=False)
        db.commit()
        result.removed_tokens = len(dead)
    return result


def notify(
    db: Session,
    user_id,
    *,
    kind: str,
    title: str,
    body: str,
    severity: str = "medium",
    ref: str | None = None,
) -> Notification | None:
    """Saves an inbox entry and pushes it, if the driver wants this kind.
    Returns None when their settings turn this kind off."""
    if not wants(db, user_id, kind):
        return None
    note = Notification(
        user_id=user_id, kind=kind, title=title[:120], body=body[:500], severity=severity, ref=ref
    )
    db.add(note)
    db.commit()
    db.refresh(note)
    push(
        db,
        user_id,
        note.title,
        note.body,
        {"id": str(note.id), "kind": kind, "severity": severity},
    )
    return note


# --- triggers ----------------------------------------------------------------


def alert_fault_code(db: Session, user_id, vehicle: Vehicle, code: str, diagnosis: dict) -> Notification | None:
    """High or critical fault codes get an alert; others don't."""
    severity = diagnosis.get("severity")
    if severity not in ("high", "critical"):
        return None
    name = " ".join(str(p) for p in (vehicle.year, vehicle.make, vehicle.model) if p) or "your car"
    action = (diagnosis.get("recommended_action") or "").strip()
    body = f"{code} on {name}. " + (action or "Open AutoIntel for what to do next.")
    title = "Stop and check your car" if severity == "critical" else "Serious fault found"
    return notify(db, user_id, kind="fault", title=title, body=body, severity=severity, ref=f"fault:{vehicle.id}:{code}")


def send_due_maintenance_reminders(db: Session, today: date | None = None) -> int:
    """Reminds drivers whose last recorded service is past its interval.
    Run once a day (see scripts/send_reminders.py). Returns how many went out."""
    today = today or datetime.now(timezone.utc).date()
    latest = (
        db.query(
            MaintenanceLog.vehicle_id,
            MaintenanceLog.type,
            func.max(MaintenanceLog.performed_at).label("last_done"),
        )
        .filter(MaintenanceLog.type.in_(list(MAINTENANCE_INTERVAL_DAYS)))
        .group_by(MaintenanceLog.vehicle_id, MaintenanceLog.type)
        .all()
    )
    sent = 0
    repeat_after = datetime.now(timezone.utc) - timedelta(days=REMINDER_REPEAT_DAYS)
    for vehicle_id, kind, last_done in latest:
        due = last_done + timedelta(days=MAINTENANCE_INTERVAL_DAYS[kind])
        if due > today:
            continue
        vehicle = db.get(Vehicle, vehicle_id)
        if vehicle is None:
            continue
        ref = f"maintenance:{vehicle_id}:{kind}:{last_done.isoformat()}"
        recent = (
            db.query(Notification)
            .filter(Notification.ref == ref, Notification.created_at >= repeat_after)
            .first()
        )
        if recent is not None:
            continue
        name = " ".join(str(p) for p in (vehicle.make, vehicle.model) if p) or "your car"
        label = _MAINTENANCE_LABELS.get(kind, kind.replace("_", " "))
        body = f"The last {label} on {name} was on {last_done:%d %b %Y}. It was due on {due:%d %b %Y}."
        if notify(
            db,
            vehicle.user_id,
            kind="maintenance",
            title=f"{label.capitalize()} due",
            body=body,
            severity="medium",
            ref=ref,
        ):
            sent += 1
    return sent
