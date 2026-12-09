"""Hybrid RAG + evidence locking, against the real OBDex store and a fake LLM."""

import json

import pytest

from ai.resilience import ProviderUnavailable
from rag import dtc_store
from rag.retrieve import retrieve
from services import llm_service
from utils.config import settings

MODEL_ANSWER = {
    "plain_explanation": (
        "Your engine is getting too much air for the fuel it receives. "
        "A shop will charge about $900 to fix this. "
        "Check for a hissing sound near the intake."
    ),
    "likely_causes": ["Bad oxygen sensor", "Invented cause"],
    "symptoms": ["Made-up symptom"],
    "severity": "low",
    "recommended_action": "Inspect the intake hoses. Expect to pay $45 for a new hose.",
    "repair_difficulty": "easy",
    "estimated_cost": "$10 - $20",
    "sources": [],
    "confidence": "low",
}


class FakeClient:
    def __init__(self, answer=None, error=None):
        self.answer = answer or MODEL_ANSWER
        self.error = error
        self.calls = 0

    def explain(self, prompt, system_prompt):
        self.calls += 1
        self.prompt = prompt
        if self.error:
            raise self.error
        return json.dumps(self.answer)


@pytest.fixture
def rag_on(monkeypatch):
    monkeypatch.setattr(settings, "rag_enabled", True)


def _use(monkeypatch, client):
    monkeypatch.setattr(llm_service, "get_llm_client", lambda: client)
    return client


def test_store_covers_the_full_obdex_set():
    assert dtc_store.count() >= 9500
    row = dtc_store.lookup("p0171")
    assert row["license"] == "cc0-1.0"
    assert row["facts"]["sources"], "every OBDex code ships with sources"
    assert "P0171" in row["content"]


def test_exact_arm_works_without_postgres_or_embeddings(rag_on):
    chunks = retrieve("P0171", code="P0171")
    assert [chunk["id"] for chunk in chunks] == ["obdex-p0171"]


def test_factual_fields_are_locked_to_the_record(rag_on, monkeypatch):
    client = _use(monkeypatch, FakeClient())
    result = llm_service.explain_fault_code("P0171", make="Toyota", model="Harrier", year=2017)
    facts = dtc_store.lookup("P0171")["facts"]

    assert "REFERENCE MATERIAL" in client.prompt
    assert result["likely_causes"] == [cause["label"] for cause in facts["causes"]][:6]
    assert "Invented cause" not in result["likely_causes"]
    assert result["symptoms"] == facts["symptoms"]
    assert result["estimated_cost"] == facts["estimated_cost"]
    assert result["repair_difficulty"] == facts["repair_difficulty"]
    assert result["sources"] == [{"id": "S1", "citation": "OBDex P0171 - System Too Lean Bank 1"}]
    assert result["confidence"] == "medium"


def test_invented_prices_are_removed_from_the_text(rag_on, monkeypatch):
    _use(monkeypatch, FakeClient())
    result = llm_service.explain_fault_code("P0171")

    assert "$900" not in result["plain_explanation"]
    assert "hissing" in result["plain_explanation"]
    assert "$45" not in result["recommended_action"]
    assert result["recommended_action"].startswith("Inspect the intake hoses.")


def test_severity_never_goes_below_the_record(rag_on, monkeypatch):
    kb_severity = dtc_store.lookup("P0171")["facts"]["severity"]
    _use(monkeypatch, FakeClient())
    assert llm_service.explain_fault_code("P0171")["severity"] == kb_severity

    _use(monkeypatch, FakeClient(answer={**MODEL_ANSWER, "severity": "critical"}))
    assert llm_service.explain_with_retrieval("P0171")[0]["severity"] == "critical"


@pytest.mark.parametrize(
    "client",
    [FakeClient(error=ProviderUnavailable("down")), FakeClient(error=RuntimeError("boom"))],
    ids=["unavailable", "unexpected"],
)
def test_provider_failure_still_answers_from_the_record(rag_on, monkeypatch, client):
    _use(monkeypatch, client)
    result = llm_service.explain_fault_code("P0300")
    facts = dtc_store.lookup("P0300")["facts"]

    assert result["plain_explanation"] == facts["description"]
    assert result["likely_causes"]
    assert result["sources"][0]["citation"].startswith("OBDex P0300")
    assert result["confidence"] == "medium"


def test_no_api_key_still_answers_from_the_record(rag_on, monkeypatch):
    monkeypatch.setattr(settings, "openai_api_key", "")
    result = llm_service.explain_fault_code("P0420")
    assert result["sources"] and result["likely_causes"]
    assert "offline" not in result["plain_explanation"]


def test_record_answers_are_not_cached_so_the_ai_answer_replaces_them(rag_on, monkeypatch):
    _use(monkeypatch, FakeClient(error=ProviderUnavailable("down")))
    llm_service.explain_fault_code("P0420")
    recovered = _use(monkeypatch, FakeClient())
    llm_service.explain_fault_code("P0420")
    assert recovered.calls == 1


def test_unknown_code_still_gets_the_honest_fallback(rag_on, monkeypatch):
    _use(monkeypatch, FakeClient())
    result = llm_service.explain_fault_code("P9999")
    assert result["confidence"] == "low"
    assert result["likely_causes"] == []
    assert result["sources"] == []


def test_rag_off_keeps_the_old_behaviour(monkeypatch):
    _use(monkeypatch, FakeClient())
    result = llm_service.explain_fault_code("P0171")
    assert result["likely_causes"] == ["Bad oxygen sensor", "Invented cause"]
    assert result["sources"] == []
