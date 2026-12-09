# RAG.md — Hybrid Retrieval for AutoIntel

**Status:** implemented (see the rollout checklist in section 13 for what is still open)
**Date:** 2026-11-25
**Scope:** add grounded retrieval (exact DTC lookup + vector search) to the existing
FastAPI backend, without new infrastructure.

---

## 0. TL;DR

AutoIntel already answers "what is P0171?" with a bare LLM call — fast, but it can
invent causes, procedures and prices. RAG fixes that **only if it is hybrid**:

```
query ──┬─→ exact DTC lookup (deterministic, ~5 ms)  ─┐
        ├─→ vector search   (pgvector,   ~10 ms)      ├─→ RRF merge ─→ grounded prompt ─→ JSON + sources
        └─→ full-text search(Postgres,   ~10 ms)      ┘
```

* Exact match wins whenever a code is present. Never make the common case slower.
* Vectors are for the long tail: symptoms, TSBs, manual excerpts.
* Every answer cites `[S1]…[Sn]`; unsupported claims are dropped.
* Results are cached per `(code, make, model, year)`.

**No new services.** Neon already hosts Postgres; it supports `pgvector`.
Embeddings come from the Gemini key you already use.

---

## 1. What you have today

| Piece | File | Role in the new design |
|---|---|---|
| LLM wrapper | `backend/ai/llm_client.py` | unchanged (`explain`/`chat`) |
| Diagnosis logic | `backend/services/llm_service.py` | becomes the orchestrator: retrieve → prompt → parse → cache |
| Prompt | `backend/prompts/diagnostic_prompt.py` | gains a `REFERENCE MATERIAL` block + citation rules |
| Fault-code route | `backend/routes/diagnostics.py` | passes the vehicle (make/model/year) into the diagnosis |
| Chat route | `backend/routes/chat.py` | retrieves on the last user message |
| DB | `backend/alembic/versions/` | Alembic owns the schema; `create_all` only in development/test |
| Driver | `psycopg2-binary` | works with pgvector as-is |
| Repo | public on GitHub | **constrains what data you may commit** (see §6.1) |

Already installed and reusable: `httpx` (embedding calls), `sqlalchemy`, `psycopg2`.
Nothing else is required except the small `pgvector` Python package.

---

## 2. Non-goals

Do **not** do these in v1:

* chunking + embedding the whole codebase
* a reranker model
* Pinecone / Weaviate / Qdrant (another account, another failure point)
* PDF parsing at runtime (hand-curate 30 excerpts instead)
* letting the model compute repair costs — costs are curated rows, quoted verbatim
* auto-ingesting copyrighted service manuals into a **public** repo

---

## 3. Data model

Run once per database (Neon SQL editor or the bootstrap in §7):

```sql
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
    license         TEXT NOT NULL,                -- 'public-domain', 'cc-by-4.0', 'internal'
    embedding_model TEXT NOT NULL,                -- pin it; see §16
    embedding_dim   INT  NOT NULL,
    embedding       vector(768) NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Approximate nearest neighbour (cosine). Sequence scan is fine at 5k rows,
-- but the index costs nothing and avoids a rewrite later.
CREATE INDEX IF NOT EXISTS kb_chunks_embedding_idx
    ON kb_chunks USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);

-- Keyword arm of the hybrid search.
CREATE INDEX IF NOT EXISTS kb_chunks_fts_idx
    ON kb_chunks USING GIN (to_tsvector('english', content));

CREATE INDEX IF NOT EXISTS kb_chunks_code_idx   ON kb_chunks (code);
CREATE INDEX IF NOT EXISTS kb_chunks_scope_idx  ON kb_chunks (make, model);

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

CREATE TABLE IF NOT EXISTS kb_meta (
    id            INT PRIMARY KEY DEFAULT 1,
    kb_version    TEXT NOT NULL,
    embedding_model TEXT NOT NULL,
    chunk_count   INT NOT NULL,
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

SQLAlchemy equivalents live in a new `backend/models/kb.py` (`KbChunk`, `DiagnosisCache`,
`KbMeta`). The raw DDL above stays the source of truth for indexes; `create_all` will
create the tables but not the HNSW/FTS indexes, so run `backend/rag/bootstrap.sql` once.

**Why 768 dims:** `gemini-embedding-001` supports 768/1536/3072. 768 is 4× smaller,
plenty for ~5k short automotive chunks, and keeps the vector column + index inside
Neon's free tier. Verified working on your key.

---

## 4. The vector dataset

### 4.1 Sources (license-clean only — the repo is public)

| Source | doc_type | Volume | License |
|---|---|---|---|
| Open DTC lists (Wikipedia-derived, gov datasets, open GitHub lists) | `dtc` | 300–600 codes | public-domain / CC-BY |
| Your own curated notes (severity, Kenyan repair cost bands) | `cost` | 20–40 rows | internal |
| Hand-written manual/TSB excerpts (paraphrased, not copied verbatim) | `tsb` / `manual` | 20–40 chunks | internal |

Rules:

1. **No scanned/paywalled service manuals in the repo.** Paraphrase into your own
   words, cite the document id, keep the raw PDF outside the repo.
2. Anything you cannot publish goes in `backend/rag/kb/private/` and is **gitignored**.
   The public repo ships only `backend/rag/kb/public/*.jsonl`.
3. Every record carries `license` and `citation`. No exceptions — the app displays them.

### 4.2 Record format (`backend/rag/kb/public/dtc.jsonl`)

One JSON object per line. `content` is what gets embedded and shown to the model;
the other fields are metadata and must be repeated inside `content` (the model only
sees `content`).

```json
{"id":"dtc-p0171","doc_type":"dtc","code":"P0171","system":"fuel_air_metering",
 "make":null,"model":null,"year_from":null,"year_to":null,
 "title":"P0171 — System Too Lean (Bank 1)",
 "content":"P0171: System Too Lean (Bank 1). The ECU has detected more oxygen in the exhaust than expected, meaning the engine is running lean: too much air or too little fuel on bank 1. Common causes: vacuum/intake leak after the MAF, dirty or failing mass air flow sensor, weak fuel pump or clogged fuel filter, leaking or stuck-open injector on bank 1, exhaust leak before the O2 sensor, faulty PCV or EVAP purge valve. Symptoms: rough or surging idle, hesitation, misfire, poor fuel economy, occasional stall. Severity: medium. Typical checks: smoke-test the intake, compare MAF g/s to spec at idle, check fuel trims (LTFT positive indicates a lean condition), inspect O2 sensor switching.",
 "citation":"SAE J2012 — P0171 (system too lean, bank 1)",
 "source_url":"https://example.org/dtc-list",
 "license":"public-domain"}
```

```json
{"id":"tsb-toyota-tsb-0012-19-p3","doc_type":"tsb","code":"P0171","system":"fuel_air_metering",
 "make":"Toyota","model":"Harrier","year_from":2013,"year_to":2020,
 "title":"Toyota TSB T-SB-0012-19 — intake leak at the throttle body gasket",
 "content":"On 2013-2020 Toyota Harrier 2.0 petrol engines, a P0171 with positive long-term fuel trim at idle and normal trim at cruise is often caused by a leaking throttle-body gasket rather than a failing MAF. Recommended procedure: smoke-test the intake with the engine idling, inspect the gasket for cracks or flattening, replace the gasket, clear the codes and re-check fuel trims after 20 minutes of driving. Do not replace the MAF before the smoke test.",
 "citation":"Toyota TSB T-SB-0012-19, p.3 (paraphrased)",
 "source_url":null,
 "license":"internal"}
```

```json
{"id":"cost-us-p0171-diagnostic","doc_type":"cost","code":"P0171","system":"fuel_air_metering",
 "make":null,"model":null,"year_from":null,"year_to":null,
 "title":"P0171 - typical US repair cost bands",
 "content":"Curated cost bands for P0171 in the United States (2026): intake smoke test $50-$150; throttle-body gasket $20-$60 (part) plus $80-$200 labour; mass air flow sensor cleaning $20-$50; MAF replacement $150-$400 depending on make; fuel-pump diagnosis $75-$150. These are bands, not quotes; always confirm with the workshop.",
 "citation":"AutoIntel curated cost notes, US 2026",
 "source_url":null,
 "license":"internal"}
```

### 4.3 Chunking rules

| doc_type | Rule |
|---|---|
| `dtc` | **One chunk per code.** Never split a code across chunks. 150–300 tokens. |
| `cost` | One chunk per code (all cost bands together). Never let the model average them. |
| `tsb` / `manual` | 500–800 tokens, 15% overlap, keep section headings in the text |
| metadata | Always repeated in `content` (make, model, year range, code) |

Why: exact-code retrieval only works if a code lives in exactly one predictable row.

### 4.4 Embedding

Endpoint (verified on your key, 2026-11-25):

```http
POST https://generativelanguage.googleapis.com/v1beta/models/gemini-embedding-001:embedContent?key=$GEMINI_API_KEY
Content-Type: application/json

{
  "model": "models/gemini-embedding-001",
  "content": {"parts": [{"text": "..."}]},
  "taskType": "RETRIEVAL_DOCUMENT",
  "outputDimensionality": 768
}
```

* Ingest uses `taskType: "RETRIEVAL_DOCUMENT"`.
* Queries use `taskType: "RETRIEVAL_QUERY"`.
* Using the wrong task type costs a few points of recall — don't mix them up.
* Use `httpx` (already a dependency) instead of the SDK: the installed
  `google-generativeai==0.8.3` predates these models and its `embed_content`
  signature does not expose `outputDimensionality`.

```python
# backend/rag/embedder.py
import httpx
from utils.config import settings

_BASE = "https://generativelanguage.googleapis.com/v1beta"


def embed_one(text: str, task_type: str) -> list[float]:
    payload = {
        "model": f"models/{settings.embedding_model}",
        "content": {"parts": [{"text": text}]},
        "taskType": task_type,
        "outputDimensionality": settings.embedding_dim,
    }
    with httpx.Client(timeout=60) as client:
        r = client.post(
            f"{_BASE}/models/{settings.embedding_model}:embedContent",
            params={"key": settings.gemini_api_key},
            json=payload,
        )
        r.raise_for_status()
        return r.json()["embedding"]["values"]


def to_pgvector(values: list[float]) -> str:
    """pgvector accepts a literal string like '[0.1,0.2,...]'."""
    return "[" + ",".join(f"{v:.6f}" for v in values) + "]"
```

Ingestion can serialise this with a 5-way `ThreadPoolExecutor`; ~5k chunks ≈ 5–10
minutes, once. `batchEmbedContents` is a later optimisation, not required.

### 4.5 Size and cost check

| Item | Value |
|---|---|
| 5,000 chunks × 768 dims × 4 bytes | ≈ 15 MB raw vectors |
| HNSW index overhead | ≈ 10–20 MB |
| Neon free storage | 512 MB → fine |
| Ingest embeddings | one-off, free-tier |
| Per-query embedding | 1 request, ~200–400 ms |
| Generation | 1 request, ~1–3 s (gemini-3.5-flash) |

---

## 5. Ingestion pipeline

New layout:

```
backend/rag/
  __init__.py
  bootstrap.sql
  embedder.py
  ingest.py          # python -m rag.ingest
  retrieve.py        # exact + vector + fts + RRF
  kb/
    public/*.jsonl   # committed
    private/         # gitignored
```

`ingest.py` behaviour:

1. Load every `*.jsonl` from `kb/public` and `kb/private`.
2. Validate required fields and that `content` repeats title/code/make/model.
3. Compute `id = sha256(source|citation|chunk_index)[:32]` when absent (idempotent).
4. Embed with `task_type="RETRIEVAL_DOCUMENT"`.
5. `INSERT ... ON CONFLICT (id) DO UPDATE` — safe to re-run.
6. Update `kb_meta` (`kb_version = YYYY.MM.DD-N`, `chunk_count`).
7. Print a summary: inserted / updated / skipped, plus a warning for any duplicate `code`
   in `doc_type='dtc'`.

Re-running after a data edit only rewrites the affected rows. After an **embedding model
change** you must re-embed everything (see §16): delete rows where
`embedding_model != :current` and re-ingest, or keep them and filter — never mix.

Run it against Neon from your laptop (Render does **not** run ingestion on boot):

```powershell
$env:DATABASE_URL="postgresql://...neon.tech/neondb?sslmode=require"
python -m rag.ingest
```

---

## 6. Retrieval

### 6.1 Scopes and filters

A chunk is in scope for a query when:

```
(code IS NULL OR code = :code)                          -- scope is applied by arm
AND (make  IS NULL OR make  = :make)
AND (model IS NULL OR model = :model)
AND (year_from IS NULL OR year_from <= :year)
AND (year_to   IS NULL OR year_to   >= :year)
```

Generality is encoded by `NULL` matching anything. A Toyota-specific TSB (make=Toyota)
is excluded for a Nissan; a generic DTC row (make=NULL) is included for everyone.

### 6.2 The three arms

**Arm A — exact (only when a code is known):**

```sql
SELECT id, content, citation, doc_type, make, model, 1.0 AS sim
FROM kb_chunks
WHERE doc_type IN ('dtc','cost') AND code = :code
  AND (make IS NULL OR make = :make)
ORDER BY (make IS NULL) ASC          -- make-specific rows first
LIMIT 3;
```

**Arm B — vector:**

```sql
SELECT id, content, citation, doc_type, make, model,
       1 - (embedding <=> :qvec::vector) AS sim
FROM kb_chunks
WHERE embedding_model = :model_name
  AND (make IS NULL OR make = :make)
  AND (model IS NULL OR model = :model)
  AND (year_from IS NULL OR year_from <= :year)
  AND (year_to   IS NULL OR year_to   >= :year)
ORDER BY embedding <=> :qvec::vector
LIMIT 20;
```

**Arm C — full-text:**

```sql
SELECT id, content, citation, doc_type, make, model,
       ts_rank_cd(to_tsvector('english', content), plainto_tsquery('english', :q)) AS rank
FROM kb_chunks
WHERE to_tsvector('english', content) @@ plainto_tsquery('english', :q)
  AND (make IS NULL OR make = :make)
ORDER BY rank DESC
LIMIT 20;
```

### 6.3 Fusion (reciprocal rank fusion)

```python
K = 60
score = {}
for arm, weight in (("exact", 3.0), ("vec", 1.0), ("fts", 1.0)):
    for rank, row in enumerate(results[arm], start=1):
        score[row.id] = score.get(row.id, 0.0) + weight / (K + rank)
```

* `exact` gets weight 3 → it beats semantic noise even if the vector arm disagrees.
* Merge duplicates by `id`, keep the best `citation`.
* Apply a floor: drop vector-only rows with `sim < 0.45` (calibrate on the eval set).
* Return top `k = 6` chunks. If both exact and vector are empty, return `[]`.

### 6.4 Fallbacks

| Situation | Behaviour |
|---|---|
| Exact DTC hit, no vector/TSB hits | Answer from the DTC record alone, `confidence: "medium"` |
| No exact hit, but vector ≥ threshold | Answer from excerpts, `confidence: "low"`, label "no exact code reference" |
| Nothing above threshold | Do **not** call the LLM for facts. Return the existing `_offline_explanation` shape with `confidence: "low"` and a "not enough reference data" note |
| DB/embedding call fails | Same as above — degrade, never 500 |

---

## 7. Bootstrap

> **Update (fix/production-readiness):** Alembic migration `0001` now creates the
> extension and the HNSW/GIN indexes, Render runs `alembic upgrade head` on
> deploy, and `python -m database.schema_check` verifies them. The text below is
> kept for hand-managed databases only.

`backend/rag/bootstrap.sql` = the DDL from §3. Run it once per Neon database.
If you prefer automatic setup, add to `main.py` **before** `create_all`:

```python
from sqlalchemy import text

@app.on_event("startup")
def on_startup():
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(bind=engine)
```

Guard it — SQLite has no `vector` extension and will raise, not just warn:

```python
if settings.database_url.startswith("postgresql"):
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
```

Local SQLite then simply skips the vector tables (§12, `RAG_ENABLED=false`).

---

## 8. Generation contract

### 8.1 Prompt

`prompts/diagnostic_prompt.py` gains a `context` argument and this contract:

```
You are AutoIntel's diagnostic assistant.

Use ONLY the REFERENCE MATERIAL below for factual claims about fault codes,
causes, procedures, part numbers and costs. If the material does not support a
claim, omit the claim. Never invent part numbers, procedures or prices.
Cite the bracketed ids you actually used in "sources".

VEHICLE: 2017 Toyota Harrier (petrol)          <- omit if unknown
DETECTED CODE: P0171
LIVE PID SNAPSHOT: {"RPM": 780, "LTFT_B1": 12.5}
DRIVER SYMPTOMS: "shakes at idle when cold"

REFERENCE MATERIAL
[S1] (dtc, P0171, SAE J2012) P0171: System Too Lean (Bank 1). ...
[S2] (tsb, Toyota Harrier 2013-2020, T-SB-0012-19) On 2013-2020 Toyota Harrier ...
[S3] (cost, P0171, US 2026) intake smoke test $50-$150; ...

Return JSON only, exactly this shape:
{
  "plain_explanation": "...",
  "likely_causes": ["..."],
  "symptoms": ["..."],
  "severity": "low|medium|high",
  "recommended_action": "...",
  "repair_difficulty": "easy|medium|hard",
  "estimated_cost": "...",              // quote the cost band verbatim if present
  "sources": [{"id": "S1", "citation": "SAE J2012 — P0171"}],
  "confidence": "low|medium|high"
}
```

`confidence` rules (put them in the prompt *and* enforce them in code):

* `high` → exact DTC row **and** a make-specific TSB/excerpt was retrieved
* `medium` → exact DTC row only
* `low` → no exact row, only semantic excerpts, or partial coverage

### 8.2 Server-side guard

After parsing, validate every `sources[].id` against the retrieved set. Drop unknown
ids. If `sources` is empty and `confidence != "low"`, downgrade to `low`.
This is cheap and catches most prompt drift.

### 8.3 API shape (backward compatible)

`ai_explanation` is stored as JSON on `FaultCode`, so adding keys breaks nothing:

```json
{
  "plain_explanation": "...",
  "likely_causes": ["..."],
  "symptoms": ["..."],
  "severity": "medium",
  "recommended_action": "...",
  "repair_difficulty": "medium",
  "estimated_cost": "$100 - $400",
  "sources": [{"id": "S1", "citation": "SAE J2012 — P0171"}],
  "confidence": "high",
  "kb_version": "2026.11.25-1"
}
```

`FaultCodeOut` keeps its current fields; the app reads the extra keys from the JSON.

---

## 9. Caching

Every call to `explain_fault_code` currently hits the LLM. With a cache, a repeated scan
is ~10 ms and free.

```python
cache_key = sha256(f"{code}|{make}|{model}|{year}|{PROMPT_VERSION}".encode()).hexdigest()
```

* Hit → return `result_json` unchanged.
* Miss → run retrieval + LLM, insert with `ON CONFLICT DO UPDATE`.
* Bump `PROMPT_VERSION` whenever the prompt or KB version changes.
* The cache is per-code, not per-user: the diagnosis does not depend on the driver.

---

## 10. Code changes by file

| File | Change |
|---|---|
| `backend/requirements.txt` | `+ pgvector>=0.3.6` (pin the resolved version in the lockfile) |
| `backend/utils/config.py` | `+ embedding_model="gemini-embedding-001"`, `embedding_dim=768`, `rag_enabled=True`, `rag_top_k=6`, `rag_min_similarity=0.45` |
| `backend/models/kb.py` | **new** — `KbChunk`, `DiagnosisCache`, `KbMeta` |
| `backend/rag/*` | **new** — see §5 |
| `backend/main.py` | `CREATE EXTENSION` on startup; ensure models are imported |
| `backend/prompts/diagnostic_prompt.py` | add `context` block, citation + confidence rules |
| `backend/prompts/chat_prompt.py` | add "use retrieved context, cite it" rule |
| `backend/services/llm_service.py` | retrieve → build prompt → parse → validate sources → cache |
| `backend/routes/diagnostics.py` | load the vehicle and pass `make/model/year` into `explain_fault_code` |
| `backend/routes/chat.py` | retrieve on the last user message; return `sources` alongside `reply` |
| `mobile/lib/models/fault_code.dart` | parse `sources` + `confidence` |
| `mobile/lib/screens/diagnostics_screen.dart` | "Sources" section + confidence chip |

Suggested function shape:

```python
# services/llm_service.py
def explain_fault_code(
    code: str,
    raw_description: str | None = None,
    live_pids: dict | None = None,
    *,
    make: str | None = None,
    model: str | None = None,
    year: int | None = None,
) -> dict:
    if cached := _cache_get(code, make, model, year):
        return cached
    chunks = retrieve(query=f"{code} {raw_description or ''}", code=code,
                      make=make, model=model, year=year) if settings.rag_enabled else []
    if not chunks:
        return _offline_explanation(code)          # no facts without evidence
    result = _normalize(_call_llm(code, raw_description, live_pids, chunks))
    return _cache_put(code, make, model, year, result)
```

---

## 11. Evaluation (do not skip — this is the result you present)

Create `backend/eval/questions.jsonl` (30 items):

```json
{"question":"What causes P0171 on a 2017 Toyota Harrier?",
 "code":"P0171","make":"Toyota","model":"Harrier","year":2017,
 "expected_facts":["vacuum/intake leak","throttle body gasket","positive fuel trim"],
 "expected_source_codes":["P0171"]}
```

`backend/eval/run_eval.py` runs the pipeline with `rag_enabled` on and off and prints:

| Metric | Definition | Target |
|---|---|---|
| `hit@5` | a retrieved chunk contains an expected fact | ≥ 0.80 |
| `citation_precision` | cited ids that were actually in the retrieved set | ≥ 0.95 |
| `fact_support` | answered facts present in the retrieved chunks | ≥ 0.95 |
| `hallucination_rate` | facts asserted with no supporting chunk | baseline → **≤ 5%** |
| `p50 / p95 latency` | warm request | < 3 s / < 5 s |

Use an LLM judge for `fact_support`/`hallucination_rate` with a strict prompt
("mark supported only if the exact fact appears in the context"), and spot-check 10
answers by hand. Save results as `eval/results/<date>.json` so you can show the before/after.

Baseline: your current pipeline on the same 30 questions. Without it the numbers mean nothing.

---

## 12. Ops

| Concern | Action |
|---|---|
| Env vars | `EMBEDDING_MODEL`, `EMBEDDING_DIM=768`, `RAG_ENABLED=true`, `RAG_TOP_K=6`, `RAG_MIN_SIMILARITY=0.45` |
| Render | nothing new; ingestion runs locally against Neon |
| Cold start | unchanged (~30–60 s after 15 min idle) — retrieval adds no boot cost |
| Neon | run §3 DDL once; storage grows ~30 MB |
| Startup | `CREATE EXTENSION IF NOT EXISTS vector` must run before `create_all` |
| Local dev | `RAG_ENABLED=false` (or SQLite) → behaves exactly like today |

Latency budget, warm:

```
exact lookup      5 ms
query embedding 200-400 ms
vector + fts     10-20 ms
generation       1-3 s
------------------------------
total            1.3-3.5 s      (cache hit: ~10 ms)
```

Fail-open everywhere: a retrieval exception must never turn a 200 into a 500.

---

## 13. Rollout

- [~] **P0 — schema**: `models/kb.py`, Alembic `0001` (extension + indexes), startup schema check done; **not yet applied to Neon**
- [~] **P1 — dataset**: 9,533 DTCs from OBDex (CC0, cited per code, costs included); **no make-specific TSB/manual rows yet**, so confidence tops out at medium
- [~] **P2 — ingest**: batched + resumable `python -m rag.ingest` ready; **not yet run against Neon** (exact arm works without it)
- [x] **P3 — retrieve**: exact (in-memory store) + vector + FTS + RRF; `rag.selftest` 10/10
- [x] **P4 — generate**: grounded prompt, source validation, confidence cap, evidence lock, price guard, KB-only answers
- [x] **P5 — cache**: `diagnosis_cache` per code + vehicle + prompt/KB/model version
- [x] **P6 — chat**: retrieval on the last message + `sources` in the response (mobile chat UI does not show them yet)
- [ ] **P7 — eval**: 30 questions, RAG vs baseline numbers recorded
- [x] **P8 — mobile**: sources list + confidence chip on the diagnosis dialog

### Definition of done

1. `POST /diagnostics/fault-codes` with `P0171` on a Toyota returns valid JSON with
   `sources[]` and `confidence`, in < 5 s warm.
2. The same request twice: second is a cache hit (< 100 ms server time).
3. An unknown code (`P9999`) returns the low-confidence fallback, **not** invented causes.
4. Deleting a KB row changes the answer on the next uncached request — proving the
   answer comes from retrieval, not model memory.
5. Eval report exists with both columns filled (baseline vs RAG).

---

## 14. Risks

| Risk | Mitigation |
|---|---|
| **Public repo + copyrighted manuals** | paraphrase; `kb/private/` gitignored; every row has `license` |
| Embedding model deprecation (2.5-flash was retired mid-2026) | pin model in config; store `embedding_model` per row; re-embed job |
| Dimension mismatch after a model swap | `embedding_dim` column + `WHERE embedding_model = :current` filter |
| Retrieval noise on short inputs ("P0300") | exact arm weight 3.0; drop vector rows below threshold |
| Duplicate DTC rows (two sources, same code) | ingest warns; keep one canonical row per code, others as `doc_type='tsb'` |
| Free-tier latency | cache; keep `k=6`; no reranker |
| Model still hallucinates | server-side source validation + confidence downgrade + eval gate |

---

## 15. Appendix — reference queries

**Similarity search, copy-paste:**

```sql
-- :qvec is a '[0.1,0.2,...]' literal
SELECT id, doc_type, code, title, citation,
       1 - (embedding <=> :qvec::vector) AS similarity
FROM kb_chunks
WHERE embedding_model = :model
ORDER BY embedding <=> :qvec::vector
LIMIT 10;
```

**Exact lookup with make preference:**

```sql
SELECT id, title, content, citation
FROM kb_chunks
WHERE doc_type = 'dtc' AND code = 'P0171'
ORDER BY (make IS NULL) ASC, created_at ASC
LIMIT 3;
```

**Cache hit check:**

```sql
SELECT result_json FROM diagnosis_cache WHERE cache_key = :key;
```

**Dataset sanity check (run after ingest):**

```sql
SELECT doc_type, count(*) FROM kb_chunks GROUP BY doc_type;
SELECT code, count(*) FROM kb_chunks WHERE doc_type='dtc'
GROUP BY code HAVING count(*) > 1;              -- must be empty
SELECT count(*) FROM kb_chunks WHERE embedding IS NULL;   -- must be 0
```

---

## 16. Later, not now

* `batchEmbedContents` for faster re-ingest
* hybrid weights tuned per query class
* knowledge-base admin endpoint (`POST /kb/reindex`, admin JWT)
* embeddings for fault-code *sessions* (cluster similar past sessions)
* reranker (`bge-reranker-base`) once the eval set is stable
