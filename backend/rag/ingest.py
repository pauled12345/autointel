"""Ingest the JSONL knowledge base into Postgres/pgvector.

Usage, from backend/ with DATABASE_URL pointing at Postgres:

    python -m rag.ingest --dry-run    # validate the dataset, no DB or network
    python -m rag.ingest              # embed changed rows and upsert
    python -m rag.ingest --workers 8  # more concurrent embedding requests

Records are read from ``rag/kb/public/*.jsonl`` (committed) and
``rag/kb/private/*.jsonl`` (gitignored). Re-running is safe: unchanged rows are
skipped without spending an embedding call, changed rows are re-embedded, and
new rows are inserted.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

from sqlalchemy import text

from rag.dtc_store import hydrate
from rag.embedder import RETRIEVAL_DOCUMENT, embed_many, to_pgvector
from utils.config import settings

KB_DIR = Path(__file__).resolve().parent / "kb"

REQUIRED_FIELDS = ("doc_type", "title", "content", "citation", "license")
COMMIT_EVERY = 500
UPSERT_SQL = text(
    """
    INSERT INTO kb_chunks (
        id, doc_type, code, system, make, model, year_from, year_to,
        title, content, citation, source_url, license,
        embedding_model, embedding_dim, embedding
    ) VALUES (
        :id, :doc_type, :code, :system, :make, :model, :year_from, :year_to,
        :title, :content, :citation, :source_url, :license,
        :embedding_model, :embedding_dim, CAST(:embedding AS vector)
    )
    ON CONFLICT (id) DO UPDATE SET
        doc_type = EXCLUDED.doc_type,
        code = EXCLUDED.code,
        system = EXCLUDED.system,
        make = EXCLUDED.make,
        model = EXCLUDED.model,
        year_from = EXCLUDED.year_from,
        year_to = EXCLUDED.year_to,
        title = EXCLUDED.title,
        content = EXCLUDED.content,
        citation = EXCLUDED.citation,
        source_url = EXCLUDED.source_url,
        license = EXCLUDED.license,
        embedding_model = EXCLUDED.embedding_model,
        embedding_dim = EXCLUDED.embedding_dim,
        embedding = EXCLUDED.embedding
    """
)
META_SQL = text(
    """
    INSERT INTO kb_meta (id, kb_version, embedding_model, chunk_count, updated_at)
    VALUES (1, :kb_version, :embedding_model, (SELECT count(*) FROM kb_chunks), now())
    ON CONFLICT (id) DO UPDATE SET
        kb_version = EXCLUDED.kb_version,
        embedding_model = EXCLUDED.embedding_model,
        chunk_count = EXCLUDED.chunk_count,
        updated_at = now()
    """
)


def load_records(kb_dir: Path = KB_DIR) -> list[dict]:
    paths = sorted((kb_dir / "public").glob("*.jsonl")) + sorted((kb_dir / "private").glob("*.jsonl"))
    records: list[dict] = []
    for path in paths:
        source = path.relative_to(kb_dir).as_posix()
        for index, line in enumerate(path.read_text(encoding="utf-8").splitlines()):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{source}:{index + 1}: invalid JSON ({exc})") from exc
            hydrate(record)
            record.pop("facts", None)  # structured facts are served by rag.dtc_store
            record.setdefault("id", _derive_id(source, record, index))
            record["_source"] = source
            records.append(record)
    return records


def _derive_id(source: str, record: dict, index: int) -> str:
    seed = f"{source}|{record.get('citation', '')}|{index}"
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:32]


def validate(records: list[dict]) -> list[str]:
    problems = []
    for record in records:
        label = f"{record['_source']} ({record.get('id')})"
        missing = [field for field in REQUIRED_FIELDS if not record.get(field)]
        if missing:
            problems.append(f"{label}: missing {', '.join(missing)}")
            continue
        if record["doc_type"] == "dtc" and not record.get("code"):
            problems.append(f"{label}: dtc rows need a code")
        if record.get("code") and record["code"].lower() not in record["content"].lower():
            problems.append(f"{label}: content must repeat the code inside the text")
        for field in ("make", "model"):
            if record.get(field) and record[field].lower() not in record["content"].lower():
                problems.append(f"{label}: content must repeat the {field} inside the text")
    return problems


def duplicate_content(records: list[dict]) -> list[list[str]]:
    """Groups of ids whose content is identical after whitespace/case folding.

    Identical chunks under different ids get counted twice by fusion and
    crowd out other evidence; they are a curation error, so ingest refuses."""
    groups: dict[str, list[str]] = {}
    for record in records:
        folded = " ".join((record.get("content") or "").lower().split())
        digest = hashlib.sha256(folded.encode("utf-8")).hexdigest()
        groups.setdefault(digest, []).append(str(record.get("id")))
    return [ids for ids in groups.values() if len(ids) > 1]


def validate_versions(records: list[dict]) -> list[str]:
    """Rows that pin an embedding model or dimension must match the config."""
    problems = []
    for record in records:
        pinned_model = record.get("embedding_model")
        pinned_dim = record.get("embedding_dim")
        if pinned_model and pinned_model != settings.embedding_model:
            problems.append(f"{record.get('id')}: pinned to {pinned_model}, EMBEDDING_MODEL is {settings.embedding_model}")
        if pinned_dim and int(pinned_dim) != settings.embedding_dim:
            problems.append(f"{record.get('id')}: pinned to dim {pinned_dim}, EMBEDDING_DIM is {settings.embedding_dim}")
    return problems


def duplicate_codes(records: list[dict]) -> dict[str, int]:
    counts = Counter(
        record["code"].upper()
        for record in records
        if record.get("doc_type") == "dtc" and record.get("code")
    )
    return {code: count for code, count in counts.items() if count > 1}


def _connect():
    from database.database import Base, engine

    if engine.dialect.name != "postgresql":
        raise SystemExit("ingestion needs a Postgres DATABASE_URL with pgvector available")

    import models  # noqa: F401  (ensure every table is registered)

    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(bind=engine)
    return engine


def ingest(records: list[dict], *, workers: int = 5) -> None:
    engine = _connect()

    with engine.connect() as conn:
        existing = {
            row["id"]: (row["content"], row["citation"], row["embedding_model"])
            for row in conn.execute(
                text("SELECT id, content, citation, embedding_model FROM kb_chunks")
            ).mappings()
        }
        has_hnsw = conn.execute(
            text("SELECT 1 FROM pg_indexes WHERE indexname = 'kb_chunks_embedding_idx'")
        ).first()

    if not has_hnsw:
        print("warning: kb_chunks_embedding_idx is missing; run rag/bootstrap.sql for fast search.", file=sys.stderr)

    pending = [
        record
        for record in records
        if existing.get(record["id"]) != (record["content"], record["citation"], settings.embedding_model)
    ]
    skipped = len(records) - len(pending)
    inserted = sum(1 for record in pending if record["id"] not in existing)
    updated = len(pending) - inserted
    print(
        f"{len(records)} records: "
        f"{inserted} insert, {updated} update, {skipped} unchanged"
    )

    if not pending:
        _update_meta(engine, len(records))
        return

    # Embed and commit in slices: a failure at row 9,000 keeps the first 8,500,
    # and a re-run skips them as unchanged.
    for start in range(0, len(pending), COMMIT_EVERY):
        _embed_and_write(engine, pending[start : start + COMMIT_EVERY], workers)
        print(f"  {min(start + COMMIT_EVERY, len(pending))}/{len(pending)} embedded and written")

    _update_meta(engine, len(records))


def _embed_and_write(engine, pending: list[dict], workers: int) -> None:
    embeddings = embed_many([record["content"] for record in pending], task_type=RETRIEVAL_DOCUMENT, workers=workers)

    with engine.begin() as conn:
        for record, embedding in zip(pending, embeddings):
            conn.execute(
                UPSERT_SQL,
                {
                    "id": record["id"],
                    "doc_type": record["doc_type"],
                    "code": record.get("code"),
                    "system": record.get("system"),
                    "make": record.get("make"),
                    "model": record.get("model"),
                    "year_from": record.get("year_from"),
                    "year_to": record.get("year_to"),
                    "title": record["title"],
                    "content": record["content"],
                    "citation": record["citation"],
                    "source_url": record.get("source_url"),
                    "license": record["license"],
                    "embedding_model": settings.embedding_model,
                    "embedding_dim": settings.embedding_dim,
                    "embedding": to_pgvector(embedding),
                },
            )


def _update_meta(engine, chunk_count: int) -> None:
    from datetime import datetime, timezone

    today = datetime.now(timezone.utc).strftime("%Y.%m.%d")
    with engine.begin() as conn:
        current = conn.execute(text("SELECT kb_version FROM kb_meta WHERE id = 1")).scalar()
        sequence = 1
        if current and current.startswith(f"{today}-"):
            try:
                sequence = int(current.rsplit("-", 1)[1]) + 1
            except ValueError:
                pass
        version = f"{today}-{sequence}"
        conn.execute(META_SQL, {"kb_version": version, "embedding_model": settings.embedding_model})
    print(f"kb_meta updated: kb_version={version} chunk_count={chunk_count}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ingest the AutoIntel knowledge base.")
    parser.add_argument("--kb-dir", type=Path, default=KB_DIR)
    parser.add_argument("--workers", type=int, default=2, help="concurrent 100-text embedding batches")
    parser.add_argument("--dry-run", action="store_true", help="validate only; no DB writes, no embeddings")
    args = parser.parse_args(argv)

    records = load_records(args.kb_dir)
    problems = validate(records) + validate_versions(records)
    for ids in duplicate_content(records):
        problems.append(f"identical content under ids {', '.join(ids[:5])}")
    if problems:
        print(f"{len(problems)} validation problem(s):", file=sys.stderr)
        for problem in problems[:20]:
            print(f"  - {problem}", file=sys.stderr)
        return 1

    by_type = Counter(record["doc_type"] for record in records)
    duplicates = duplicate_codes(records)
    print(f"loaded {len(records)} records from {args.kb_dir}")
    print("by doc_type: " + ", ".join(f"{name}={count}" for name, count in sorted(by_type.items())))
    if duplicates:
        print(f"warning: duplicate dtc codes: {duplicates}", file=sys.stderr)

    if args.dry_run:
        print("dry run: no embeddings requested, no database writes")
        return 0

    ingest(records, workers=args.workers)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
