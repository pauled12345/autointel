"""Helpers for the Alembic-managed schema.

Production builds the schema with ``alembic upgrade head`` (see start.sh).
The API only checks at startup that the database is at the latest revision
and logs a clear warning when it is not, so a missed migration shows up in
the logs instead of as a confusing 500 later.
"""

from __future__ import annotations

from pathlib import Path

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy.engine import Engine

BACKEND_DIR = Path(__file__).resolve().parents[1]


def alembic_config(database_url: str | None = None) -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    if database_url is not None:
        # configparser treats % as interpolation; passwords can contain it.
        config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    return config


def head_revision() -> str | None:
    return ScriptDirectory.from_config(alembic_config()).get_current_head()


def current_revision(engine: Engine) -> str | None:
    with engine.connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()


def pending_migration_message(engine: Engine) -> str | None:
    """Returns a warning when the database is behind the code, else None."""
    head = head_revision()
    try:
        current = current_revision(engine)
    except Exception as exc:  # database unreachable: health checks report it
        return f"could not read the migration version ({exc})"
    if current == head:
        return None
    return (
        f"database is at migration {current or 'none'} but the code expects {head}; "
        "run `alembic upgrade head` from backend/"
    )
