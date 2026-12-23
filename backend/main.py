import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from database.database import Base, engine
from database.migrations import pending_migration_message
from routes import auth, vehicles, diagnostics, maintenance, fuel, chat, billing, notifications
import models  # noqa: F401 ensures all models are registered with Base
from services import reminder_scheduler
from utils.config import settings

logger = logging.getLogger(__name__)

app = FastAPI(title="AutoIntel API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    # Native mobile clients ignore CORS; only list real browser origins here.
    allow_origins=settings.cors_origin_list,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.on_event("startup")
def on_startup():
    if not settings.should_auto_create_tables:
        # Production: the schema comes from `alembic upgrade head` (start.sh).
        problem = pending_migration_message(engine)
        if problem:
            logger.warning("Schema check: %s", problem)
        return
    # Local development convenience. create_all() does not create the
    # HNSW/GIN indexes; run rag/bootstrap.sql once against Postgres for those.
    tables = Base.metadata.sorted_tables
    if not _vector_type_available():
        # kb_chunks needs the pgvector type. Without it the API must still
        # boot: the exact-match arm serves known codes from the bundled file.
        tables = [table for table in tables if table.name != "kb_chunks"]
    Base.metadata.create_all(bind=engine, tables=tables)


@app.on_event("startup")
def start_reminders():
    # Registered after on_startup, so in development the tables exist first.
    if reminder_scheduler.start(settings.maintenance_reminder_interval_hours):
        logger.info(
            "Maintenance reminders: checking every %s h", settings.maintenance_reminder_interval_hours
        )


@app.on_event("shutdown")
def stop_reminders():
    reminder_scheduler.stop()


def _vector_type_available() -> bool:
    """Enables pgvector where possible; never lets it block startup."""
    if engine.dialect.name != "postgresql":
        return True  # SQLite accepts any column type name
    try:
        with engine.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        return True
    except Exception as exc:
        logger.warning("pgvector unavailable (%s); skipping kb_chunks, vector search disabled", exc)
        return False


app.include_router(auth.router)
app.include_router(vehicles.router)
app.include_router(diagnostics.router)
app.include_router(maintenance.router)
app.include_router(fuel.router)
app.include_router(chat.router)
app.include_router(billing.router)
app.include_router(notifications.router)


@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.get("/health/db")
def health_db():
    """Touches the database so Neon doesn't auto-suspend (used by keep-alive)."""
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return {"status": "ok", "db": "ok"}
