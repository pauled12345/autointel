---
name: autointel-ai-engineering
description: Rules for changing AutoIntel's LLM/RAG pipeline - prompts, the Diagnosis schema, retrieval, embeddings, caching, and the eval harness. Use before editing backend/ai, backend/rag, backend/prompts, backend/services/llm_service.py, or backend/eval.
---

# AutoIntel AI engineering

The design spec is `RAG.md` at the repo root. These are the invariants that
spec and the code rely on; breaking one silently degrades answers.

## Contract

- `backend/ai/schemas.py::Diagnosis` is the wire format the mobile app reads
  from `fault_codes.ai_explanation`. Adding fields is fine; renaming or
  removing one breaks the app.
- **Bump `prompt_version`** (`backend/utils/config.py` and `.env.example`)
  whenever a prompt, the schema, or post-processing changes. It is stamped on
  every answer and is part of the diagnosis cache key, so a bump is what
  invalidates stale cached answers.
- The model never decides provenance: `_finalize` in `llm_service.py` drops
  unknown source ids, rewrites citations from the retrieved chunk, and caps
  confidence by evidence (exact DTC = medium, plus vehicle-specific TSB/manual
  = high, otherwise low).

## Failure behaviour

- Fail open: retrieval, embedding, cache, and provider errors degrade to a
  low-confidence fallback. A diagnostic route must never return 500 because of
  the AI stack.
- Only `TransientError` is retried (`ai/resilience.py`). Translate SDK
  exceptions in the client; never retry auth or bad-request errors.
- With `RAG_ENABLED=true` and no chunks, return the no-evidence fallback
  instead of calling the model.
- Never cache a fallback (offline / unavailable / unparseable / no-evidence):
  caching one would pin an outage answer for that code.

## Data

- Knowledge-base rows: `backend/rag/kb/public/*.jsonl` (committed, public
  domain only) and `kb/private/` (gitignored, anything licensed). Every row
  needs `citation` and `license`. Validate with `python -m rag.ingest --dry-run`.
- `embedding_model` and `embedding_dim` are pinned per row; changing the model
  means re-ingesting.

## Verifying a change

From `backend/` with the venv:

1. `python -m pytest tests` - offline unit tests, no keys or DB needed.
2. `python -m rag.selftest` - retrieval sanity (skips without an ingested KB).
3. `python -m eval.run_eval --label <name>` before and after the change;
   compare `fact_coverage`, `fallback_correctness`, latency. A change that
   isn't measured hasn't been shown to help.
