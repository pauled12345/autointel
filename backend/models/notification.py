"""Push notifications: the phones to reach, what the driver wants to hear
about, and an inbox of what was sent (also shown in the app's list).

Separate tables so ``create_all`` adds them to an existing database;
migration 0004 adds them for Alembic-managed databases.
"""

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, String, Uuid, func

from database.database import Base
from models.base_mixin import UUIDMixin


class DeviceToken(Base):
    __tablename__ = "device_tokens"

    # FCM registration tokens are unique per app install.
    token = Column(String(4096), primary_key=True)
    user_id = Column(Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    platform = Column(String(16), nullable=False, default="android")
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class NotificationSettings(Base):
    __tablename__ = "notification_settings"

    user_id = Column(Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    maintenance_reminders = Column(Boolean, nullable=False, default=True)
    critical_alerts = Column(Boolean, nullable=False, default=True)
    fuel_tips = Column(Boolean, nullable=False, default=False)


class Notification(Base, UUIDMixin):
    __tablename__ = "notifications"

    user_id = Column(Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = Column(String(16), nullable=False)  # fault | maintenance | fuel
    title = Column(String(120), nullable=False)
    body = Column(String(500), nullable=False)
    severity = Column(String(16), nullable=False, default="medium")
    # Stops the same reminder going out twice, e.g. "maintenance:<vehicle>:oil_change".
    ref = Column(String(200), nullable=True, index=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    read_at = Column(DateTime(timezone=True), nullable=True)
