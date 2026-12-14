"""Deploy checks: the Alembic migrations build the same schema as the models,
production startup leaves the schema to Alembic, and the start files agree."""

import logging
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import create_engine, inspect

import main
from database.database import Base
from database.migrations import alembic_config, head_revision, pending_migration_message
from utils.config import Settings

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture
def blank_db(tmp_path):
    url = f"sqlite:///{(tmp_path / 'migrated.db').as_posix()}"
    engine = create_engine(url)
    yield url, engine
    engine.dispose()


def _columns(engine):
    insp = inspect(engine)
    return {
        table: {col["name"] for col in insp.get_columns(table)}
        for table in insp.get_table_names()
        if table != "alembic_version"
    }


def test_migrations_build_the_same_schema_as_the_models(blank_db):
    url, engine = blank_db
    command.upgrade(alembic_config(url), "head")

    migrated = _columns(engine)
    expected = {table.name: {col.name for col in table.columns} for table in Base.metadata.sorted_tables}

    assert set(migrated) == set(expected), "a model table has no migration (or the reverse)"
    for table, columns in expected.items():
        assert migrated[table] == columns, f"columns differ for {table}"


def test_migrations_go_down_and_up_again(blank_db):
    url, engine = blank_db
    config = alembic_config(url)
    command.upgrade(config, "head")
    command.downgrade(config, "base")
    assert set(_columns(engine)) == set()
    command.upgrade(config, "head")
    assert "users" in _columns(engine)


def test_schema_check_reports_a_database_behind_the_code(blank_db):
    url, engine = blank_db
    message = pending_migration_message(engine)
    assert message is not None and "alembic upgrade head" in message

    command.upgrade(alembic_config(url), "head")
    assert pending_migration_message(engine) is None


def test_one_head_only():
    # Two heads would make `alembic upgrade head` fail on deploy.
    assert head_revision() is not None


def test_percent_in_database_password_survives_alembic_config():
    url = "postgresql://user:p%40ss%25word@host/db"
    assert alembic_config(url).get_main_option("sqlalchemy.url") == url


def test_production_startup_leaves_the_schema_to_alembic(monkeypatch, caplog):
    monkeypatch.setattr(main.settings, "db_auto_create", False)
    monkeypatch.setattr(main, "pending_migration_message", lambda engine: "database is at migration none")
    created = []
    monkeypatch.setattr(main.Base.metadata, "create_all", lambda *a, **k: created.append(True))

    with caplog.at_level(logging.WARNING, logger="main"):
        main.on_startup()

    assert created == []
    assert "database is at migration none" in caplog.text


def test_development_startup_still_creates_tables(monkeypatch):
    monkeypatch.setattr(main.settings, "db_auto_create", True)
    created = []
    monkeypatch.setattr(main.Base.metadata, "create_all", lambda *a, **k: created.append(True))
    main.on_startup()
    assert created == [True]


@pytest.mark.parametrize(
    ("environment", "override", "expected"),
    [("development", None, True), ("production", None, False), ("production", True, True), ("development", False, False)],
)
def test_auto_create_defaults_to_development_only(environment, override, expected):
    settings = Settings(
        environment=environment,
        db_auto_create=override,
        firebase_credentials_json='{"type": "service_account"}',
        _env_file=None,
    )
    assert settings.should_auto_create_tables is expected


def test_postgres_scheme_is_accepted():
    settings = Settings(database_url="postgres://u:p@h/db", _env_file=None)
    assert settings.database_url == "postgresql://u:p@h/db"


def test_start_files_agree():
    start = (BACKEND / "start.sh").read_text()
    assert "alembic upgrade head" in start
    assert start.index("alembic upgrade head") < start.index("uvicorn main:app")
    assert b"\r\n" not in (BACKEND / "start.sh").read_bytes()

    render = (BACKEND.parent / "render.yaml").read_text()
    assert "startCommand: sh start.sh" in render

    dockerfile = (BACKEND / "Dockerfile").read_text()
    assert "FROM python:3.12" in dockerfile
    assert "start.sh" in dockerfile
    assert (BACKEND / ".python-version").read_text().strip() == "3.12"
