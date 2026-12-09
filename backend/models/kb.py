"""Knowledge-base tables for grounded retrieval (see RAG.md).

``backend/rag/bootstrap.sql`` and the baseline Alembic migration both define the
Postgres-specific objects (the pgvector HNSW index and the GIN full-text index)
that ``Base.metadata.create_all`` cannot express. Keep the three in sync. These
models mirror that schema so application code has typed handles and future
migrations have something to diff against.

The embedding column uses a tiny local ``vector`` type rather than importing
``pgvector.sqlalchemy`` so the app still starts on SQLite. Retrieval casts the
query literal in raw SQL, so the real package is optional.
"""

from sqlalchemy import Column, DateTime, Index, Integer, JSON, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.types import UserDefinedType

from database.database import Base

# Keep in sync with EMBEDDING_DIM in utils/config.py and rag/bootstrap.sql.
EMBEDDING_DIM = 768


class Vector(UserDefinedType):
    """Minimal pgvector-compatible column type: compiles to ``vector(<dim>)``."""

    cache_ok = True

    def __init__(self, dim: int):
        self.dim = dim

    def get_col_spec(self, **kw) -> str:
        return f"vector({self.dim})"


class KbChunk(Base):
    __tablename__ = "kb_chunks"
    __table_args__ = (Index("kb_chunks_scope_idx", "make", "model"),)

    id = Column(String, primary_key=True)              # sha256(source|citation|chunk_index)
    doc_type = Column(String, nullable=False, index=True)  # dtc | tsb | manual | cost
    code = Column(String, nullable=True, index=True)   # e.g. "P0171" when doc_type="dtc"
    system = Column(String, nullable=True)             # fuel_air_metering, ignition, ...
    make = Column(String, nullable=True)               # NULL = generic / all makes
    model = Column(String, nullable=True)
    year_from = Column(Integer, nullable=True)
    year_to = Column(Integer, nullable=True)
    title = Column(String, nullable=False)
    content = Column(Text, nullable=False)
    citation = Column(String, nullable=False)          # human-readable, shown in the app
    source_url = Column(String, nullable=True)
    license = Column(String, nullable=False)           # public-domain | cc-by-4.0 | internal
    embedding_model = Column(String, nullable=False)   # pinned per row
    embedding_dim = Column(Integer, nullable=False)
    embedding = Column(Vector(EMBEDDING_DIM), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class DiagnosisCache(Base):
    """Cached LLM answers keyed by code + vehicle + prompt version."""

    __tablename__ = "diagnosis_cache"

    cache_key = Column(String, primary_key=True)       # sha256(code|make|model|year|prompt_version)
    code = Column(String, nullable=False, index=True)
    make = Column(String, nullable=True)
    model = Column(String, nullable=True)
    year = Column(Integer, nullable=True)
    prompt_version = Column(String, nullable=False)
    result_json = Column(JSON().with_variant(JSONB, "postgresql"), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class KbMeta(Base):
    """Single-row description of the currently ingested knowledge base."""

    __tablename__ = "kb_meta"

    id = Column(Integer, primary_key=True, default=1)
    kb_version = Column(String, nullable=False)
    embedding_model = Column(String, nullable=False)
    chunk_count = Column(Integer, nullable=False)
    updated_at = Column(DateTime(timezone=True), nullable=True, server_default=func.now())
