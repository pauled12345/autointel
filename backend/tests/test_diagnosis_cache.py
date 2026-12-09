import json

import pytest

from ai.resilience import ProviderUnavailable
from database.database import SessionLocal
from models.kb import DiagnosisCache
from services import llm_service
from utils.config import settings

ANSWER = {
    "plain_explanation": "The engine is running lean.",
    "likely_causes": ["vacuum leak"],
    "symptoms": ["rough idle"],
    "severity": "medium",
    "recommended_action": "Inspect intake hoses.",
    "repair_difficulty": "medium",
    "estimated_cost": "$50 - $200",
    "sources": [],
    "confidence": "low",
}


class FakeClient:
    def __init__(self, response=None, error=None):
        self.calls = 0
        self.response = json.dumps(ANSWER) if response is None else response
        self.error = error

    def explain(self, prompt, system_prompt):
        self.calls += 1
        if self.error:
            raise self.error
        return self.response


@pytest.fixture
def client(monkeypatch):
    fake = FakeClient()
    monkeypatch.setattr(llm_service, "get_llm_client", lambda: fake)
    return fake


def _cached_rows() -> int:
    with SessionLocal() as db:
        return db.query(DiagnosisCache).count()


def test_second_identical_request_is_a_cache_hit(client):
    first = llm_service.explain_fault_code("p0171", make="Toyota", model="Harrier", year=2017)
    second = llm_service.explain_fault_code("P0171", make="toyota", model="harrier", year=2017)

    assert client.calls == 1
    assert second == first
    assert first["likely_causes"] == ["vacuum leak"]
    assert _cached_rows() == 1


def test_different_vehicle_is_a_separate_entry(client):
    llm_service.explain_fault_code("P0171", make="Toyota", model="Harrier", year=2017)
    llm_service.explain_fault_code("P0171", make="Honda", model="Fit", year=2015)
    assert client.calls == 2


def test_prompt_version_bump_invalidates(client, monkeypatch):
    llm_service.explain_fault_code("P0171")
    monkeypatch.setattr(settings, "prompt_version", "next-version")
    llm_service.explain_fault_code("P0171")
    assert client.calls == 2


def test_live_pids_bypass_the_cache(client):
    llm_service.explain_fault_code("P0171", live_pids={"rpm": 800})
    llm_service.explain_fault_code("P0171", live_pids={"rpm": 800})
    assert client.calls == 2
    assert _cached_rows() == 0


@pytest.mark.parametrize(
    "fake",
    [
        FakeClient(error=ProviderUnavailable("down")),
        FakeClient(error=RuntimeError("boom")),
        FakeClient(response="not json at all"),
    ],
    ids=["unavailable", "unexpected-error", "unparseable"],
)
def test_fallbacks_are_never_cached(monkeypatch, fake):
    monkeypatch.setattr(llm_service, "get_llm_client", lambda: fake)
    result = llm_service.explain_fault_code("P0171")

    assert result["confidence"] == "low"
    assert result["likely_causes"] == []
    assert _cached_rows() == 0


def test_offline_fallback_is_never_cached(monkeypatch):
    monkeypatch.setattr(settings, "openai_api_key", "")
    result = llm_service.explain_fault_code("P0171")
    assert "offline" in result["plain_explanation"]
    assert _cached_rows() == 0


def test_cache_failure_fails_open(client, monkeypatch):
    def broken_session():
        raise RuntimeError("database is down")

    monkeypatch.setattr(llm_service, "SessionLocal", broken_session)
    result = llm_service.explain_fault_code("P0171")
    assert result["likely_causes"] == ["vacuum leak"]
    assert client.calls == 1


def test_eval_path_never_reads_the_cache(client):
    llm_service.explain_fault_code("P0171")
    llm_service.explain_with_retrieval("P0171")
    assert client.calls == 2
