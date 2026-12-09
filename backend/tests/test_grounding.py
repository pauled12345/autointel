"""The guards that stop the model from inventing provenance (RAG.md section 8)."""

import pytest

from ai.schemas import Diagnosis, DiagnosisParseError, DiagnosisSource, parse_diagnosis
from rag.retrieve import fuse
from services import llm_service
from utils.config import settings


@pytest.fixture
def rag_on(monkeypatch):
    monkeypatch.setattr(settings, "rag_enabled", True)
    monkeypatch.setattr(llm_service, "_kb_version", lambda: "kb-test")


def _chunk(chunk_id, **extra):
    return {"id": chunk_id, "doc_type": "dtc", "code": "P0171", "citation": f"cite-{chunk_id}", **extra}


def test_unknown_source_ids_are_dropped_and_citations_rewritten(rag_on):
    diagnosis = Diagnosis(
        sources=[
            DiagnosisSource(id="s1", citation="made up by the model"),
            DiagnosisSource(id="S9", citation="does not exist"),
            DiagnosisSource(id="S1", citation="duplicate"),
        ],
        confidence="high",
    )
    result = llm_service._finalize(diagnosis, code="P0171", chunks=[_chunk("a")])

    assert result["sources"] == [{"id": "S1", "citation": "cite-a"}]
    # Exact DTC only, no vehicle-specific TSB: capped at medium.
    assert result["confidence"] == "medium"
    assert result["kb_version"] == "kb-test"


def test_vehicle_specific_evidence_allows_high(rag_on):
    chunks = [_chunk("a"), {"id": "b", "doc_type": "tsb", "make": "Toyota", "citation": "tsb"}]
    diagnosis = Diagnosis(sources=[DiagnosisSource(id="S1", citation="x")], confidence="high")
    assert llm_service._finalize(diagnosis, code="P0171", chunks=chunks)["confidence"] == "high"


def test_no_cited_source_means_low(rag_on):
    diagnosis = Diagnosis(sources=[], confidence="high")
    assert llm_service._finalize(diagnosis, code="P0171", chunks=[_chunk("a")])["confidence"] == "low"


def test_rag_off_strips_sources():
    diagnosis = Diagnosis(sources=[DiagnosisSource(id="S1", citation="x")], confidence="high")
    result = llm_service._finalize(diagnosis, code="P0171", chunks=[_chunk("a")])
    assert result["sources"] == []
    assert result["confidence"] == "low"


def test_rag_on_without_evidence_skips_the_model(rag_on, monkeypatch):
    monkeypatch.setattr(llm_service, "_retrieve_chunks", lambda *args: [])

    def must_not_call():
        raise AssertionError("model must not be called without evidence")

    monkeypatch.setattr(llm_service, "get_llm_client", must_not_call)
    result = llm_service.explain_fault_code("P9999")
    assert result["confidence"] == "low"
    assert result["likely_causes"] == []


def test_fusion_prefers_exact_and_drops_weak_vector_only_hits():
    arms = {
        "exact": [{"id": "exact"}],
        "vec": [{"id": "noise", "similarity": 0.2}, {"id": "exact", "similarity": 0.9}],
        "fts": [{"id": "keyword"}],
    }
    ids = [row["id"] for row in fuse(arms, top_k=5, min_similarity=0.45)]
    assert ids[0] == "exact"
    assert "noise" not in ids
    assert "keyword" in ids


@pytest.mark.parametrize(
    "raw",
    [
        '```json\n{"severity": "moderate", "repair_difficulty": "simple"}\n```',
        'Sure! Here it is: {"severity": "severe"} hope that helps',
    ],
)
def test_parser_tolerates_fences_prose_and_synonyms(raw):
    diagnosis = parse_diagnosis(raw)
    assert diagnosis.severity in ("medium", "high")


@pytest.mark.parametrize("raw", ["", "no json here", "[1, 2]"])
def test_parser_rejects_garbage(raw):
    with pytest.raises(DiagnosisParseError):
        parse_diagnosis(raw)
