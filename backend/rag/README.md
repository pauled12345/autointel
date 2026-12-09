# Knowledge base (RAG)

Hybrid retrieval over all 9,533 generic OBD-II codes: exact DTC lookup plus
pgvector similarity plus Postgres full-text search, fused with reciprocal rank
fusion.

## 0. Data source and how answers stay grounded

`kb/public/obdex_dtc.jsonl` is generated from
[OBDex](https://github.com/foerbsnavi/OBDex) (CC0 / public domain; every code
rewritten from at least two verified sources such as CARB 13 CCR 1968.2,
manufacturer documents and NHTSA bulletins). Rebuild it with:

```bash
git clone --depth 1 https://github.com/foerbsnavi/OBDex <dir>
python -m rag.build_kb --obdex-dir <dir>/data/generic
```

Each row stores structured `facts`; the embedded `content` is rendered from them
at load time (`rag.dtc_store.render_content`).

| Layer | Where | What it guarantees |
|---|---|---|
| Exact arm | `rag/dtc_store.py` (in memory, no DB/network) | A known code is always grounded, even on SQLite or before ingest |
| Vector + FTS arms | `rag/retrieve.py` (Postgres) | Symptom/free-text queries; skipped while `kb_chunks` is empty |
| Evidence lock | `services/llm_service.py::_lock_to_evidence` | Causes, symptoms, cost, difficulty copied verbatim from the record; severity never below the record; record always cited |
| Price guard | `_drop_unsupported_prices` | Sentences quoting a price absent from the material are removed |
| KB-only answer | `_kb_only` | Provider down / no key / bad JSON: answer from the record alone (medium confidence, cited) |
| No-evidence fallback | `_no_evidence_diagnosis` | Unknown code: low confidence, no causes, no model call |

The legacy hand-written 40-row file is kept in `kb/legacy/` (not loaded); its
"SAE J2012 / public-domain" label was not accurate.
The design and rationale are in [`../../RAG.md`](../../RAG.md).

## 1. One-time database setup

Run the bootstrap DDL against Postgres/Neon (idempotent):

```bash
psql "$DATABASE_URL" -f backend/rag/bootstrap.sql
```

The baseline Alembic migration creates the same tables and indexes, so
`alembic upgrade head` is an alternative. Postgres still needs the `vector`
extension available (Neon has it).

## 2. Ingest

From `backend/`, with the venv active:

```bash
python -m rag.ingest --dry-run   # validate the dataset; no DB, no network
python -m rag.ingest             # embed changed rows and upsert
python -m rag.ingest --workers 4 # more concurrent 100-text batches
```

Embeddings use `batchEmbedContents` (100 texts per request, ~96 requests for
the full KB) and are committed every 500 rows, so an interrupted run resumes
where it stopped.

```bash
```

Records live in `rag/kb/public/*.jsonl` (committed) and
`rag/kb/private/*.jsonl` (gitignored). One JSON object per line:

```json
{"id": "dtc-p0171", "doc_type": "dtc", "code": "P0171",
 "system": "fuel_air_metering", "make": null, "model": null,
 "year_from": null, "year_to": null,
 "title": "P0171 - System Too Lean (Bank 1)",
 "content": "P0171: ...", "citation": "SAE J2012 - P0171 ...",
 "source_url": null, "license": "public-domain"}
```

`make`/`model`/`year_*` set to `null` mean "generic, applies to every vehicle".
Re-running is safe: rows whose content, citation, and embedding model are
unchanged are skipped without spending an embedding call.

## 3. Retrieve

```python
from rag.retrieve import format_context, retrieve

chunks = retrieve(
    "rough idle after a cold start",
    code="P0171",
    make="Toyota",
    model="Harrier",
    year=2017,
)
```

| Arm | Source | Weight | Limit |
|---|---|---|---|
| `exact` | `code = :code` (DTC and cost rows) | 3.0 | 3 |
| `vec` | pgvector cosine distance | 1.0 | 20 |
| `fts` | `to_tsvector('english', content)` | 1.0 | 20 |

The fault code is stripped from the free-text arms so a mixed query such as
`"P0171 rough idle"` still matches symptom text. A hit found only by the vector
arm is dropped when its cosine similarity is below `RAG_MIN_SIMILARITY`.

Retrieval fails open: it returns `[]` when `RAG_ENABLED=false`, when the
database is not Postgres, or when anything goes wrong, so a KB outage degrades
the answer instead of breaking the route.

## 4. Self-test

```bash
python -m rag.selftest
```

Runs ten known queries and checks that the expected code is retrieved. It
reports `SKIP` (exit 0) when RAG is disabled or the KB is empty, so it is safe
to run before ingestion.

## Settings

| Variable | Default | Purpose |
|---|---|---|
| `RAG_ENABLED` | `false` | Master switch for retrieval |
| `EMBEDDING_MODEL` | `gemini-embedding-001` | Embedding model, pinned per row |
| `EMBEDDING_DIM` | `768` | Must match the `vector(N)` column |
| `RAG_TOP_K` | `6` | Chunks returned after fusion |
| `RAG_MIN_SIMILARITY` | `0.45` | Vector-only floor |

## Licensing

Every row carries a `citation` and a `license`. Public-domain material may be
committed under `kb/public/`; anything licensed or scraped belongs in
`kb/private/`, which is gitignored.
