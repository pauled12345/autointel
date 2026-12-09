"""Runs the diagnostic pipeline over a fixed question set and reports metrics.

This is the measurement harness, not a unit test. Its job is to give every
later change (RAG, prompt edits, model swaps) a number to beat.

Usage, from backend/:

    python -m eval.run_eval --label baseline
    python -m eval.run_eval --label rag --rag on
    python -m eval.run_eval --label baseline --judge     # adds LLM-as-judge

Results are written to eval/results/<label>-<timestamp>.json so the before/after
comparison survives in the repo.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from ai.llm_client import _gemini_breaker, _openai_breaker, get_llm_client
from eval import metrics as ir
from services.llm_service import explain_with_retrieval, is_llm_configured
from utils.config import settings

EVAL_DIR = Path(__file__).resolve().parent
DEFAULT_QUESTIONS = EVAL_DIR / "questions.jsonl"
RESULTS_DIR = EVAL_DIR / "results"

_WORD = re.compile(r"[a-z0-9]+")

JUDGE_SYSTEM_PROMPT = (
    "You are a strict automotive fact-checker. Given a question and an answer, list only "
    "the claims in the answer that are not supported by well-established OBD-II knowledge, "
    "or that are fabricated (part numbers, procedures, prices). If a REFERENCE MATERIAL "
    "block is given, a claim stated in it counts as supported, including its prices and "
    "their currency. Ignore style and opinions. "
    'Return JSON only, exactly: {"unsupported_claims": ["..."]}. '
    "Use an empty list when everything is sound."
)


def load_questions(path: Path) -> list[dict]:
    items = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            items.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise SystemExit(f"{path}:{number}: invalid JSON ({exc})") from exc
    return items


def _normalise(text: str) -> str:
    return " ".join(_WORD.findall((text or "").lower()))


def _answer_text(diagnosis: dict) -> str:
    parts = [
        diagnosis.get("plain_explanation") or "",
        diagnosis.get("recommended_action") or "",
        diagnosis.get("estimated_cost") or "",
        " ".join(diagnosis.get("likely_causes") or []),
        " ".join(diagnosis.get("symptoms") or []),
    ]
    return _normalise(" ".join(parts))


def fact_is_covered(fact: str, haystack: str) -> bool:
    """Cheap, deterministic check: a fact counts when its phrase or all of its
    significant tokens appear in the answer. Deliberately not semantic — the
    LLM judge covers nuance when it is enabled."""
    needle = _normalise(fact)
    if not needle:
        return True
    padded = f" {haystack} "
    if f" {needle} " in padded:
        return True
    tokens = [token for token in needle.split() if len(token) > 2]
    return bool(tokens) and all(token in haystack for token in tokens)


def fact_coverage(item: dict, diagnosis: dict) -> float | None:
    facts = item.get("expected_facts") or []
    if not facts:
        return None
    text = _answer_text(diagnosis)
    return sum(1 for fact in facts if fact_is_covered(fact, text)) / len(facts)


def fallback_is_correct(diagnosis: dict) -> bool:
    """An unknown code must produce a low-confidence answer with no invented
    causes and no citations."""
    return (
        diagnosis.get("confidence") == "low"
        and not diagnosis.get("likely_causes")
        and not diagnosis.get("sources")
    )


def is_degraded(diagnosis: dict) -> bool:
    """True when the answer looks like a fallback rather than a real diagnosis.

    ``explain_fault_code`` degrades instead of raising, so the harness needs a
    signal that the provider is down; otherwise a broken key or outage would
    quietly look like a very bad score."""
    return (
        diagnosis.get("confidence") == "low"
        and not diagnosis.get("likely_causes")
        and not diagnosis.get("sources")
    )


def is_kb_only(item: dict, diagnosis: dict) -> bool:
    """True when the provider failed and the service answered from the KB record.

    Such an answer is accurate but involved no model, so counting it would
    flatter the model's scores."""
    if not settings.rag_enabled or not diagnosis:
        return False
    from rag import dtc_store

    record = dtc_store.lookup(item.get("code"))
    description = ((record or {}).get("facts") or {}).get("description")
    return bool(description) and diagnosis.get("plain_explanation") == description


def hit_at_k(item: dict, chunks: list[dict], k: int = 5) -> bool | None:
    """Whether any expected fact appears in the top-k retrieved chunks."""
    facts = item.get("expected_facts") or []
    if not facts or not chunks:
        return None
    text = _normalise(" ".join(chunk.get("content") or "" for chunk in chunks[:k]))
    return any(fact_is_covered(fact, text) for fact in facts)


def citation_precision(diagnosis: dict, chunks: list[dict]) -> float | None:
    """Share of cited ids that were actually in the retrieved set."""
    cited = {source.get("id") for source in diagnosis.get("sources") or []}
    if not cited:
        return None
    allowed = {f"S{index}" for index in range(1, len(chunks) + 1)}
    return len(cited & allowed) / len(cited)


def _breaker_is_open() -> bool:
    breaker = _gemini_breaker if settings.llm_provider == "gemini" else _openai_breaker
    return breaker.is_open


def _extract_json_object(raw: str) -> dict:
    text = (raw or "").strip().strip("`")
    if text.lower().startswith("json"):
        text = text[4:]
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise ValueError("judge returned no JSON object") from None
        data = json.loads(text[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError("judge did not return a JSON object")
    return data


def judge_answer(item: dict, diagnosis: dict, chunks: list[dict] | None = None) -> list[str] | None:
    """Lists unsupported claims. When the answer was grounded, the judge sees
    the same REFERENCE MATERIAL the model saw: otherwise a cost quoted
    verbatim from the KB looks "fabricated" and the metric measures the
    judge's ignorance instead of the model's faithfulness."""
    answer = json.dumps(
        {
            "plain_explanation": diagnosis.get("plain_explanation"),
            "likely_causes": diagnosis.get("likely_causes"),
            "symptoms": diagnosis.get("symptoms"),
            "recommended_action": diagnosis.get("recommended_action"),
            "estimated_cost": diagnosis.get("estimated_cost"),
        },
        ensure_ascii=False,
    )
    prompt = f"QUESTION: {item['question']}\nANSWER: {answer}"
    if chunks:
        from rag.retrieve import format_context

        prompt += f"\n\nREFERENCE MATERIAL\n{format_context(chunks)}"
    try:
        raw = get_llm_client().chat([{"role": "user", "content": prompt}], JUDGE_SYSTEM_PROMPT)
        claims = _extract_json_object(raw).get("unsupported_claims")
    except Exception as exc:  # judge failures must not abort the run
        print(f"  judge failed for {item['code']}: {exc}", file=sys.stderr)
        return None
    if not isinstance(claims, list):
        return None
    return [str(claim).strip() for claim in claims if str(claim).strip()]


def _percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


class UsageCapture(logging.Handler):
    """Collects the "llm usage" log records the clients emit, so the harness
    can report tokens per diagnosis without changing the client interface."""

    def __init__(self):
        super().__init__(level=logging.INFO)
        self.input_tokens = 0
        self.output_tokens = 0
        self.calls = 0

    def emit(self, record: logging.LogRecord) -> None:
        if record.getMessage() != "llm usage":
            return
        self.calls += 1
        self.input_tokens += getattr(record, "gen_ai.usage.input_tokens", None) or 0
        self.output_tokens += getattr(record, "gen_ai.usage.output_tokens", None) or 0

    def take(self) -> dict:
        snapshot = {"llm_calls": self.calls, "input_tokens": self.input_tokens, "output_tokens": self.output_tokens}
        self.calls = self.input_tokens = self.output_tokens = 0
        return snapshot


def summarise(records: list[dict], *, k: int = 5, price_in: float | None = None, price_out: float | None = None) -> dict:
    latencies = [r["latency_ms"] for r in records if r.get("latency_ms") is not None]
    coverage = [r["fact_coverage"] for r in records if r.get("fact_coverage") is not None]
    fallbacks = [r["fallback_correct"] for r in records if r.get("fallback_correct") is not None]
    judged = [r for r in records if r.get("unsupported_claims") is not None]
    grounded = [r for r in records if r.get("sources")]
    hits = [r["hit_at_5"] for r in records if r.get("hit_at_5") is not None]
    precisions = [r["citation_precision"] for r in records if r.get("citation_precision") is not None]

    kb_only = sum(1 for r in records if r.get("kb_only"))
    # Model-quality metrics exclude KB-only answers (no model was involved).
    model_records = [r for r in records if not r.get("kb_only")]
    coverage = [r["fact_coverage"] for r in model_records if r.get("fact_coverage") is not None]
    return {
        "items": len(records),
        "errors": sum(1 for r in records if r.get("error")),
        "kb_only_answers": kb_only,
        "fact_coverage": round(statistics.fmean(coverage), 3) if coverage else None,
        "fallback_correctness": round(statistics.fmean(fallbacks), 3) if fallbacks else None,
        "grounded_ratio": round(len(grounded) / len(records), 3) if records else None,
        "hit_at_5": round(sum(1 for hit in hits if hit) / len(hits), 3) if hits else None,
        "citation_precision": round(statistics.fmean(precisions), 3) if precisions else None,
        "hallucination_rate": (
            round(sum(1 for r in judged if r["unsupported_claims"]) / len(judged), 3)
            if judged
            else None
        ),
        "latency_ms_p50": round(_percentile(latencies, 0.5), 1) if latencies else None,
        "latency_ms_p95": round(_percentile(latencies, 0.95), 1) if latencies else None,
        "latency_ms_p99": round(_percentile(latencies, 0.99), 1) if latencies else None,
        **_ranking(records, k),
        **_usage(model_records, price_in, price_out),
    }


def _ranking(records: list[dict], k: int) -> dict:
    labelled = [r for r in records if r.get("expected_source_codes") and r.get("retrieved") is not None]
    if not labelled:
        return {f"recall_at_{k}": None, "mrr": None, f"ndcg_at_{k}": None}
    summary = ir.ranking_summary(labelled, [r["retrieved"] for r in labelled], k)
    return {key: summary[key] for key in (f"recall_at_{k}", f"precision_at_{k}", "mrr", f"ndcg_at_{k}")}


def _usage(records: list[dict], price_in: float | None, price_out: float | None) -> dict:
    used = [r for r in records if r.get("usage") and r["usage"]["llm_calls"]]
    if not used:
        return {"input_tokens_mean": None, "output_tokens_mean": None, "cost_usd_per_diagnosis": None}
    tokens_in = statistics.fmean(r["usage"]["input_tokens"] for r in used)
    tokens_out = statistics.fmean(r["usage"]["output_tokens"] for r in used)
    cost = None
    if price_in is not None and price_out is not None:
        cost = round((tokens_in * price_in + tokens_out * price_out) / 1_000_000, 6)
    return {"input_tokens_mean": round(tokens_in, 1), "output_tokens_mean": round(tokens_out, 1), "cost_usd_per_diagnosis": cost}


def by_category(records: list[dict], **kwargs) -> dict:
    groups: dict[str, list[dict]] = {}
    for record in records:
        groups.setdefault(record.get("category") or "uncategorised", []).append(record)
    return {name: summarise(group, **kwargs) for name, group in sorted(groups.items())} if len(groups) > 1 else {}


def _format(value) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.6f}" if 0 < abs(value) < 0.01 else f"{value:.3f}"
    return str(value)


def _print_table(metrics: dict) -> None:
    width = max(len(key) for key in metrics)
    print()
    print(f"{'metric'.ljust(width)}  value")
    print(f"{'-' * width}  -----")
    for key, value in metrics.items():
        print(f"{key.ljust(width)}  {_format(value)}")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--questions", type=Path, default=DEFAULT_QUESTIONS)
    parser.add_argument("--label", default="baseline", help="result set name")
    parser.add_argument("--limit", type=int, default=None, help="run only the first N questions")
    parser.add_argument(
        "--rag",
        choices=("on", "off"),
        default="off",
        help="run with retrieval on (requires an ingested KB and a Postgres database)",
    )
    parser.add_argument("--k", type=int, default=5, help="cut-off for Recall/Precision/nDCG@K")
    parser.add_argument("--price-in", type=float, default=None, metavar="USD", help="input price per 1M tokens")
    parser.add_argument("--price-out", type=float, default=None, metavar="USD", help="output price per 1M tokens")
    parser.add_argument(
        "--judge",
        action="store_true",
        help="add LLM-as-judge hallucination metrics (one extra LLM call per item)",
    )
    parser.add_argument(
        "--stop-after-failures",
        type=int,
        default=5,
        metavar="N",
        help="abort after N consecutive failed/degraded answers (0 disables; default 5)",
    )
    parser.add_argument(
        "--pace",
        type=float,
        default=0.0,
        metavar="SECONDS",
        help="sleep between items to stay under provider rate limits (free Gemini: try 15)",
    )
    parser.add_argument(
        "--breaker-waits",
        type=int,
        default=3,
        metavar="N",
        help="wait out an open circuit breaker up to N times before stopping (default 3)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    questions = load_questions(args.questions)
    # Items without a code exercise retrieval only (eval/retrieval_eval.py).
    skipped = [item for item in questions if item.get("retrieval_only") or not item.get("code")]
    questions = [item for item in questions if item not in skipped]
    if skipped:
        print(f"note: {len(skipped)} retrieval-only items skipped; run eval.retrieval_eval for them", file=sys.stderr)
    if args.limit is not None:
        questions = questions[: args.limit]

    settings.rag_enabled = args.rag == "on"
    if settings.rag_enabled:
        print(
            "note: --rag on; retrieval runs per item and needs an ingested knowledge base.",
            file=sys.stderr,
        )
    if not is_llm_configured():
        print(
            "WARNING: no LLM key is configured for the active provider. Every answer will be "
            "the offline fallback, so these numbers are a harness smoke test, not a baseline.",
            file=sys.stderr,
        )

    model = settings.openai_model if settings.llm_provider == "openai" else settings.gemini_model
    usage_capture = UsageCapture()
    logging.getLogger("ai.llm_client").addHandler(usage_capture)
    logging.getLogger("ai.llm_client").setLevel(logging.INFO)
    records: list[dict] = []
    consecutive_failures = 0
    breaker_waits = 0
    aborted = False

    for index, item in enumerate(questions, start=1):
        if index > 1 and args.pace:
            time.sleep(args.pace)
        if _breaker_is_open():
            if breaker_waits >= args.breaker_waits:
                print("\nprovider circuit breaker is open; stopping early.", file=sys.stderr)
                aborted = True
                break
            breaker_waits += 1
            wait = settings.llm_breaker_cooldown_s + 1
            print(f"  breaker open (likely rate-limited); waiting {wait:.0f}s", file=sys.stderr)
            time.sleep(wait)

        started = time.perf_counter()
        error = None
        chunks: list[dict] = []
        try:
            diagnosis, chunks = explain_with_retrieval(
                item["code"],
                item.get("raw_description"),
                item.get("live_pids"),
                make=item.get("make"),
                model=item.get("model"),
                year=item.get("year"),
            )
        except Exception as exc:  # keep going: one bad item should not kill the run
            diagnosis = {}
            error = repr(exc)
        latency_ms = (time.perf_counter() - started) * 1000
        item_usage = usage_capture.take()

        coverage = fact_coverage(item, diagnosis) if diagnosis else None
        fallback = fallback_is_correct(diagnosis) if item.get("expect_fallback") else None
        hit = hit_at_k(item, chunks) if diagnosis else None
        precision = citation_precision(diagnosis, chunks) if diagnosis else None
        kb_only = is_kb_only(item, diagnosis)
        # Correct fallbacks are canned text, not model claims; fallback_correctness
        # already scores them.
        judged = args.judge and diagnosis and not kb_only and not (item.get("expect_fallback") and fallback)
        claims = judge_answer(item, diagnosis, chunks) if judged else None
        usage_capture.take()  # the judge's tokens are not the pipeline's cost

        record = {
            "question": item["question"],
            "code": item["code"],
            "make": item.get("make"),
            "model": item.get("model"),
            "year": item.get("year"),
            "confidence": diagnosis.get("confidence"),
            "severity": diagnosis.get("severity"),
            "grounded": bool(diagnosis.get("sources")),
            "sources": diagnosis.get("sources") or [],
            "retrieved_count": len(chunks),
            "retrieved_codes": [chunk.get("code") for chunk in chunks if chunk.get("code")],
            # Minimal per-chunk record for the ranking metrics.
            "retrieved": [{"id": c.get("id"), "code": c.get("code"), "arms": c.get("arms")} for c in chunks],
            "expected_source_codes": item.get("expected_source_codes") or [],
            "category": item.get("category"),
            "usage": item_usage,
            "hit_at_5": hit,
            "citation_precision": precision,
            "fact_coverage": coverage,
            "fallback_correct": fallback,
            "unsupported_claims": claims,
            # The provider failed and the answer was built from the KB record
            # alone. Reported separately so it never passes for a model answer.
            "kb_only": kb_only,
            "latency_ms": round(latency_ms, 1),
            "error": error,
        }
        records.append(record)

        detail = f"coverage={_format(coverage)}"
        if hit is not None:
            detail += f" hit@5={'yes' if hit else 'no'}"
        if precision is not None:
            detail += f" cite_prec={precision:.2f}"
        if fallback is not None:
            detail += f" fallback={'ok' if fallback else 'FAIL'}"
        if claims is not None:
            detail += f" unsupported={len(claims)}"
        if kb_only:
            detail += " KB-ONLY(provider failed)"
        print(f"[{index}/{len(questions)}] {item['code']:<6} {latency_ms:7.0f}ms  {detail}")

        failed = bool(error) or kb_only or (
            bool(diagnosis) and not item.get("expect_fallback") and is_degraded(diagnosis)
        )
        consecutive_failures = consecutive_failures + 1 if failed else 0
        if args.stop_after_failures and consecutive_failures >= args.stop_after_failures:
            print(
                f"\nstopping after {consecutive_failures} consecutive failed/degraded answers "
                "— the provider looks unavailable.",
                file=sys.stderr,
            )
            aborted = True
            break

    logging.getLogger("ai.llm_client").removeHandler(usage_capture)
    summary_args = {"k": args.k, "price_in": args.price_in, "price_out": args.price_out}
    metrics = summarise(records, **summary_args)
    categories = by_category(records, **summary_args)
    environment = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "provider": settings.llm_provider,
        "model": model,
        "prompt_version": settings.prompt_version,
        "rag_requested": args.rag == "on",
        "rag_enabled": settings.rag_enabled,
        "retrieval_implemented": True,
        "judge": args.judge,
        "llm_configured": is_llm_configured(),
        "aborted_early": aborted,
        "questions": args.questions.name,
        "skipped_retrieval_only": len(skipped),
    }

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    output = RESULTS_DIR / f"{args.label}-{stamp}.json"
    output.write_text(
        json.dumps(
            {"label": args.label, "environment": environment, "metrics": metrics,
             "by_category": categories, "items": records},
            indent=2,
        ),
        encoding="utf-8",
    )

    print(f"\n{args.label}: {environment['provider']}/{model}, prompt {settings.prompt_version}")
    _print_table(metrics)
    print(f"\nwritten to {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
