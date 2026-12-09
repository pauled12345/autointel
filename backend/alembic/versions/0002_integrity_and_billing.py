"""integrity, revocation and billing lifecycle

- users.token_version (token revocation)
- entitlements table (was only ever created by create_all), plus the
  subscription_state / last_verified_at columns for lifecycle tracking
- client_id idempotency keys on diagnostic sessions and sensor readings
- one row per (session, code) in fault_codes; existing duplicates are removed,
  keeping the earliest report
- indexes on every foreign key the API filters by

Tolerant of a database built by create_all: every step checks first.

Revision ID: 0002_integrity
Revises: 0001_initial
Create Date: 2026-12-09
"""

from alembic import context, op
import sqlalchemy as sa

revision = "0002_integrity"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def _inspector():
    return sa.inspect(op.get_bind())


def _has_table(name: str) -> bool:
    if context.is_offline_mode():
        return name != "entitlements"
    return _inspector().has_table(name)


def _has_column(table: str, column: str) -> bool:
    if context.is_offline_mode():
        return False
    return any(col["name"] == column for col in _inspector().get_columns(table))


def _add_column(table: str, column: sa.Column) -> None:
    if not _has_column(table, column.name):
        op.add_column(table, column)


_INDEXES = [
    # name, table, columns, unique
    ("ix_vehicles_user_id", "vehicles", ["user_id"], False),
    ("ix_diagnostic_sessions_vehicle_id", "diagnostic_sessions", ["vehicle_id"], False),
    ("uq_diagnostic_sessions_vehicle_client", "diagnostic_sessions", ["vehicle_id", "client_id"], True),
    ("ix_fault_codes_session_id", "fault_codes", ["session_id"], False),
    ("uq_fault_codes_session_code", "fault_codes", ["session_id", "code"], True),
    ("uq_sensor_readings_session_client", "sensor_readings", ["session_id", "client_id"], True),
    ("ix_sensor_readings_session_recorded", "sensor_readings", ["session_id", "recorded_at"], False),
    ("ix_maintenance_logs_vehicle_id", "maintenance_logs", ["vehicle_id"], False),
    ("ix_fuel_logs_vehicle_id", "fuel_logs", ["vehicle_id"], False),
]


def upgrade() -> None:
    _add_column("users", sa.Column("token_version", sa.Integer(), nullable=False, server_default="0"))

    if not _has_table("entitlements"):
        op.create_table(
            "entitlements",
            sa.Column(
                "user_id",
                sa.Uuid(as_uuid=True),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                primary_key=True,
            ),
            sa.Column("plan", sa.String(), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("source", sa.String(), nullable=True),
            sa.Column("product_id", sa.String(), nullable=True),
            sa.Column("purchase_token", sa.String(), nullable=True, unique=True),
            sa.Column("subscription_state", sa.String(), nullable=True),
            sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )
    else:
        _add_column("entitlements", sa.Column("subscription_state", sa.String(), nullable=True))
        _add_column("entitlements", sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=True))

    _add_column("diagnostic_sessions", sa.Column("client_id", sa.String(64), nullable=True))
    _add_column("sensor_readings", sa.Column("client_id", sa.String(64), nullable=True))

    # Make room for the (session_id, code) unique index: keep the first report
    # of each code in a session, drop exact repeats.
    op.execute(
        """
        DELETE FROM fault_codes WHERE id IN (
            SELECT id FROM (
                SELECT id, ROW_NUMBER() OVER (
                    PARTITION BY session_id, code ORDER BY created_at, id
                ) AS position
                FROM fault_codes
            ) ranked
            WHERE ranked.position > 1
        )
        """
    )

    for name, table, columns, unique in _INDEXES:
        keyword = "UNIQUE INDEX" if unique else "INDEX"
        op.execute(f"CREATE {keyword} IF NOT EXISTS {name} ON {table} ({', '.join(columns)})")


def downgrade() -> None:
    for name, _table, _columns, _unique in reversed(_INDEXES):
        op.execute(f"DROP INDEX IF EXISTS {name}")
    # The entitlements table and new columns are kept: dropping them would
    # throw away subscription records, and 0001 code ignores them.
