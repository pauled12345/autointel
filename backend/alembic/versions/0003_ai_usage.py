"""per-user daily AI usage counts

Revision ID: 0003_ai_usage
Revises: 0002_entitlements_auth
Create Date: 2026-12-14
"""

from alembic import context, op
import sqlalchemy as sa

revision = "0003_ai_usage"
down_revision = "0002_entitlements_auth"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    if context.is_offline_mode():
        return False
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if not _has_table("ai_usage"):
        op.create_table(
            "ai_usage",
            sa.Column("user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("day", sa.Date(), primary_key=True),
            sa.Column("kind", sa.String(16), primary_key=True),
            sa.Column("count", sa.Integer(), nullable=False, server_default="0"),
        )


def downgrade() -> None:
    if _has_table("ai_usage"):
        op.drop_table("ai_usage")
