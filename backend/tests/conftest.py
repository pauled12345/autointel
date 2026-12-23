"""Offline test setup: a throwaway SQLite database and a fake LLM key.

Environment variables override backend/.env in pydantic-settings, so these
must be set before anything imports ``utils.config``.
"""

import os
import sys
import tempfile
from pathlib import Path

_DB_FILE = Path(tempfile.mkdtemp(prefix="autointel-tests-")) / "test.db"

os.environ.update(
    {
        "DATABASE_URL": f"sqlite:///{_DB_FILE.as_posix()}",
        "ENVIRONMENT": "development",
        "LLM_PROVIDER": "openai",
        "OPENAI_API_KEY": "test-key",
        "OPENAI_MODEL": "test-model",
        "RAG_ENABLED": "false",
        "AUTH_DISABLED": "false",
        # No background reminder thread in tests; test_reminder_scheduler
        # starts its own.
        "MAINTENANCE_REMINDER_INTERVAL_HOURS": "0",
    }
)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

import models  # noqa: E402,F401  registers every table on Base
from database.database import Base, SessionLocal, engine  # noqa: E402
from models.kb import DiagnosisCache  # noqa: E402
from services import firebase_service  # noqa: E402
from tests.fake_firebase import FakeFirebase  # noqa: E402


@pytest.fixture(autouse=True)
def firebase(monkeypatch) -> FakeFirebase:
    """Every test gets a fake Firebase; no test can reach the real one."""
    fake = FakeFirebase()
    monkeypatch.setattr(firebase_service, "_verify", fake.verify)
    monkeypatch.setattr(firebase_service, "_delete_user", fake.delete_user)
    monkeypatch.setattr(firebase_service, "_revoke", fake.revoke)
    return fake


@pytest.fixture(autouse=True)
def fresh_db():
    Base.metadata.create_all(bind=engine)
    yield
    with SessionLocal() as db:
        db.query(DiagnosisCache).delete()
        db.commit()


@pytest.fixture(autouse=True)
def _reset_chat_burst():
    from services import ai_limits

    ai_limits.chat_burst.reset()
    yield
