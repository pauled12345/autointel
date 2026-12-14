import uuid
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from database.database import get_db
from models.notification import DeviceToken, Notification, NotificationSettings
from models.user import User
from services import notification_service
from services.auth_service import get_current_user

router = APIRouter(prefix="/notifications", tags=["notifications"])

# A phone install has one token; this stops one account collecting thousands.
MAX_DEVICES_PER_USER = 10


class DeviceIn(BaseModel):
    token: str = Field(min_length=20, max_length=4096)
    platform: Literal["android", "ios", "web"] = "android"


class SettingsBody(BaseModel):
    maintenance_reminders: bool = True
    critical_alerts: bool = True
    fuel_tips: bool = False


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: str
    title: str
    body: str
    severity: str
    created_at: datetime
    read: bool


def _out(n: Notification) -> NotificationOut:
    return NotificationOut(
        id=n.id, kind=n.kind, title=n.title, body=n.body, severity=n.severity,
        created_at=n.created_at, read=n.read_at is not None,
    )


@router.post("/devices", status_code=204)
def register_device(body: DeviceIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Saves this phone's FCM token. A token moves to whoever signed in last on
    that phone, so a shared phone never gets the previous driver's alerts."""
    row = db.get(DeviceToken, body.token)
    if row is None:
        row = DeviceToken(token=body.token, user_id=user.id, platform=body.platform)
        db.add(row)
    else:
        row.user_id = user.id
        row.platform = body.platform
        row.updated_at = datetime.now(timezone.utc)
    db.flush()
    extra = (
        db.query(DeviceToken)
        .filter(DeviceToken.user_id == user.id)
        .order_by(DeviceToken.updated_at.desc())
        .offset(MAX_DEVICES_PER_USER)
        .all()
    )
    for old in extra:
        db.delete(old)
    db.commit()
    return Response(status_code=204)


@router.delete("/devices/{token}", status_code=204)
def unregister_device(token: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Called on sign-out. Only removes the token if it is this user's."""
    db.query(DeviceToken).filter(DeviceToken.token == token, DeviceToken.user_id == user.id).delete()
    db.commit()
    return Response(status_code=204)


@router.get("/settings", response_model=SettingsBody)
def read_settings(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    s = notification_service.get_settings(db, user.id)
    return SettingsBody(
        maintenance_reminders=s.maintenance_reminders, critical_alerts=s.critical_alerts, fuel_tips=s.fuel_tips
    )


@router.put("/settings", response_model=SettingsBody)
def save_settings(body: SettingsBody, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = db.get(NotificationSettings, user.id)
    if row is None:
        row = NotificationSettings(user_id=user.id)
        db.add(row)
    row.maintenance_reminders = body.maintenance_reminders
    row.critical_alerts = body.critical_alerts
    row.fuel_tips = body.fuel_tips
    db.commit()
    return body


@router.get("/", response_model=list[NotificationOut])
def list_notifications(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = (
        db.query(Notification)
        .filter(Notification.user_id == user.id)
        .order_by(Notification.created_at.desc())
        .limit(50)
        .all()
    )
    return [_out(n) for n in rows]


@router.post("/read-all", status_code=204)
def mark_all_read(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    db.query(Notification).filter(
        Notification.user_id == user.id, Notification.read_at.is_(None)
    ).update({Notification.read_at: datetime.now(timezone.utc)}, synchronize_session=False)
    db.commit()
    return Response(status_code=204)


@router.post("/{notification_id}/read", status_code=204)
def mark_read(notification_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    note = db.get(Notification, notification_id)
    if note is None or note.user_id != user.id:
        raise HTTPException(status_code=404, detail="Notification not found")
    if note.read_at is None:
        note.read_at = datetime.now(timezone.utc)
        db.commit()
    return Response(status_code=204)
