import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from utils.config import settings
from utils.observability import RequestContextMiddleware, configure_logging

configure_logging(settings.log_level, settings.log_format)

from database.database import Base, engine  # noqa: E402
from routes import auth, vehicles, diagnostics, maintenance, fuel, chat, billing  # noqa: E402
import models  # noqa: E402,F401 ensures all models are registered with Base

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    prepare_database()
    if settings.beta_all_pro:
        logger.warning(
            "BETA_ALL_PRO is on: every account gets Pro for free. Turn it off before the public launch."
        )
    yield


def prepare_database() -> None:
    """Development: create missing tables. Anywhere else the schema belongs
    to Alembic (render.yaml runs `alembic upgrade head` before starting), and
    the API refuses to start against a database that is behind the code:
    serving requests against the wrong schema fails in worse ways later."""
    if settings.should_auto_create_schema:
        tables = Base.metadata.sorted_tables
        if not _vector_type_available():
            # kb_chunks needs the pgvector type. Without it the API must still
            # boot: the exact-match arm serves known codes from the bundled file.
            tables = [table for table in tables if table.name != "kb_chunks"]
        Base.metadata.create_all(bind=engine, tables=tables)
        return

    from database.schema_check import check

    report = check(engine, embedding_model=settings.embedding_model, embedding_dim=settings.embedding_dim)
    for message in report.warnings:
        logger.warning("schema: %s", message)
    if not report.ok:
        for message in report.errors:
            logger.error("schema: %s", message)
        raise RuntimeError("database schema check failed; run `alembic upgrade head`")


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


app = FastAPI(title="AutoIntel API", version="0.2.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    # Native mobile clients ignore CORS; only list real browser origins here.
    allow_origins=settings.cors_origin_list,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
)
app.add_middleware(RequestContextMiddleware)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    # FastAPI's default echoes the rejected input back. That leaks what was
    # sent (a too-short password, a token) into responses and client logs,
    # and crashes on NaN/Infinity, which JSON cannot encode.
    errors = [
        {"loc": list(error.get("loc", ())), "msg": error.get("msg", ""), "type": error.get("type", "")}
        for error in exc.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": errors})


@app.exception_handler(Exception)
async def unhandled_error(request: Request, exc: Exception):
    # Log the detail; never send it. Stack traces and SQL tell an attacker
    # far more than they help a client.
    logger.exception("unhandled error")
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


app.include_router(auth.router)
app.include_router(vehicles.router)
app.include_router(diagnostics.router)
app.include_router(maintenance.router)
app.include_router(fuel.router)
app.include_router(chat.router)
app.include_router(billing.router)


@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.get("/health/db")
def health_db():
    """Touches the database so Neon doesn't auto-suspend (used by keep-alive)."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        logger.exception("database health check failed")
        return JSONResponse(status_code=503, content={"status": "error", "db": "unavailable"})
    return {"status": "ok", "db": "ok"}
