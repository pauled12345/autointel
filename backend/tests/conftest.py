"""Offline test setup: a throwaway SQLite database and a fake LLM key.

Environment variables override backend/.env in pydantic-settings, so these
must be set before anything imports ``utils.config``.
"""

import os
import sys
import tempfile
from pathlib import Path

_DB_FILE = Path(tempfile.mkdtemp(prefix="autointel-tests-")) / "test.db"
# CI sets TEST_DATABASE_URL to a throwaway Postgres (with pgvector) so the
# same suite also runs against the production database engine.
_DB_URL = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{_DB_FILE.as_posix()}"

os.environ.update(
    {
        "DATABASE_URL": _DB_URL,
        "ENVIRONMENT": "development",
        "LLM_PROVIDER": "openai",
        "OPENAI_API_KEY": "test-key",
        "OPENAI_MODEL": "test-model",
        "RAG_ENABLED": "false",
        "LOG_FORMAT": "text",
    }
)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

import models  # noqa: E402,F401  registers every table on Base
from database.database import Base, SessionLocal, engine  # noqa: E402
from models.kb import DiagnosisCache  # noqa: E402
from utils import rate_limit  # noqa: E402


def _prepare_schema():
    if engine.dialect.name == "postgresql":
        from sqlalchemy import text

        with engine.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(bind=engine)


@pytest.fixture(autouse=True)
def fresh_db():
    _prepare_schema()
    rate_limit.reset_all()
    yield
    with SessionLocal() as db:
        db.query(DiagnosisCache).delete()
        db.commit()
