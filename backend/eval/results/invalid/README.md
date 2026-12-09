# Invalid eval runs (kept for the record, not for comparison)

The valid comparison is `../baseline-openai-20261209-112814.json` vs
`../rag-openai-20261209-113213.json`.

| File | Why it doesn't count |
|---|---|
| `smoke-20261209-103920.json` | 2-question smoke test of the harness |
| `baseline-20261209-104258.json`, `rag-obdex-20261209-104320.json` | Gemini free tier (20 requests/day) rate-limited the run; aborted after 12 and 3 items |
| `baseline-20261209-104807.json`, `rag-obdex-20261209-105032.json` | Quota already exhausted; every answer was a fallback or KB-only |
| `rag-openai-20261209-112319.json` | Judge did not see the reference material, so prices quoted verbatim from OBDex were scored as fabricated (reported 0.967 hallucination rate) |
| `baseline-openai-20261209-111947.json` | Same run as above; re-run with the fixed judge for a like-for-like comparison |
