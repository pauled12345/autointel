"""The eval metrics are what changes get judged by, so they get tests too."""

import math

import pytest

from eval import metrics
from eval.build_questions import build


def test_relevance_by_code_and_id():
    item = {"expected_source_codes": ["p0171"], "expected_ids": ["tsb-9"]}
    chunks = [{"id": "x", "code": "P0300"}, {"id": "y", "code": "P0171"}, {"id": "tsb-9", "code": None}]
    assert metrics.relevance(item, chunks) == [0, 1, 1]
    assert metrics.relevant_total(item) == 2


def test_ranking_metrics_by_hand():
    rels, total = [0, 1, 0, 1], 2
    assert metrics.recall_at_k(rels, total, 1) == 0
    assert metrics.recall_at_k(rels, total, 4) == 1
    assert metrics.precision_at_k(rels, 4) == 0.5
    assert metrics.reciprocal_rank(rels) == 0.5
    expected = (1 / math.log2(3) + 1 / math.log2(5)) / (1 + 1 / math.log2(3))
    assert metrics.ndcg_at_k(rels, total, 4) == pytest.approx(expected)


def test_perfect_and_empty_rankings():
    assert metrics.ndcg_at_k([1], 1, 5) == 1.0
    assert metrics.reciprocal_rank([]) == 0.0
    assert metrics.recall_at_k([], 0, 5) is None  # unlabelled, not "zero"


def test_percentiles():
    values = list(range(1, 101))
    assert metrics.percentile(values, 0.5) == pytest.approx(50.5)
    assert metrics.percentile(values, 0.99) == pytest.approx(99.01)
    assert metrics.percentile([], 0.5) is None


def test_ranking_summary_skips_unlabelled_items():
    items = [{"expected_source_codes": ["P0171"]}, {"expected_source_codes": []}]
    ranked = [[{"id": "a", "code": "P0171"}], []]
    summary = metrics.ranking_summary(items, ranked, 5)
    assert summary["labelled_items"] == 1
    assert summary["mrr"] == 1.0


def test_heldout_set_is_deterministic_and_disjoint_from_dev():
    from eval.run_eval import DEFAULT_QUESTIONS, load_questions

    first, second = build(), build()
    assert first == second
    assert len(first) >= 150
    dev_codes = {item["code"] for item in load_questions(DEFAULT_QUESTIONS)}
    assert not dev_codes & {item["code"] for item in first if item.get("code")}
    assert all(item["synthetic"] and not item["reviewed"] for item in first)
