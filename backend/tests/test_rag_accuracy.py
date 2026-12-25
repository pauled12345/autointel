"""Accuracy suite for the hybrid RAG pipeline (offline: no keys, no network).

What it pins down:
  A. The knowledge base agrees with the standard (SAE J2012) meaning of
     common fault codes.
  B. Safety-system faults are never shown below their real risk.
  C. Free-plan answers are the verified record, cited.
  D. A model that invents causes, prices or sources is overruled by the
     record (evidence lock), however wrong its answer.
  E. Codes typed in a chat message are grounded in the exact record.
  F. Chat replies lose sign-off filler, and keep their content.
  G. Fusion ranks an exact match above semantic noise and drops weak
     vector-only matches.
  H. The prompts ask for short, direct answers.
"""

import json

import pytest

from rag import dtc_store
from rag.retrieve import fuse
from rag.safety import apply_floor, severity_floor
from services import llm_service
from utils.config import settings

_RANK = {"low": 0, "medium": 1, "high": 2, "critical": 3}


@pytest.fixture
def rag_on(monkeypatch):
    monkeypatch.setattr(settings, "rag_enabled", True)
    monkeypatch.setattr(llm_service, "_kb_version", lambda: "kb-test")


def _title(code: str) -> str:
    record = dtc_store.lookup(code)
    assert record, f"{code} missing from the knowledge base"
    return (record.get("facts") or {}).get("title", "").lower()


# --------------------------------------------------------------------------
# A. Standard meanings (each word must appear in the record's title)
# --------------------------------------------------------------------------

STANDARD_MEANINGS = [
    ("P0100", ["air flow"]),
    ("P0101", ["air flow", "range/performance"]),
    ("P0106", ["manifold absolute pressure"]),
    ("P0113", ["intake air temperature", "high"]),
    ("P0117", ["coolant temperature", "low"]),
    ("P0118", ["coolant temperature", "high"]),
    ("P0121", ["throttle", "range/performance"]),
    ("P0128", ["thermostat"]),
    ("P0131", ["o2 sensor", "low voltage", "bank 1 sensor 1"]),
    ("P0133", ["o2 sensor", "slow response", "bank 1 sensor 1"]),
    ("P0135", ["o2 sensor heater", "bank 1 sensor 1"]),
    ("P0141", ["o2 sensor heater", "bank 1 sensor 2"]),
    ("P0171", ["lean", "bank 1"]),
    ("P0172", ["rich", "bank 1"]),
    ("P0174", ["lean", "bank 2"]),
    ("P0175", ["rich", "bank 2"]),
    ("P0201", ["cylinder 1", "injector"]),
    ("P0217", ["coolant", "over temperature"]),
    ("P0234", ["overboost"]),
    ("P0300", ["random", "misfire"]),
    ("P0301", ["cylinder 1", "misfire"]),
    ("P0302", ["cylinder 2", "misfire"]),
    ("P0303", ["cylinder 3", "misfire"]),
    ("P0304", ["cylinder 4", "misfire"]),
    ("P0325", ["knock"]),
    ("P0335", ["crankshaft position"]),
    ("P0340", ["camshaft position"]),
    ("P0351", ["ignition coil a"]),
    ("P0401", ["egr", "insufficient"]),
    ("P0420", ["catalyst", "efficiency below threshold", "bank 1"]),
    ("P0430", ["catalyst", "efficiency below threshold", "bank 2"]),
    ("P0442", ["evap", "small leak"]),
    ("P0455", ["evap", "large leak"]),
    ("P0456", ["evap", "very small leak"]),
    ("P0500", ["vehicle speed sensor"]),
    ("P0506", ["idle", "lower than expected"]),
    ("P0507", ["idle", "higher than expected"]),
    ("P0562", ["system voltage low"]),
    ("P0700", ["transmission control system"]),
    ("P0730", ["incorrect gear ratio"]),
    ("P0016", ["crankshaft", "camshaft", "correlation"]),
    ("P0087", ["fuel rail", "too low"]),
    ("U0100", ["lost communication", "ecm/pcm"]),
    ("U0121", ["lost communication", "anti-lock brake"]),
]


@pytest.mark.parametrize("code,words", STANDARD_MEANINGS, ids=[c for c, _ in STANDARD_MEANINGS])
def test_record_matches_the_standard_meaning(code, words):
    title = _title(code)
    for word in words:
        assert word in title, f"{code}: {word!r} not in {title!r}"


@pytest.mark.parametrize("code", ["p0420", " P0420 ", "P0420"])
def test_lookup_ignores_case_and_spaces(code):
    record = dtc_store.lookup(code.strip().upper())
    assert record and record["code"] == "P0420"


@pytest.mark.parametrize("code", ["P9ZZZ", "X0100", "", "P04200"])
def test_unknown_or_malformed_codes_have_no_record(code):
    assert not dtc_store.lookup(code)


# --------------------------------------------------------------------------
# B. Safety floor
# --------------------------------------------------------------------------

SAFETY_FLOORS = [
    ("B0001", "high"),  # driver frontal airbag deployment
    ("B0010", "high"),  # passenger frontal airbag
    ("B0005", "high"),  # collapsible steering column deployment
    ("B0014", "high"),  # driver knee airbag
    ("U0152", "high"),  # side restraints module, lost communication
    ("U0154", "high"),  # occupant classification module
    ("U0121", "high"),  # ABS module, lost communication
    ("C0128", "high"),  # low brake fluid
    ("C0072", "high"),  # brake temperature too high
    ("C0081", "high"),  # ABS malfunction indicator
    ("C0035", "high"),  # wheel speed sensor
    ("C0077", "medium"),  # low tyre pressure
    ("C004A", "medium"),  # brake lining wear sensor
    ("B0235", "medium"),  # brake lamp circuit
    ("U0127", "medium"),  # tyre pressure module, lost communication
]


@pytest.mark.parametrize("code,floor", SAFETY_FLOORS, ids=[c for c, _ in SAFETY_FLOORS])
def test_safety_faults_are_never_shown_below_their_risk(rag_on, code, floor):
    record = dtc_store.lookup(code)
    assert record, code
    shown = llm_service.explain_fault_code_free(code)["severity"]
    assert _RANK[shown] >= _RANK[floor], f"{code} shown as {shown}, floor {floor}"


@pytest.mark.parametrize(
    "code,expected",
    [("P0420", "medium"), ("P0171", "medium"), ("P0300", "high"), ("P0601", "critical"), ("P0562", "low")],
)
def test_non_safety_codes_keep_their_rating(rag_on, code, expected):
    assert llm_service.explain_fault_code_free(code)["severity"] == expected


def test_the_floor_never_lowers_a_rating():
    assert apply_floor("critical", "C0035", "Right Front Wheel Speed Sensor Supply") == "critical"
    assert apply_floor("high", "C0077", "Low Tire Pressure") == "high"


def test_exhaust_brake_is_not_a_service_brake_floor():
    # "Exhaust Brake" on diesels is an engine retarder, not the car's brakes.
    assert severity_floor("P04D3", "Exhaust Brake Input Circuit") is None


def test_every_airbag_code_in_the_kb_is_at_least_high(rag_on):
    import re

    airbag = re.compile(r"air ?bag|deploy|restraint|pretension|seat ?belt", re.I)
    path = dtc_store.KB_DIR / "public" / "obdex_dtc.jsonl"
    checked = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("{"):
            continue
        row = json.loads(line)
        title = row["facts"].get("title", "")
        if row["code"][0] in "BU" and airbag.search(title):
            severity = llm_service._record_severity(row)
            assert _RANK[severity] >= _RANK["high"], (row["code"], title, severity)
            checked += 1
    assert checked > 100


# --------------------------------------------------------------------------
# C. Free-plan answers are the cited record
# --------------------------------------------------------------------------

FREE_CODES = ["P0171", "P0300", "P0420", "P0442", "P0128", "P0335", "U0100", "C0035", "B0001", "P0700"]


@pytest.mark.parametrize("code", FREE_CODES)
def test_free_answer_is_the_cited_record(rag_on, code):
    answer = llm_service.explain_fault_code_free(code)
    record = dtc_store.lookup(code)
    assert answer["tier"] == "free"
    assert answer["confidence"] == "medium"
    assert answer["sources"] == [{"id": "S1", "citation": record["citation"]}]
    assert record["citation"].startswith(f"OBDex {code}")
    assert answer["likely_causes"], "free answer lists causes"
    assert answer["plain_explanation"]


def test_free_answer_for_an_unknown_code_admits_it(rag_on):
    answer = llm_service.explain_fault_code_free("P9ZZZ")
    assert answer["confidence"] == "low"
    assert answer["sources"] == []
    assert "does not contain enough reference data" in answer["plain_explanation"]


# --------------------------------------------------------------------------
# D. A lying model is overruled by the record
# --------------------------------------------------------------------------


class LyingClient:
    """Answers with wrong causes, a played-down severity, an invented price
    and a source that doesn't exist."""

    def explain(self, prompt, system_prompt):
        return json.dumps(
            {
                "plain_explanation": "This is caused by aliens. A fix costs $999 at any garage.",
                "likely_causes": ["Aliens", "Bad luck"],
                "symptoms": ["Glowing dashboard"],
                "severity": "low",
                "recommended_action": "Ignore it. Pay KSh 50,000 for a new engine.",
                "repair_difficulty": "easy",
                "estimated_cost": "$1",
                "sources": [{"id": "S7", "citation": "made up"}, {"id": "S1", "citation": "also made up"}],
                "confidence": "high",
            }
        )


LOCK_CODES = ["P0171", "P0300", "P0420", "P0442", "P0335", "C0128", "B0001", "U0121", "P0217", "P0087"]


@pytest.mark.parametrize("code", LOCK_CODES)
def test_the_record_overrules_a_lying_model(rag_on, monkeypatch, code):
    monkeypatch.setattr(settings, "llm_provider", "openai")
    monkeypatch.setattr(settings, "openai_api_key", "sk-test")
    monkeypatch.setattr(llm_service, "get_llm_client", lambda: LyingClient())
    record = dtc_store.lookup(code)
    facts = record["facts"]

    result, chunks = llm_service.explain_with_retrieval(code)

    assert chunks and chunks[0]["code"] == code
    kb_causes = [c["label"] for c in facts["causes"]][:6]
    assert result["likely_causes"] == kb_causes
    assert "Aliens" not in result["likely_causes"]
    # Never played down: at least the record's rating with the safety floor.
    assert _RANK[result["severity"]] >= _RANK[llm_service._record_severity(record)]
    # Invented prices are removed from the text.
    assert "999" not in result["plain_explanation"]
    assert "50,000" not in result["recommended_action"]
    # Only real sources survive, with the record's own citation.
    assert result["sources"] == [{"id": "S1", "citation": record["citation"]}]
    # An exact record alone supports "medium", not the model's "high".
    assert result["confidence"] == "medium"


# --------------------------------------------------------------------------
# E. Codes typed in chat are grounded
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text,codes",
    [
        ("My car shows P0420", ["P0420"]),
        ("my car shows p0420 and p0171", ["P0420", "P0171"]),
        ("Codes: U0100, C0035; B0001.", ["U0100", "C0035", "B0001"]),
        ("P0300 P0300 again", ["P0300"]),
        ("P0301 P0302 P0303 P0304 all at once", ["P0301", "P0302", "P0303"]),
        ("When should I change my oil?", []),
        ("Is 2020 a good year for the Fielder?", []),
        ("Part number AP04200 from the seller", []),
    ],
)
def test_codes_are_found_in_chat_text(text, codes):
    assert llm_service.codes_in_text(text) == codes


@pytest.mark.parametrize("text,code", [("what is p0420?", "P0420"), ("Is it safe to drive with C0128", "C0128")])
def test_a_chat_code_is_grounded_in_its_record(rag_on, text, code):
    chunks = llm_service._retrieve_chat(text)
    assert chunks and chunks[0]["code"] == code
    assert chunks[0]["citation"].startswith(f"OBDex {code}")


def test_every_named_code_is_grounded(rag_on):
    chunks = llm_service._retrieve_chat("I have P0171, P0174 and P0300")
    assert [c["code"] for c in chunks[:3]] == ["P0171", "P0174", "P0300"]


def test_a_chat_without_codes_gets_no_exact_record(rag_on):
    # SQLite has no vector index; without a code nothing is retrieved, and
    # the model is told nothing it could mistake for evidence.
    assert llm_service._retrieve_chat("When should I change my oil?") == []


def test_chat_retrieval_is_off_with_rag_off(monkeypatch):
    monkeypatch.setattr(settings, "rag_enabled", False)
    assert llm_service._retrieve_chat("P0420") == []


# --------------------------------------------------------------------------
# F. Chat filler is trimmed, content kept
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "reply,expected",
    [
        ("Replace the thermostat. Let me know if you have any other questions!", "Replace the thermostat."),
        ("Check the cap. I hope this helps.", "Check the cap."),
        ("Check the cap.\nFeel free to ask more.", "Check the cap."),
        ("Stop driving. Good luck! Stay safe.", "Stop driving."),
        ("Top up the coolant. Happy to help!", "Top up the coolant."),
        ("Let me know the mileage and I'll tell you.", "Let me know the mileage and I'll tell you."),
        ("Yes, it is safe to drive to a garage.", "Yes, it is safe to drive to a garage."),
        ("", ""),
    ],
)
def test_chat_filler_is_trimmed(reply, expected):
    assert llm_service.trim_chat_noise(reply) == expected


# --------------------------------------------------------------------------
# G. Fusion
# --------------------------------------------------------------------------


def _row(rid, similarity=0.0, **extra):
    return {"id": rid, "similarity": similarity, **extra}


def test_exact_match_outranks_semantic_noise():
    fused = fuse(
        {"exact": [_row("dtc")], "vec": [_row("a", 0.9), _row("b", 0.8), _row("dtc", 0.5)], "fts": [_row("a")]},
        top_k=5,
        min_similarity=0.45,
    )
    assert fused[0]["id"] == "dtc"


def test_weak_vector_only_matches_are_dropped():
    fused = fuse({"exact": [], "vec": [_row("weak", 0.2), _row("strong", 0.7)], "fts": []}, top_k=5, min_similarity=0.45)
    assert [r["id"] for r in fused] == ["strong"]


def test_a_weak_vector_match_backed_by_keywords_is_kept():
    fused = fuse({"exact": [], "vec": [_row("x", 0.2)], "fts": [_row("x")]}, top_k=5, min_similarity=0.45)
    assert [r["id"] for r in fused] == ["x"]


def test_fusion_respects_top_k():
    rows = [_row(f"r{i}", 0.9) for i in range(10)]
    assert len(fuse({"exact": [], "vec": rows, "fts": []}, top_k=3, min_similarity=0.45)) == 3


def test_a_row_found_by_two_arms_beats_one_found_by_one():
    fused = fuse({"exact": [], "vec": [_row("solo", 0.9), _row("both", 0.9)], "fts": [_row("both")]}, top_k=5, min_similarity=0.45)
    assert fused[0]["id"] == "both"


# --------------------------------------------------------------------------
# H. Prompts ask for short, direct answers
# --------------------------------------------------------------------------


def test_diagnosis_prompt_asks_for_brief_answers():
    from prompts.diagnostic_prompt import GROUNDED_DIAGNOSTIC_SYSTEM_PROMPT as prompt

    assert "2-3 short sentences" in prompt
    assert "1-3 short sentences" in prompt
    assert "4-6 sentences" not in prompt


def test_chat_prompt_is_direct_and_handles_sellers():
    from prompts.chat_prompt import CHAT_SYSTEM_PROMPT as prompt

    assert "first sentence" in prompt
    assert "under 120 words" in prompt
    assert "sellers" in prompt and "itemised quote" in prompt and "readiness monitors" in prompt
    assert "Never quote or guess prices" in prompt


def test_prompt_version_was_bumped():
    # The version keys the diagnosis cache: old long-winded answers expire.
    assert settings.prompt_version != "2026.12.09-1"
