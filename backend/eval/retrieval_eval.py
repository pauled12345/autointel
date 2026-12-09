"""Retrieval-only evaluation: each arm on its own, fusion, and RRF weight sweeps.

No LLM is called, so this is cheap enough to run on every retrieval change.
The vector arm needs an ingested Postgres KB and the embedding key; the exact
arm works anywhere. Arms that can't run report null rather than zero.

    python -m eval.retrieval_eval --questions eval/questions_heldout.jsonl
    python -m eval.retrieval_eval --sweep          # also try alternative RRF weights
    python -m eval.retrieval_eval --k 5 --label pg-ingested

Writes eval/results/retrieval-<label>-<timestamp>.json.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from eval import metrics
from eval.run_eval import DEFAULT_QUESTIONS, RESULTS_DIR, load_questions
from utils.config import settings

CONFIGS = {
    "exact_only": ("exact",),
    "vec_only": ("vec",),
    "fts_only": ("fts",),
    "vec+fts": ("vec", "fts"),
    "hybrid": ("exact", "vec", "fts"),
}

WEIGHT_SWEEP = [
    {"exact": 3.0, "vec": 1.0, "fts": 1.0},  # current default
    {"exact": 1.0, "vec": 1.0, "fts": 1.0},
    {"exact": 3.0, "vec": 2.0, "fts": 1.0},
    {"exact": 3.0, "vec": 1.0, "fts": 2.0},
    {"exact": 5.0, "vec": 1.0, "fts": 0.5},
]


def _query(item: dict) -> str:
    return " ".join(part for part in (item.get("code"), item.get("raw_description"), item.get("symptoms_query")) if part) or item["question"]


def run_config(items: list[dict], arms: tuple[str, ...], k: int) -> dict:
    from database.database import engine
    from rag.retrieve import _retrieve

    if engine.dialect.name != "postgresql" and "exact" not in arms:
        # These arms need Postgres; zeros would read as "measured and useless".
        return {"unavailable": "needs Postgres with an ingested KB", f"recall_at_{k}": None,
                f"precision_at_{k}": None, "mrr": None, f"ndcg_at_{k}": None,
                "latency_ms_p95": None, "by_category": {}}

    ranked, latencies, errors = [], [], 0
    for item in items:
        started = time.perf_counter()
        try:
            chunks = _retrieve(
                _query(item),
                code=item.get("code") or None,
                make=item.get("make"),
                model=item.get("model"),
                year=item.get("year"),
                top_k=k,
                arms_enabled=arms,
            )
        except Exception as exc:  # pragma: no cover - reported, not raised
            print(f"  retrieval failed: {exc!r}", file=sys.stderr)
            chunks, errors = [], errors + 1
        latencies.append((time.perf_counter() - started) * 1000)
        ranked.append(chunks)

    summary = metrics.ranking_summary(items, ranked, k)
    summary["returned_nothing"] = sum(1 for chunks in ranked if not chunks)
    summary["errors"] = errors
    summary["latency_ms_p50"] = _round(metrics.percentile(latencies, 0.5))
    summary["latency_ms_p95"] = _round(metrics.percentile(latencies, 0.95))
    summary["latency_ms_p99"] = _round(metrics.percentile(latencies, 0.99))
    summary["by_category"] = _by_category(items, ranked, k)
    return summary


def _by_category(items, ranked, k) -> dict:
    groups: dict[str, tuple[list, list]] = {}
    for item, chunks in zip(items, ranked):
        bucket = groups.setdefault(item.get("category", "uncategorised"), ([], []))
        bucket[0].append(item)
        bucket[1].append(chunks)
    return {name: metrics.ranking_summary(group, ranks, k) for name, (group, ranks) in sorted(groups.items())}


def _round(value):
    return round(value, 1) if value is not None else None


def _backend_note() -> str:
    from database.database import engine

    if engine.dialect.name != "postgresql":
        return "sqlite: only the bundled exact arm can run; vec/fts report empty results"
    return "postgresql"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--questions", type=Path, default=DEFAULT_QUESTIONS)
    parser.add_argument("--label", default="retrieval")
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--sweep", action="store_true", help="also evaluate alternative RRF weights")
    args = parser.parse_args(argv)

    settings.rag_enabled = True
    items = load_questions(args.questions)
    results: dict = {"configs": {}, "weight_sweep": []}

    for name, arms in CONFIGS.items():
        print(f"{name} ...", file=sys.stderr)
        results["configs"][name] = run_config(items, arms, args.k)

    if args.sweep:
        original = dict(settings.rag_weights)
        try:
            for weights in WEIGHT_SWEEP:
                settings.rag_weight_exact = weights["exact"]
                settings.rag_weight_vec = weights["vec"]
                settings.rag_weight_fts = weights["fts"]
                summary = run_config(items, CONFIGS["hybrid"], args.k)
                summary.pop("by_category")
                results["weight_sweep"].append({"weights": weights, **summary})
        finally:
            settings.rag_weight_exact = original["exact"]
            settings.rag_weight_vec = original["vec"]
            settings.rag_weight_fts = original["fts"]

    environment = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "questions": str(args.questions.name),
        "items": len(items),
        "k": args.k,
        "database": _backend_note(),
        "embedding_model": settings.embedding_model,
        "weights": settings.rag_weights,
    }
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    output = RESULTS_DIR / f"retrieval-{args.label}-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
    output.write_text(json.dumps({"environment": environment, **results}, indent=2), encoding="utf-8")

    k = args.k
    print(f"\n{environment['database']}\n")
    header = f"{'config':<12} {'R@' + str(k):>6} {'P@' + str(k):>6} {'MRR':>6} {'nDCG':>6} {'p95ms':>7}"
    print(header)
    print("-" * len(header))
    for name, summary in results["configs"].items():
        print(
            f"{name:<12} {_fmt(summary[f'recall_at_{k}'])} {_fmt(summary[f'precision_at_{k}'])} "
            f"{_fmt(summary['mrr'])} {_fmt(summary[f'ndcg_at_{k}'])} {_fmt(summary['latency_ms_p95'], 7)}"
        )
    for row in results["weight_sweep"]:
        w = row["weights"]
        print(f"weights exact={w['exact']} vec={w['vec']} fts={w['fts']}: MRR {_fmt(row['mrr'])} nDCG {_fmt(row[f'ndcg_at_{k}'])}")
    print(f"\nwritten to {output}")
    return 0


def _fmt(value, width: int = 6) -> str:
    return f"{value:>{width}.3f}" if isinstance(value, float) else f"{'n/a':>{width}}"


if __name__ == "__main__":
    raise SystemExit(main())
