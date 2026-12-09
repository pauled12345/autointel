from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from database.database import Base, engine
from routes import auth, vehicles, diagnostics, maintenance, fuel, chat
import models  # noqa: F401 ensures all models are registered with Base
from utils.config import settings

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
    # pgvector only exists on Postgres; SQLite has no extension and stays on
    # the ungrounded path (settings.rag_enabled defaults to False).
    if settings.database_url.startswith("postgresql"):
        with engine.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    # For local dev only — use Alembic migrations in place of this for production.
    # Note: create_all() does not create the HNSW/GIN indexes; run
    # rag/bootstrap.sql once against Postgres for those.
    Base.metadata.create_all(bind=engine)


app.include_router(auth.router)
app.include_router(vehicles.router)
app.include_router(diagnostics.router)
app.include_router(maintenance.router)
app.include_router(fuel.router)
app.include_router(chat.router)


@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.get("/health/db")
def health_db():
    """Touches the database so Neon doesn't auto-suspend (used by keep-alive)."""
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return {"status": "ok", "db": "ok"}
