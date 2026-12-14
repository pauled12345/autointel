"""push notifications: device tokens, settings, inbox

Revision ID: 0004_notifications
Revises: 0003_ai_usage
Create Date: 2026-12-14
"""

from alembic import context, op
import sqlalchemy as sa

revision = "0004_notifications"
down_revision = "0003_ai_usage"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    if context.is_offline_mode():
        return False
    return sa.inspect(op.get_bind()).has_table(name)


def _user_fk():
    return sa.ForeignKey("users.id", ondelete="CASCADE")


def upgrade() -> None:
    if not _has_table("device_tokens"):
        op.create_table(
            "device_tokens",
            sa.Column("token", sa.String(4096), primary_key=True),
            sa.Column("user_id", sa.Uuid(as_uuid=True), _user_fk(), nullable=False),
            sa.Column("platform", sa.String(16), nullable=False, server_default="android"),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )
        op.create_index("ix_device_tokens_user_id", "device_tokens", ["user_id"])
    if not _has_table("notification_settings"):
        op.create_table(
            "notification_settings",
            sa.Column("user_id", sa.Uuid(as_uuid=True), _user_fk(), primary_key=True),
            sa.Column("maintenance_reminders", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("critical_alerts", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("fuel_tips", sa.Boolean(), nullable=False, server_default=sa.false()),
        )
    if not _has_table("notifications"):
        op.create_table(
            "notifications",
            sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
            sa.Column("user_id", sa.Uuid(as_uuid=True), _user_fk(), nullable=False),
            sa.Column("kind", sa.String(16), nullable=False),
            sa.Column("title", sa.String(120), nullable=False),
            sa.Column("body", sa.String(500), nullable=False),
            sa.Column("severity", sa.String(16), nullable=False, server_default="medium"),
            sa.Column("ref", sa.String(200), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_notifications_user_id", "notifications", ["user_id"])
        op.create_index("ix_notifications_ref", "notifications", ["ref"])


def downgrade() -> None:
    for table in ("notifications", "notification_settings", "device_tokens"):
        if _has_table(table):
            op.drop_table(table)
