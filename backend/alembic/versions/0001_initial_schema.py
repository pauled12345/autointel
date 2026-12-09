"""initial schema

Creates the application tables plus the knowledge-base tables. This replaces
relying on ``Base.metadata.create_all()`` for production.

The migration is deliberately tolerant of an existing database: each table is
created only when absent, and every index uses IF NOT EXISTS. That lets a
database previously built by create_all adopt Alembic with
``alembic stamp head`` (or just run upgrade). New databases get everything.

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-06
"""

from alembic import context, op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


class Vector(sa.types.UserDefinedType):
    """pgvector column type, kept local so the migration has no new import."""

    cache_ok = True

    def __init__(self, dim: int):
        self.dim = dim

    def get_col_spec(self, **kw) -> str:
        return f"vector({self.dim})"


def _has_table(name: str) -> bool:
    # Offline (--sql) runs cannot inspect the database; assume a fresh one.
    if context.is_offline_mode():
        return False
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    bind = op.get_bind()

    if bind.dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    if not _has_table("users"):
        op.create_table(
            "users",
            sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
            sa.Column("email", sa.String(), nullable=False),
            sa.Column("password_hash", sa.String(), nullable=False),
            sa.Column("display_name", sa.String(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )

    if not _has_table("vehicles"):
        op.create_table(
            "vehicles",
            sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
            sa.Column("user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("make", sa.String(), nullable=False),
            sa.Column("model", sa.String(), nullable=False),
            sa.Column("year", sa.Integer(), nullable=False),
            sa.Column("vin", sa.String(), nullable=True),
            sa.Column("nickname", sa.String(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )

    if not _has_table("diagnostic_sessions"):
        op.create_table(
            "diagnostic_sessions",
            sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
            sa.Column("vehicle_id", sa.Uuid(as_uuid=True), sa.ForeignKey("vehicles.id"), nullable=False),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )

    if not _has_table("fault_codes"):
        op.create_table(
            "fault_codes",
            sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
            sa.Column("session_id", sa.Uuid(as_uuid=True), sa.ForeignKey("diagnostic_sessions.id"), nullable=False),
            sa.Column("code", sa.String(), nullable=False),
            sa.Column("raw_description", sa.String(), nullable=True),
            sa.Column("ai_explanation", sa.String(), nullable=True),
            sa.Column("severity", sa.String(), nullable=True),
            sa.Column("status", sa.String(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )

    if not _has_table("sensor_readings"):
        op.create_table(
            "sensor_readings",
            sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
            sa.Column("session_id", sa.Uuid(as_uuid=True), sa.ForeignKey("diagnostic_sessions.id"), nullable=False),
            sa.Column("pid", sa.String(), nullable=False),
            sa.Column("value", sa.Numeric(), nullable=False),
            sa.Column("unit", sa.String(), nullable=True),
            sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        )

    if not _has_table("maintenance_logs"):
        op.create_table(
            "maintenance_logs",
            sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
            sa.Column("vehicle_id", sa.Uuid(as_uuid=True), sa.ForeignKey("vehicles.id"), nullable=False),
            sa.Column("type", sa.String(), nullable=False),
            sa.Column("cost", sa.Numeric(), nullable=True),
            sa.Column("odometer", sa.Integer(), nullable=True),
            sa.Column("notes", sa.String(), nullable=True),
            sa.Column("performed_at", sa.Date(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )

    if not _has_table("fuel_logs"):
        op.create_table(
            "fuel_logs",
            sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
            sa.Column("vehicle_id", sa.Uuid(as_uuid=True), sa.ForeignKey("vehicles.id"), nullable=False),
            sa.Column("liters_or_gallons", sa.Numeric(), nullable=False),
            sa.Column("cost", sa.Numeric(), nullable=True),
            sa.Column("odometer", sa.Integer(), nullable=True),
            sa.Column("recorded_at", sa.Date(), nullable=False),
        )

    if not _has_table("kb_chunks"):
        op.create_table(
            "kb_chunks",
            sa.Column("id", sa.String(), primary_key=True),
            sa.Column("doc_type", sa.String(), nullable=False),
            sa.Column("code", sa.String(), nullable=True),
            sa.Column("system", sa.String(), nullable=True),
            sa.Column("make", sa.String(), nullable=True),
            sa.Column("model", sa.String(), nullable=True),
            sa.Column("year_from", sa.Integer(), nullable=True),
            sa.Column("year_to", sa.Integer(), nullable=True),
            sa.Column("title", sa.String(), nullable=False),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("citation", sa.String(), nullable=False),
            sa.Column("source_url", sa.String(), nullable=True),
            sa.Column("license", sa.String(), nullable=False),
            sa.Column("embedding_model", sa.String(), nullable=False),
            sa.Column("embedding_dim", sa.Integer(), nullable=False),
            sa.Column("embedding", Vector(768), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )

    if not _has_table("diagnosis_cache"):
        op.create_table(
            "diagnosis_cache",
            sa.Column("cache_key", sa.String(), primary_key=True),
            sa.Column("code", sa.String(), nullable=False),
            sa.Column("make", sa.String(), nullable=True),
            sa.Column("model", sa.String(), nullable=True),
            sa.Column("year", sa.Integer(), nullable=True),
            sa.Column("prompt_version", sa.String(), nullable=False),
            sa.Column(
                "result_json",
                sa.JSON().with_variant(postgresql.JSONB(), "postgresql"),
                nullable=False,
            ),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )

    if not _has_table("kb_meta"):
        op.create_table(
            "kb_meta",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("kb_version", sa.String(), nullable=False),
            sa.Column("embedding_model", sa.String(), nullable=False),
            sa.Column("chunk_count", sa.Integer(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        )

    # --- indexes ---------------------------------------------------------
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_email ON users (email)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_kb_chunks_doc_type ON kb_chunks (doc_type)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_kb_chunks_code ON kb_chunks (code)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_diagnosis_cache_code ON diagnosis_cache (code)")
    op.execute("CREATE INDEX IF NOT EXISTS kb_chunks_scope_idx ON kb_chunks (make, model)")

    if bind.dialect.name == "postgresql":
        op.execute(
            "CREATE INDEX IF NOT EXISTS kb_chunks_embedding_idx "
            "ON kb_chunks USING hnsw (embedding vector_cosine_ops) "
            "WITH (m = 16, ef_construction = 64)"
        )
        op.execute(
            "CREATE INDEX IF NOT EXISTS kb_chunks_fts_idx "
            "ON kb_chunks USING GIN (to_tsvector('english', content))"
        )


def downgrade() -> None:
    bind = op.get_bind()

    if bind.dialect.name == "postgresql":
        op.execute("DROP INDEX IF EXISTS kb_chunks_embedding_idx")
        op.execute("DROP INDEX IF EXISTS kb_chunks_fts_idx")

    for index in (
        "kb_chunks_scope_idx",
        "ix_diagnosis_cache_code",
        "ix_kb_chunks_code",
        "ix_kb_chunks_doc_type",
        "ix_users_email",
    ):
        op.execute(f"DROP INDEX IF EXISTS {index}")

    # Reverse dependency order.
    for table in (
        "entitlements",  # created by create_all/0002; references users
        "kb_meta",
        "diagnosis_cache",
        "kb_chunks",
        "fuel_logs",
        "maintenance_logs",
        "sensor_readings",
        "fault_codes",
        "diagnostic_sessions",
        "vehicles",
        "users",
    ):
        if _has_table(table):
            op.drop_table(table)
