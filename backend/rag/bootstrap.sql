-- AutoIntel knowledge-base DDL (Postgres / pgvector).
--
-- Run once per database (Neon SQL editor, or `psql -f rag/bootstrap.sql`):
--
--   psql "$DATABASE_URL" -f backend/rag/bootstrap.sql
--
-- Alembic (alembic/versions/) is the source of truth for the production
-- schema, including these indexes; `alembic upgrade head` creates them. This
-- file stays for databases managed by hand. It mirrors the KB part of the
-- migrations:
-- SQLAlchemy's create_all() creates the tables from models/kb.py but cannot
-- express `USING hnsw (...)` or `USING GIN (...)`. Every statement is
-- idempotent, so re-running is safe.

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS kb_chunks (
    id              TEXT PRIMARY KEY,             -- sha256(source|citation|chunk_index)
    doc_type        TEXT NOT NULL,                -- 'dtc' | 'tsb' | 'manual' | 'cost'
    code            TEXT,                         -- 'P0171' when doc_type='dtc'
    system          TEXT,                         -- 'fuel_air_metering', 'ignition', ...
    make            TEXT,                         -- NULL = generic / all makes
    model           TEXT,
    year_from       INT,
    year_to         INT,
    title           TEXT NOT NULL,
    content         TEXT NOT NULL,
    citation        TEXT NOT NULL,                -- human-readable, shown in the app
    source_url      TEXT,
    license         TEXT NOT NULL,                -- 'public-domain' | 'cc-by-4.0' | 'internal'
    embedding_model TEXT NOT NULL,                -- pinned; see RAG.md section 16
    embedding_dim   INT  NOT NULL,
    embedding       vector(768) NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Approximate nearest neighbour (cosine).
CREATE INDEX IF NOT EXISTS kb_chunks_embedding_idx
    ON kb_chunks USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);

-- Keyword arm of the hybrid search.
CREATE INDEX IF NOT EXISTS kb_chunks_fts_idx
    ON kb_chunks USING GIN (to_tsvector('english', content));

CREATE INDEX IF NOT EXISTS ix_kb_chunks_doc_type ON kb_chunks (doc_type);
CREATE INDEX IF NOT EXISTS ix_kb_chunks_code     ON kb_chunks (code);
CREATE INDEX IF NOT EXISTS kb_chunks_scope_idx   ON kb_chunks (make, model);

CREATE TABLE IF NOT EXISTS diagnosis_cache (
    cache_key      TEXT PRIMARY KEY,              -- sha256(code|make|model|year|prompt_version)
    code           TEXT NOT NULL,
    make           TEXT,
    model          TEXT,
    year           INT,
    prompt_version TEXT NOT NULL,
    result_json    JSONB NOT NULL,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_diagnosis_cache_code ON diagnosis_cache (code);

CREATE TABLE IF NOT EXISTS kb_meta (
    id              INT PRIMARY KEY DEFAULT 1,
    kb_version      TEXT NOT NULL,
    embedding_model TEXT NOT NULL,
    chunk_count     INT NOT NULL,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
