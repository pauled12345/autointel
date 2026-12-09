"""Hybrid retrieval: exact DTC lookup + vector search + full-text, fused by RRF.

Design notes live in RAG.md sections 6 and 15. The exact arm is weighted 3x so a
known code always beats semantic noise; vectors handle symptoms and manual
excerpts; full-text catches part names and TSB wording. Retrieval fails open:
any problem returns ``[]`` rather than breaking the caller.
"""

from __future__ import annotations

import logging
import re
import time

from sqlalchemy import text

from rag import dtc_store
from rag.embedder import RETRIEVAL_QUERY, embed_one, to_pgvector
from utils.config import settings

logger = logging.getLogger(__name__)

DEFAULT_WEIGHTS = {"exact": 3.0, "vec": 1.0, "fts": 1.0}
RRF_K = 60
ARM_LIMIT = 20
EXACT_LIMIT = 3

_COLUMNS = "id, doc_type, code, title, content, citation, make, model"


_KB_ROWS_TTL_S = 300.0
_kb_rows_checked: tuple[float, bool] | None = None


def _kb_has_rows(engine) -> bool:
    """Whether kb_chunks has anything to search, re-checked every 5 minutes.

    Without this, a Postgres deploy that hasn't been ingested yet would pay for
    a query embedding on every request only to search an empty table."""
    global _kb_rows_checked
    now = time.monotonic()
    if _kb_rows_checked and now - _kb_rows_checked[0] < _KB_ROWS_TTL_S:
        return _kb_rows_checked[1]
    try:
        with engine.connect() as conn:
            has_rows = conn.execute(text("SELECT 1 FROM kb_chunks LIMIT 1")).first() is not None
    except Exception as exc:
        logger.warning("Could not check kb_chunks: %s", exc)
        has_rows = False
    _kb_rows_checked = (now, has_rows)
    return has_rows


def _scope(make: str | None, model: str | None, year: int | None) -> tuple[str, dict]:
    """Generality is encoded by NULL: a generic row matches every vehicle."""
    clause = (
        "(make IS NULL OR :make IS NULL OR make = :make) "
        "AND (model IS NULL OR :model IS NULL OR model = :model) "
        "AND (year_from IS NULL OR :year IS NULL OR year_from <= :year) "
        "AND (year_to IS NULL OR :year IS NULL OR year_to >= :year)"
    )
    return clause, {"make": make, "model": model, "year": year}


def _search_text(query: str, code: str | None) -> str:
    """Drops the fault code from the free-text arms so a mixed query stays useful.

    The exact arm already covers the code; leaving it in the vector and full-text
    queries makes them require a literal match on a token that generic rows do
    not contain.
    """
    if code:
        query = re.sub(rf"\b{re.escape(code)}\b", " ", query, flags=re.IGNORECASE)
    return " ".join(query.split())


def _exact(conn, code: str, make, model, year) -> list[dict]:
    scope, params = _scope(make, model, year)
    sql = text(
        f"""
        SELECT {_COLUMNS}, 1.0 AS similarity
        FROM kb_chunks
        WHERE doc_type IN ('dtc', 'cost') AND code = :code AND {scope}
        ORDER BY (make IS NULL) ASC
        LIMIT {EXACT_LIMIT}
        """
    )
    return [dict(row) for row in conn.execute(sql, {"code": code, **params}).mappings()]


def _vector(conn, query: str, make, model, year) -> list[dict]:
    vector = to_pgvector(embed_one(query, task_type=RETRIEVAL_QUERY))
    scope, params = _scope(make, model, year)
    sql = text(
        f"""
        SELECT {_COLUMNS}, 1 - (embedding <=> CAST(:vector AS vector)) AS similarity
        FROM kb_chunks
        WHERE embedding_model = :embedding_model AND {scope}
        ORDER BY embedding <=> CAST(:vector AS vector)
        LIMIT {ARM_LIMIT}
        """
    )
    rows = conn.execute(
        sql,
        {"vector": vector, "embedding_model": settings.embedding_model, **params},
    ).mappings()
    return [dict(row) for row in rows]


def _full_text(conn, query: str, make, model, year) -> list[dict]:
    scope, params = _scope(make, model, year)
    sql = text(
        f"""
        SELECT {_COLUMNS},
               ts_rank_cd(to_tsvector('english', content), plainto_tsquery('english', :query)) AS similarity
        FROM kb_chunks
        WHERE to_tsvector('english', content) @@ plainto_tsquery('english', :query)
          AND {scope}
        ORDER BY similarity DESC
        LIMIT {ARM_LIMIT}
        """
    )
    rows = conn.execute(sql, {"query": query, **params}).mappings()
    return [dict(row) for row in rows]


def fuse(
    arms: dict[str, list[dict]],
    *,
    top_k: int,
    min_similarity: float,
    k: int = RRF_K,
    weights: dict[str, float] | None = None,
) -> list[dict]:
    """Reciprocal rank fusion over named arms.

    Drops vector-only rows whose cosine similarity is below ``min_similarity``:
    semantic search is useful for the long tail, but a weak match with no exact
    or keyword support is usually noise.
    """
    weights = weights or DEFAULT_WEIGHTS
    scores: dict[str, float] = {}
    rows: dict[str, dict] = {}
    vector_similarity: dict[str, float] = {}
    supported_by_keyword_or_exact: set[str] = set()

    for arm, arm_rows in arms.items():
        weight = weights.get(arm, 0.0)
        for rank, row in enumerate(arm_rows, start=1):
            chunk_id = row["id"]
            rows.setdefault(chunk_id, row)
            scores[chunk_id] = scores.get(chunk_id, 0.0) + weight / (k + rank)
            if arm == "vec":
                vector_similarity[chunk_id] = float(row.get("similarity") or 0.0)
            else:
                supported_by_keyword_or_exact.add(chunk_id)

    merged = []
    for chunk_id, score in scores.items():
        if (
            chunk_id not in supported_by_keyword_or_exact
            and vector_similarity.get(chunk_id, 0.0) < min_similarity
        ):
            continue
        item = dict(rows[chunk_id])
        item["score"] = round(score, 6)
        merged.append(item)

    merged.sort(key=lambda item: item["score"], reverse=True)
    return merged[:top_k]


def retrieve(
    query: str,
    *,
    code: str | None = None,
    make: str | None = None,
    model: str | None = None,
    year: int | None = None,
    top_k: int | None = None,
) -> list[dict]:
    """Returns the best supporting chunks for a diagnosis, or [] if unavailable."""
    if not settings.rag_enabled:
        return []

    query = (query or "").strip()
    if not query and not code:
        return []
    search_text = _search_text(query, code) or query or code or ""

    arms: dict[str, list[dict]] = {"exact": [], "vec": [], "fts": []}

    # Exact arm, part 1: the local DTC store. No database, no network, so a
    # known code is always grounded even before (or without) ingestion.
    if code:
        row = dtc_store.lookup(code)
        if row:
            arms["exact"].append(dtc_store.as_chunk(row))

    try:
        from database.database import engine

        if engine.dialect.name != "postgresql" or not _kb_has_rows(engine):
            return fuse(arms, top_k=top_k or settings.rag_top_k, min_similarity=settings.rag_min_similarity)

        with engine.connect() as conn:
            if code:
                # Exact arm, part 2: vehicle-specific and cost rows in Postgres
                # (e.g. private TSBs). Same ids as the store merge in fusion.
                seen = {chunk["id"] for chunk in arms["exact"]}
                arms["exact"].extend(
                    row for row in _exact(conn, code, make, model, year) if row["id"] not in seen
                )
            if search_text:
                try:
                    arms["vec"] = _vector(conn, search_text, make, model, year)
                except Exception as exc:
                    logger.warning("Vector retrieval failed: %s", exc)
                try:
                    arms["fts"] = _full_text(conn, search_text, make, model, year)
                except Exception as exc:
                    logger.warning("Full-text retrieval failed: %s", exc)
    except Exception as exc:
        # Keep whatever the local store found; only the database arms failed.
        logger.warning("Database retrieval failed: %s", exc)

    return fuse(arms, top_k=top_k or settings.rag_top_k, min_similarity=settings.rag_min_similarity)


def format_context(chunks: list[dict]) -> str:
    """Renders retrieved chunks as the numbered REFERENCE MATERIAL block."""
    lines = []
    for index, chunk in enumerate(chunks, start=1):
        lines.append(
            f"[S{index}] ({chunk.get('doc_type')}, {chunk.get('citation')}) {chunk.get('content')}"
        )
    return "\n".join(lines)


def kb_version() -> str | None:
    """Best-effort provenance for the ingested knowledge base.

    Returns None when RAG is off, the database is not Postgres, or the read
    fails; provenance is useful but never worth failing a diagnosis over."""
    if not settings.rag_enabled:
        return None
    store = f"dtc:{dtc_store.version()}"
    try:
        from database.database import engine

        if engine.dialect.name != "postgresql":
            return store
        with engine.connect() as conn:
            ingested = conn.execute(text("SELECT kb_version FROM kb_meta WHERE id = 1")).scalar()
        return f"{store}+pg:{ingested}" if ingested else store
    except Exception as exc:
        logger.warning("Could not read kb_version: %s", exc)
        return store
