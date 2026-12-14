"""entitlements and Firebase auth identities

Adds the two tables that were introduced after the baseline: ``entitlements``
(Google Play subscriptions) and ``auth_identities`` (Firebase account ->
AutoIntel user). Like 0001, each table is created only when absent, so a
database that ``create_all`` already touched upgrades cleanly.

Revision ID: 0002_entitlements_auth
Revises: 0001_initial
Create Date: 2026-12-14
"""

from alembic import context, op
import sqlalchemy as sa

revision = "0002_entitlements_auth"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    if context.is_offline_mode():
        return False
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if not _has_table("entitlements"):
        op.create_table(
            "entitlements",
            sa.Column("user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("plan", sa.String(), nullable=False, server_default="free"),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("source", sa.String(), nullable=True),
            sa.Column("product_id", sa.String(), nullable=True),
            sa.Column("purchase_token", sa.String(), nullable=True, unique=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )

    if not _has_table("auth_identities"):
        op.create_table(
            "auth_identities",
            sa.Column("firebase_uid", sa.String(128), primary_key=True),
            sa.Column("user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("provider", sa.String(64), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )
    op.execute("CREATE INDEX IF NOT EXISTS ix_auth_identities_user_id ON auth_identities (user_id)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_auth_identities_user_id")
    for table in ("auth_identities", "entitlements"):
        if _has_table(table):
            op.drop_table(table)
