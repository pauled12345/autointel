"""Checks that a database is the one the code expects.

    python -m database.schema_check            # report; exit 1 on errors

Errors mean the API would misbehave (schema behind the code). Warnings mean a
feature is degraded but the API still works (e.g. vector search off because
pgvector or the KB is missing).
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import inspect, text

BACKEND_DIR = Path(__file__).resolve().parents[1]

# Indexes the code relies on, by table. Postgres-only ones are checked there.
REQUIRED_INDEXES = {
    "users": ["ix_users_email"],
    "fault_codes": ["uq_fault_codes_session_code"],
    "sensor_readings": ["uq_sensor_readings_session_client"],
    "diagnostic_sessions": ["uq_diagnostic_sessions_vehicle_client"],
}
POSTGRES_KB_INDEXES = ["kb_chunks_embedding_idx", "kb_chunks_fts_idx"]


@dataclass
class Report:
    revision: str | None = None
    head: str | None = None
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def as_dict(self) -> dict:
        return {
            "revision": self.revision,
            "head": self.head,
            "ok": self.ok,
            "errors": self.errors,
            "warnings": self.warnings,
        }


def head_revision() -> str | None:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    return ScriptDirectory.from_config(config).get_current_head()


def current_revision(conn) -> str | None:
    from alembic.runtime.migration import MigrationContext

    return MigrationContext.configure(conn).get_current_revision()


def check(engine, *, embedding_model: str | None = None, embedding_dim: int | None = None) -> Report:
    report = Report(head=head_revision())
    with engine.connect() as conn:
        report.revision = current_revision(conn)
        if report.revision != report.head:
            report.errors.append(
                f"database is at revision {report.revision!r}, code expects {report.head!r}: "
                "run `alembic upgrade head`"
            )

        inspector = inspect(conn)
        tables = set(inspector.get_table_names())
        for table, wanted in REQUIRED_INDEXES.items():
            if table not in tables:
                report.errors.append(f"missing table {table}")
                continue
            present = {index["name"] for index in inspector.get_indexes(table)}
            # Unique constraints can show up as constraints rather than indexes.
            present |= {c["name"] for c in inspector.get_unique_constraints(table)}
            for name in wanted:
                if name not in present:
                    report.errors.append(f"missing index {name} on {table}")

        if conn.dialect.name == "postgresql":
            _check_postgres(conn, tables, report, embedding_model, embedding_dim)
    return report


def _check_postgres(conn, tables, report: Report, embedding_model, embedding_dim) -> None:
    has_vector = conn.execute(text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")).first()
    if not has_vector:
        report.warnings.append("pgvector extension is not installed: vector search is off")
        return
    if "kb_chunks" not in tables:
        report.warnings.append("kb_chunks table missing: vector and full-text search are off")
        return

    present = {
        row[0]
        for row in conn.execute(text("SELECT indexname FROM pg_indexes WHERE tablename = 'kb_chunks'"))
    }
    for name in POSTGRES_KB_INDEXES:
        if name not in present:
            report.errors.append(f"missing index {name} on kb_chunks (retrieval would full-scan)")

    rows = conn.execute(
        text("SELECT embedding_model, embedding_dim, count(*) FROM kb_chunks GROUP BY 1, 2")
    ).all()
    if not rows:
        report.warnings.append("kb_chunks is empty: only the bundled exact-match arm will answer")
        return
    for model, dim, count in rows:
        if embedding_model and model != embedding_model:
            report.warnings.append(
                f"{count} chunks embedded with {model!r} but EMBEDDING_MODEL is {embedding_model!r}: "
                "they are invisible to vector search until re-ingested"
            )
        if embedding_dim and dim != embedding_dim:
            report.errors.append(f"{count} chunks have dimension {dim}, EMBEDDING_DIM is {embedding_dim}")


def main() -> int:
    sys.path.insert(0, str(BACKEND_DIR))
    from database.database import engine
    from utils.config import settings

    report = check(engine, embedding_model=settings.embedding_model, embedding_dim=settings.embedding_dim)
    print(f"revision: {report.revision} (head {report.head})")
    for message in report.errors:
        print(f"ERROR   {message}")
    for message in report.warnings:
        print(f"warning {message}")
    print("ok" if report.ok else "FAILED")
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
