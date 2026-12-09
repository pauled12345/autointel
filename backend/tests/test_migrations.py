"""Alembic is the production schema: prove the migrations build what the models
describe, roll back, and adopt a database that create_all built earlier.

Runs on SQLite here. CI also runs `alembic upgrade head` + schema_check
against Postgres with pgvector (see .github/workflows/ci.yml)."""

import argparse
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine, text

import models  # noqa: F401
from database.database import Base
from database.schema_check import check, head_revision

BACKEND = Path(__file__).resolve().parents[1]


def _config(url: str) -> Config:
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "alembic"))
    config.cmd_opts = argparse.Namespace(x=[f"url={url}"])
    config.attributes["configure_logger"] = False
    return config


@pytest.fixture
def db_url(tmp_path):
    return f"sqlite:///{(tmp_path / 'migrations.db').as_posix()}"


def _diffs(url: str) -> list:
    engine = create_engine(url)
    with engine.connect() as conn:
        diffs = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": False}), Base.metadata)
    engine.dispose()
    # Unique indexes and unique constraints are equivalent on SQLite; the
    # reflected form differs from the declared one. Real drift is a missing or
    # extra table, column or (non-unique) index.
    return [diff for diff in diffs if not (isinstance(diff, tuple) and diff[0] in ("add_constraint", "remove_constraint"))]


def test_fresh_upgrade_matches_the_models(db_url):
    command.upgrade(_config(db_url), "head")
    assert _diffs(db_url) == []
    engine = create_engine(db_url)
    report = check(engine)
    engine.dispose()
    assert report.ok, report.errors
    assert report.revision == head_revision()


def test_full_downgrade_and_reupgrade(db_url):
    config = _config(db_url)
    command.upgrade(config, "head")
    command.downgrade(config, "base")
    engine = create_engine(db_url)
    with engine.connect() as conn:
        tables = {row[0] for row in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
    engine.dispose()
    assert tables <= {"alembic_version"}
    command.upgrade(config, "head")
    assert _diffs(db_url) == []


def test_step_down_one_revision_and_back(db_url):
    config = _config(db_url)
    command.upgrade(config, "head")
    command.downgrade(config, "-1")
    command.upgrade(config, "head")
    assert _diffs(db_url) == []


def test_adopts_a_database_built_by_create_all(db_url):
    engine = create_engine(db_url)
    Base.metadata.create_all(engine)
    engine.dispose()
    command.upgrade(_config(db_url), "head")
    engine = create_engine(db_url)
    report = check(engine)
    engine.dispose()
    assert report.ok, report.errors


def test_upgrade_removes_duplicate_fault_codes_keeping_the_first(db_url):
    config = _config(db_url)
    command.upgrade(config, "0001_initial")
    engine = create_engine(db_url)
    user, vehicle, session = (uuid.uuid4().hex for _ in range(3))
    now = datetime.now(timezone.utc).isoformat()
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO users (id, email, password_hash, created_at) VALUES (:id, 'a@b.co', 'x', :now)"), {"id": user, "now": now})
        conn.execute(text("INSERT INTO vehicles (id, user_id, make, model, year, created_at) VALUES (:id, :u, 'Toyota', 'Vitz', 2012, :now)"), {"id": vehicle, "u": user, "now": now})
        conn.execute(text("INSERT INTO diagnostic_sessions (id, vehicle_id, started_at, created_at) VALUES (:id, :v, :now, :now)"), {"id": session, "v": vehicle, "now": now})
        for index, stamp in enumerate(["2026-01-01", "2026-01-02", "2026-01-03"]):
            conn.execute(
                text("INSERT INTO fault_codes (id, session_id, code, status, created_at) VALUES (:id, :s, 'P0171', 'active', :c)"),
                {"id": f"{index:032d}", "s": session, "c": stamp},
            )
    engine.dispose()

    command.upgrade(config, "head")
    engine = create_engine(db_url)
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT id FROM fault_codes")).all()
    engine.dispose()
    assert [row[0] for row in rows] == [f"{0:032d}"]


def test_schema_check_flags_a_database_behind_the_code(db_url):
    command.upgrade(_config(db_url), "0001_initial")
    engine = create_engine(db_url)
    report = check(engine)
    engine.dispose()
    assert not report.ok
    assert any("alembic upgrade head" in message for message in report.errors)
