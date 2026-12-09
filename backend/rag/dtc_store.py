"""In-memory exact-match store for DTC records (the "exact" arm of hybrid RAG).

The knowledge-base JSONL is loaded once per process and indexed by code. This
arm needs no database, no embeddings and no network, so it works on SQLite,
on a fresh Render deploy before ingestion, and when the embedding API is down.
Vector and full-text search (``rag.retrieve``) add to it when Postgres has an
ingested KB.
"""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path

logger = logging.getLogger(__name__)

KB_DIR = Path(__file__).resolve().parent / "kb"

_lock = threading.Lock()
# code -> raw JSON line. Lines are parsed on lookup, so memory stays close to
# the file size instead of the several-times-larger cost of 9.5k dicts.
_index: dict[str, str] | None = None
_CODE_PREFIX = '"code": "'


def render_content(code: str, facts: dict) -> str:
    """The text that is embedded, full-text indexed, and shown to the model.

    Derived from ``facts`` rather than stored, so the file holds each
    description once."""
    parts = [f"{code} - {facts.get('title', '')}.", facts.get("description", "")]
    causes = facts.get("causes") or []
    if causes:
        parts.append(
            "Common causes: "
            + "; ".join(f"{cause['label']} ({cause['likelihood']} likelihood)" for cause in causes)
            + "."
        )
    if facts.get("symptoms"):
        parts.append("Symptoms: " + "; ".join(facts["symptoms"]) + ".")
    repair = [f"difficulty {facts.get('repair_difficulty', 'medium')}"]
    if facts.get("diy_possible") is not None:
        repair.append("DIY possible" if facts["diy_possible"] else "workshop recommended")
    if facts.get("estimated_cost"):
        repair.append(f"estimated cost {facts['estimated_cost']}")
    parts.append("Repair: " + ", ".join(repair) + ".")
    flags = facts.get("flags") or {}
    parts.append(
        "Check engine light: {}. Limp mode possible: {}.".format(
            "yes" if flags.get("mil") else "no",
            "yes" if flags.get("limp_mode_possible") else "no",
        )
    )
    if facts.get("related_codes"):
        parts.append("Related codes: " + ", ".join(facts["related_codes"]) + ".")
    return " ".join(part for part in parts if part)


def hydrate(row: dict) -> dict:
    """Fills ``content`` from ``facts`` for rows that store facts only."""
    if not row.get("content") and row.get("facts") and row.get("code"):
        row["content"] = render_content(row["code"], row["facts"])
    return row


def _code_of(line: str) -> str | None:
    """Reads the code without parsing the whole line (fast cold start)."""
    start = line.find(_CODE_PREFIX)
    if start == -1:
        return None
    start += len(_CODE_PREFIX)
    end = line.find('"', start)
    return line[start:end].upper() if end != -1 else None


def _load(kb_dir: Path) -> dict[str, str]:
    index: dict[str, str] = {}
    paths = sorted((kb_dir / "public").glob("*.jsonl")) + sorted((kb_dir / "private").glob("*.jsonl"))
    for path in paths:
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line or line.startswith("#") or '"facts"' not in line:
                    continue
                code = _code_of(line)
                if code:
                    # Public files are read first, so a private row for the
                    # same code overrides the public one.
                    index[code] = line
    logger.info("dtc_store loaded %d codes", len(index))
    return index


def _get_index() -> dict[str, str]:
    global _index
    if _index is None:
        with _lock:
            if _index is None:
                _index = _load(KB_DIR)
    return _index


def lookup(code: str | None) -> dict | None:
    """Returns the KB row for ``code`` (with ``facts``), or None. Never raises."""
    if not code:
        return None
    try:
        line = _get_index().get(code.strip().upper())
        if line is None:
            return None
        row = json.loads(line)
        if row.get("doc_type") != "dtc" or not row.get("facts"):
            return None
        return hydrate(row)
    except Exception as exc:
        logger.warning("dtc_store lookup failed: %s", exc)
        return None


_version: str | None = None


def version() -> str | None:
    """Short hash of the KB files' header lines (they name the upstream commit),
    so rebuilding the KB changes the diagnosis cache key."""
    global _version
    if _version is None:
        import hashlib

        digest = hashlib.sha256()
        for path in sorted((KB_DIR / "public").glob("*.jsonl")) + sorted((KB_DIR / "private").glob("*.jsonl")):
            with path.open(encoding="utf-8") as handle:
                digest.update(f"{path.name}|{handle.readline()}|{path.stat().st_size}".encode())
        _version = digest.hexdigest()[:12]
    return _version


def count() -> int:
    try:
        return len(_get_index())
    except Exception:
        return 0


def as_chunk(row: dict) -> dict:
    """The row in the shape ``rag.retrieve`` returns for every arm."""
    return {
        "id": row["id"],
        "doc_type": row["doc_type"],
        "code": row["code"],
        "title": row["title"],
        "content": row["content"],
        "citation": row["citation"],
        "make": row.get("make"),
        "model": row.get("model"),
        "similarity": 1.0,
    }


def reset() -> None:
    """Drops the cached index (tests and re-builds)."""
    global _index, _version
    with _lock:
        _index = None
        _version = None
