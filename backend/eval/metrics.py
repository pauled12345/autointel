"""Ranking and latency metrics. Pure functions, unit-tested.

Relevance is binary: a retrieved chunk is relevant when its code is one of the
item's ``expected_source_codes`` or its id is one of ``expected_ids``.
"""

from __future__ import annotations

import math


def relevance(item: dict, chunks: list[dict]) -> list[int]:
    codes = {code.upper() for code in item.get("expected_source_codes") or []}
    ids = set(item.get("expected_ids") or [])
    return [
        1 if (chunk.get("id") in ids or (chunk.get("code") or "").upper() in codes) else 0
        for chunk in chunks
    ]


def relevant_total(item: dict) -> int:
    """How many relevant chunks exist (the Recall@K denominator).

    One per expected code (the KB holds one record per code) plus explicit ids."""
    return len({c.upper() for c in item.get("expected_source_codes") or []}) + len(item.get("expected_ids") or [])


def recall_at_k(rels: list[int], total: int, k: int) -> float | None:
    if total <= 0:
        return None
    return min(sum(rels[:k]), total) / total


def precision_at_k(rels: list[int], k: int) -> float | None:
    if k <= 0:
        return None
    return sum(rels[:k]) / k


def reciprocal_rank(rels: list[int]) -> float:
    for rank, rel in enumerate(rels, start=1):
        if rel:
            return 1.0 / rank
    return 0.0


def ndcg_at_k(rels: list[int], total: int, k: int) -> float | None:
    if total <= 0:
        return None
    dcg = sum(rel / math.log2(rank + 1) for rank, rel in enumerate(rels[:k], start=1))
    ideal = sum(1 / math.log2(rank + 1) for rank in range(1, min(total, k) + 1))
    return dcg / ideal if ideal else None


def percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def mean(values: list[float | None]) -> float | None:
    present = [value for value in values if value is not None]
    return round(sum(present) / len(present), 3) if present else None


def ranking_summary(items: list[dict], ranked: list[list[dict]], k: int) -> dict:
    """Recall@K, Precision@K, MRR and nDCG@K over the items that have labels."""
    recalls, precisions, rrs, ndcgs = [], [], [], []
    for item, chunks in zip(items, ranked):
        total = relevant_total(item)
        if total == 0:
            continue
        rels = relevance(item, chunks)
        recalls.append(recall_at_k(rels, total, k))
        precisions.append(precision_at_k(rels, k))
        rrs.append(reciprocal_rank(rels))
        ndcgs.append(ndcg_at_k(rels, total, k))
    return {
        "labelled_items": len(recalls),
        f"recall_at_{k}": mean(recalls),
        f"precision_at_{k}": mean(precisions),
        "mrr": mean(rrs),
        f"ndcg_at_{k}": mean(ndcgs),
    }
