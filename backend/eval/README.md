# Evaluation harness

Measures the diagnostic pipeline on a fixed set of 30 questions. Run this
**before** changing prompts, models, or adding retrieval — the baseline is the
number every later change has to beat.

## Run

From `backend/`, with the venv active:

```bash
python -m eval.run_eval --label baseline
python -m eval.run_eval --label rag --rag on       # requires an ingested KB
python -m eval.run_eval --label baseline --judge   # slower: one extra LLM call per item
python -m eval.run_eval --label smoke --limit 3    # quick sanity check
```

`--rag on` flips `settings.rag_enabled` for the run. It needs a Postgres
database with the knowledge base ingested; without one, every item returns the
low-confidence "no reference data" fallback.

Results are written to `eval/results/<label>-<timestamp>.json` (git-tracked, so
the before/after story survives). Each file records the environment (provider,
model, prompt version, whether a key was configured) alongside the items.

## Question format

One JSON object per line in `questions.jsonl`:

```json
{"question": "...", "code": "P0171", "make": "Toyota", "model": "Harrier",
 "year": 2017, "expected_facts": ["vacuum leak", "fuel trim"],
 "expected_source_codes": ["P0171"]}
```

Unknown-code cases add `"expect_fallback": true` and empty `expected_facts`.
They must come back with `confidence: "low"`, no likely causes, and no sources.

## Metrics

| Metric | Meaning | Current status |
|---|---|---|
| `fact_coverage` | Share of `expected_facts` present in the answer (deterministic phrase/token match) | available |
| `fallback_correctness` | Share of unknown-code cases handled safely | available |
| `grounded_ratio` | Share of answers with at least one citation | `--rag on` only |
| `hit_at_5` | A retrieved chunk contained an expected fact | `--rag on` only |
| `citation_precision` | Cited ids that were actually retrieved | `--rag on` only |
| `hallucination_rate` | Share of judged answers with at least one unsupported claim | `--judge` only |
| `latency_ms_p50/p95` | Warm request latency | available |

`null` means "not measurable in this configuration" — it is deliberately not
reported as `0`, which would look like a real score.

If the provider is down, the run stops after 5 consecutive failed/degraded
answers (tune with `--stop-after-failures`; `0` disables) instead of burning
30 items × 3 retries × timeout. `environment.aborted_early` records it.

## Limitations (by design, for now)

- Retrieval metrics are `null` unless `--rag on` is used **and** the knowledge
  base has been ingested into the configured Postgres database.
- Without an LLM key every answer is the offline fallback; the run warns loudly
  and should not be treated as a baseline.
