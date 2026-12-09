import hashlib
import logging
import re

from ai.llm_client import get_llm_client
from database.database import SessionLocal
from models.kb import DiagnosisCache
from ai.resilience import ProviderUnavailable
from ai.schemas import Diagnosis, DiagnosisParseError, DiagnosisSource, parse_diagnosis
from prompts.diagnostic_prompt import (
    DIAGNOSTIC_SYSTEM_PROMPT,
    GROUNDED_DIAGNOSTIC_SYSTEM_PROMPT,
    build_diagnostic_prompt,
)
from prompts.chat_prompt import CHAT_SYSTEM_PROMPT, GROUNDED_CHAT_SYSTEM_PROMPT
from utils.config import settings
from utils.observability import Timer

logger = logging.getLogger(__name__)

_OFFLINE_SEVERITY = {
    "P0133": "medium",
    "P0301": "high",
    "P0420": "medium",
    "P0171": "medium",
}

_CONFIDENCE_RANK = {"low": 0, "medium": 1, "high": 2}

_CHAT_OFFLINE = "I'm offline right now — connect the backend to an AI provider to chat."
_CHAT_UNAVAILABLE = "The AI chat service is temporarily unavailable. Please try again shortly."


def explain_fault_code(
    code: str,
    raw_description: str | None = None,
    live_pids: dict | None = None,
    *,
    make: str | None = None,
    model: str | None = None,
    year: int | None = None,
) -> dict:
    """Returns a diagnosis for a fault code, grounded in the knowledge base when
    retrieval is enabled.

    Degrades to a low-confidence fallback (never a 500) when the provider or the
    KB is unavailable. The returned dict matches :class:`ai.schemas.Diagnosis`
    and is ready to be serialised.

    Real answers are cached per code + vehicle + prompt/KB/model version (RAG.md
    section 9). A live PID snapshot makes the answer specific to that moment, so
    those requests bypass the cache."""
    code = (code or "").strip().upper()
    cache_key = None if live_pids else _cache_key(code, make, model, year)

    if cache_key:
        cached = _cache_get(cache_key)
        logger.info("diagnosis cache", extra={"code": code, "cache": "hit" if cached is not None else "miss"})
        if cached is not None:
            return cached

    result, _chunks, is_fallback = _diagnose(
        code, raw_description, live_pids, make=make, model=model, year=year
    )
    result["tier"] = "pro"
    if cache_key and not is_fallback:
        _cache_put(cache_key, result, code=code, make=make, model=model, year=year)
    return result


def explain_fault_code_free(code: str) -> dict:
    """Free-plan diagnosis: the verified KB record, no LLM call.

    Costs nothing to serve, and is still cited and evidence-locked; what Pro
    adds is the model explaining it for this driver and vehicle. Works whether
    or not RAG_ENABLED is set, since it only reads the bundled store."""
    code = (code or "").strip().upper()
    from rag import dtc_store

    record = dtc_store.lookup(code)
    if not record:
        result = _no_evidence_diagnosis(code)
        result.prompt_version = settings.prompt_version
        payload = result.model_dump(mode="json")
    else:
        facts = record.get("facts") or {}
        diagnosis = Diagnosis(
            plain_explanation=facts.get("description") or record.get("title") or "",
            severity=facts.get("severity") if facts.get("severity") in _SEVERITY_RANK else "medium",
            recommended_action=facts.get("recommended_action")
            or "Have the vehicle inspected by a qualified technician.",
            sources=[DiagnosisSource(id="S1", citation=record.get("citation") or "")],
            confidence="medium",
            prompt_version=settings.prompt_version,
            kb_version=f"dtc:{dtc_store.version()}",
        )
        _apply_record_facts(diagnosis, record)
        diagnosis.safety_warning = safety_warning(diagnosis.severity, record)
        payload = diagnosis.model_dump(mode="json")
    payload["tier"] = "free"
    return payload


def explain_with_retrieval(
    code: str,
    raw_description: str | None = None,
    live_pids: dict | None = None,
    *,
    make: str | None = None,
    model: str | None = None,
    year: int | None = None,
) -> tuple[dict, list[dict]]:
    """Same as :func:`explain_fault_code`, plus the retrieved chunks.

    The evaluation harness needs the retrieved set to compute hit@k and citation
    precision without paying for a second embedding call. It never reads the
    diagnosis cache, so eval numbers always reflect a live pipeline run."""
    result, chunks, _is_fallback = _diagnose(
        code, raw_description, live_pids, make=make, model=model, year=year
    )
    return result, chunks


def _diagnose(
    code: str,
    raw_description: str | None,
    live_pids: dict | None,
    *,
    make: str | None,
    model: str | None,
    year: int | None,
) -> tuple[dict, list[dict], bool]:
    """Runs the pipeline. Returns ``(result, chunks, is_fallback)``.

    ``is_fallback`` marks the canned offline/unavailable/no-evidence answers so
    the caller never caches one: caching an outage answer would pin it to that
    code long after the provider recovers."""
    code = (code or "").strip().upper()
    record = _kb_record(code)

    if _llm_unavailable():
        if record:
            return _kb_only(record, code), [_record_chunk(record)], True
        return _finalize(_offline_diagnosis(code), code=code), [], True

    chunks = _retrieve_chunks(code, raw_description, make, model, year)

    # With retrieval on, no evidence means no factual answer. Calling the model
    # anyway would invite exactly the invented causes the KB exists to prevent.
    if settings.rag_enabled and not chunks:
        logger.info("No reference data for %s; returning a low-confidence fallback", code)
        return _finalize(_no_evidence_diagnosis(code), code=code), [], True

    client = get_llm_client()
    prompt = build_diagnostic_prompt(
        code,
        raw_description,
        live_pids,
        vehicle=_vehicle_label(make, model, year),
        context=_format_context(chunks) if chunks else "",
    )
    system_prompt = GROUNDED_DIAGNOSTIC_SYSTEM_PROMPT if chunks else DIAGNOSTIC_SYSTEM_PROMPT

    outcome = "ok"
    timer = Timer()
    try:
        with timer:
            raw_response = client.explain(prompt, system_prompt)
    except ProviderUnavailable as exc:
        outcome = "unavailable"
        _log_llm_call(code, timer.ms, outcome)
        logger.warning("LLM unavailable for %s: %s", code, exc)
        if record:
            return _kb_only(record, code, chunks), chunks, True
        return _finalize(_unavailable_diagnosis(code), code=code, chunks=chunks), chunks, True
    except Exception:
        # A diagnostic endpoint must never 500 because the AI provider misbehaved.
        _log_llm_call(code, timer.ms, "error")
        logger.exception("Unexpected LLM failure for %s", code)
        if record:
            return _kb_only(record, code, chunks), chunks, True
        return _finalize(_unavailable_diagnosis(code), code=code, chunks=chunks), chunks, True

    try:
        diagnosis = parse_diagnosis(raw_response)
    except DiagnosisParseError as exc:
        _log_llm_call(code, timer.ms, "unparseable")
        logger.warning("Unparseable diagnosis for %s: %s", code, exc)
        if record:
            return _kb_only(record, code, chunks), chunks, True
        return _finalize(_unparseable_diagnosis(code), code=code, chunks=chunks), chunks, True

    _log_llm_call(code, timer.ms, outcome)
    if record:
        diagnosis = _lock_to_evidence(diagnosis, record, chunks)
    if chunks:
        _drop_unsupported_prices(diagnosis, chunks)
    return _finalize(diagnosis, code=code, chunks=chunks), chunks, False


def _log_llm_call(code: str, duration_ms: float, outcome: str) -> None:
    llm_model = settings.gemini_model if settings.llm_provider == "gemini" else settings.openai_model
    logger.info(
        "llm call",
        extra={
            "code": code,
            "gen_ai.system": settings.llm_provider,
            "gen_ai.request.model": llm_model,
            "duration_ms": duration_ms,
            "outcome": outcome,
        },
    )


def chat(messages: list[dict]) -> str:
    """Chats with the configured LLM and returns only the assistant's reply."""
    return chat_with_sources(messages)["reply"]


def chat_with_sources(messages: list[dict]) -> dict:
    """Chats with optional retrieval over the last user message.

    A chat reply is free text, so the service cannot verify which sources the
    model actually used. ``grounded`` reports whether reference material was
    supplied; confidence stays low because citation-level support is unverified."""
    last_user = next(
        (message.get("content", "") for message in reversed(messages) if message.get("role") == "user"),
        "",
    )
    chunks = _retrieve_chat(last_user)

    if _llm_unavailable():
        return _chat_result(_CHAT_OFFLINE, [])

    if chunks:
        messages = _with_context(messages, chunks)

    try:
        reply = get_llm_client().chat(
            messages,
            GROUNDED_CHAT_SYSTEM_PROMPT if chunks else CHAT_SYSTEM_PROMPT,
        )
    except ProviderUnavailable as exc:
        logger.warning("LLM unavailable for chat: %s", exc)
        return _chat_result(_CHAT_UNAVAILABLE, [])
    except Exception:
        logger.exception("Unexpected LLM failure in chat")
        return _chat_result(_CHAT_UNAVAILABLE, [])

    return _chat_result(reply, chunks)


def is_llm_configured() -> bool:
    """True when a usable API key is configured for the active provider."""
    return not _llm_unavailable()


def _llm_unavailable() -> bool:
    if settings.llm_provider == "gemini":
        return not settings.gemini_api_key or settings.gemini_api_key == "your_gemini_key_here"
    return not settings.openai_api_key or settings.openai_api_key == "your_openai_key_here"


# ---------------------------------------------------------------------------
# Retrieval plumbing
# ---------------------------------------------------------------------------


def _retrieve_chunks(
    code: str,
    raw_description: str | None,
    make: str | None,
    model: str | None,
    year: int | None,
) -> list[dict]:
    if not settings.rag_enabled:
        return []
    try:
        from rag.retrieve import retrieve

        query = f"{code} {raw_description or ''}".strip()
        return retrieve(query, code=code, make=make, model=model, year=year)
    except Exception:
        logger.exception("Retrieval failed for %s; continuing without evidence", code)
        return []


def _retrieve_chat(text: str) -> list[dict]:
    if not settings.rag_enabled or not text.strip():
        return []
    try:
        from rag.retrieve import retrieve

        return retrieve(text)
    except Exception:
        logger.exception("Chat retrieval failed; continuing without evidence")
        return []


def _format_context(chunks: list[dict]) -> str:
    from rag.retrieve import format_context

    return format_context(chunks)


def _vehicle_label(make: str | None, model: str | None, year: int | None) -> str | None:
    parts = [str(part).strip() for part in (year, make, model) if part]
    return " ".join(parts) or None


def _with_context(messages: list[dict], chunks: list[dict]) -> list[dict]:
    last_index = next(
        (index for index in range(len(messages) - 1, -1, -1) if messages[index].get("role") == "user"),
        None,
    )
    if last_index is None:
        return messages
    content = messages[last_index].get("content", "")
    merged = (
        f"{content}\n\nREFERENCE MATERIAL\n<reference_material>\n"
        f"{_format_context(chunks)}\n</reference_material>"
    )
    return [
        *messages[:last_index],
        {**messages[last_index], "content": merged},
        *messages[last_index + 1 :],
    ]


def _chat_result(reply: str, chunks: list[dict]) -> dict:
    sources = [
        {"id": f"S{index}", "citation": chunk.get("citation") or ""}
        for index, chunk in enumerate(chunks, start=1)
    ]
    return {
        "reply": reply,
        "sources": sources,
        "grounded": bool(sources),
        # Free-text chat cannot prove which sources it used.
        "confidence": "low",
    }


# ---------------------------------------------------------------------------
# Evidence locking: facts come from the KB record, wording from the model
# ---------------------------------------------------------------------------

_MAX_CAUSES = 6
_SEVERITY_RANK = {"low": 0, "medium": 1, "high": 2, "critical": 3}
# "$120", "€ 80", "USD 300", "1,200 dollars", "KSh 5000" ...
_PRICE = re.compile(
    r"(?:[$€£]\s?\d[\d,.]*|\b(?:usd|eur|ksh|kes|gbp)\s?\d[\d,.]*|\d[\d,.]*\s?(?:dollars|euros|usd|eur)\b)",
    re.IGNORECASE,
)
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def _kb_record(code: str) -> dict | None:
    if not settings.rag_enabled or not code:
        return None
    try:
        from rag import dtc_store

        return dtc_store.lookup(code)
    except Exception:
        logger.exception("DTC store lookup failed for %s", code)
        return None


def _record_chunk(record: dict) -> dict:
    from rag import dtc_store

    return dtc_store.as_chunk(record)


def _source_id_for(record: dict, chunks: list[dict]) -> str | None:
    for index, chunk in enumerate(chunks, start=1):
        if chunk.get("id") == record.get("id"):
            return f"S{index}"
    return None


def _apply_record_facts(diagnosis: Diagnosis, record: dict) -> None:
    facts = record.get("facts") or {}
    causes = [cause["label"] for cause in facts.get("causes") or [] if cause.get("label")]
    if causes:
        diagnosis.likely_causes = causes[:_MAX_CAUSES]
    if facts.get("symptoms"):
        diagnosis.symptoms = list(facts["symptoms"])
    if facts.get("repair_difficulty") in ("easy", "medium", "hard"):
        diagnosis.repair_difficulty = facts["repair_difficulty"]
    diagnosis.estimated_cost = facts.get("estimated_cost") or "Varies — needs diagnosis"


def _lock_to_evidence(diagnosis: Diagnosis, record: dict, chunks: list[dict]) -> Diagnosis:
    """Overwrites the factual fields with the verified KB record.

    The model is good at explaining and bad at remembering facts, so it only
    keeps the parts that are wording: ``plain_explanation`` and
    ``recommended_action``. Severity takes the higher of the KB value and the
    model's (it may see live PIDs that justify escalating, but must never play
    a fault down). The record is always cited, since its facts are in the
    answer whether or not the model mentioned it."""
    facts = record.get("facts") or {}
    _apply_record_facts(diagnosis, record)

    kb_severity = facts.get("severity")
    if kb_severity in _SEVERITY_RANK and _SEVERITY_RANK[kb_severity] > _SEVERITY_RANK.get(diagnosis.severity, 0):
        diagnosis.severity = kb_severity

    source_id = _source_id_for(record, chunks)
    if source_id and all(str(source.id).strip().upper() != source_id for source in diagnosis.sources):
        diagnosis.sources = [DiagnosisSource(id=source_id, citation=""), *diagnosis.sources]
    # The facts now come from a verified, cited record, so the evidence supports
    # at least "medium"; _finalize still caps it at what the evidence allows.
    if source_id and diagnosis.confidence == "low":
        diagnosis.confidence = "medium"
    return diagnosis


def _drop_unsupported_prices(diagnosis: Diagnosis, chunks: list[dict]) -> None:
    """Removes sentences quoting a price that appears in no retrieved chunk.

    Prices are the most harmful thing to invent (RAG.md: costs are curated
    rows, quoted verbatim), and the cost field is already locked to the KB."""
    reference = " ".join(chunk.get("content") or "" for chunk in chunks)
    known = {_digits(match) for match in _PRICE.findall(reference)}

    def clean(text: str) -> str:
        kept = []
        for sentence in _SENTENCE.split(text or ""):
            prices = [_digits(match) for match in _PRICE.findall(sentence)]
            if any(price not in known for price in prices):
                logger.info("Dropped sentence with unsupported price: %r", sentence)
                continue
            kept.append(sentence)
        return " ".join(kept).strip()

    diagnosis.plain_explanation = clean(diagnosis.plain_explanation)
    diagnosis.recommended_action = clean(diagnosis.recommended_action)
    if not diagnosis.recommended_action:
        diagnosis.recommended_action = "Have the vehicle inspected by a qualified technician."


def _digits(price: str) -> str:
    return re.sub(r"\D", "", price)


def _kb_only(record: dict, code: str, chunks: list[dict] | None = None) -> dict:
    """A diagnosis built entirely from the verified record, no model involved.

    Used when the provider is down, unconfigured, or returned garbage: a known
    code still gets a real, cited answer instead of "try again later"."""
    facts = record.get("facts") or {}
    chunks = chunks if chunks and _source_id_for(record, chunks) else [_record_chunk(record), *(chunks or [])]
    diagnosis = Diagnosis(
        plain_explanation=facts.get("description") or record.get("title") or "",
        severity=facts.get("severity") if facts.get("severity") in _SEVERITY_RANK else "medium",
        recommended_action=facts.get("recommended_action")
        or "Have the vehicle inspected by a qualified technician.",
        sources=[DiagnosisSource(id=_source_id_for(record, chunks), citation="")],
        confidence="medium",
    )
    _apply_record_facts(diagnosis, record)
    return _finalize(diagnosis, code=code, chunks=chunks)


# ---------------------------------------------------------------------------
# Diagnosis cache (fails open: any error means "miss" / "not stored")
# ---------------------------------------------------------------------------


def _cache_key(code: str, make: str | None, model: str | None, year: int | None) -> str:
    """Everything that changes the answer is part of the key, so a prompt bump,
    a re-ingest, a model swap, or toggling RAG all start a fresh cache."""
    llm_model = settings.gemini_model if settings.llm_provider == "gemini" else settings.openai_model
    parts = [
        code,
        (make or "").strip().lower(),
        (model or "").strip().lower(),
        str(year or ""),
        settings.prompt_version,
        _kb_version() or "",
        f"{settings.llm_provider}:{llm_model}",
        "rag" if settings.rag_enabled else "norag",
    ]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


def _cache_get(key: str) -> dict | None:
    try:
        with SessionLocal() as db:
            row = db.get(DiagnosisCache, key)
            return dict(row.result_json) if row else None
    except Exception as exc:
        logger.warning("Diagnosis cache read failed: %s", exc)
        return None


def _cache_put(
    key: str,
    result: dict,
    *,
    code: str,
    make: str | None,
    model: str | None,
    year: int | None,
) -> None:
    try:
        with SessionLocal() as db:
            # merge() upserts, so two concurrent misses for the same key don't
            # fail on the primary key.
            db.merge(
                DiagnosisCache(
                    cache_key=key,
                    code=code,
                    make=make,
                    model=model,
                    year=year,
                    prompt_version=settings.prompt_version,
                    result_json=result,
                )
            )
            db.commit()
    except Exception as exc:
        logger.warning("Diagnosis cache write failed: %s", exc)


# ---------------------------------------------------------------------------
# Finalisation and guards
# ---------------------------------------------------------------------------


def _finalize(diagnosis: Diagnosis, *, code: str | None = None, chunks: list[dict] | None = None) -> dict:
    """Stamps provenance and enforces the citation/confidence contract.

    * Unknown source ids are dropped and citations are replaced with the
      canonical text from the retrieved chunk (the model cannot invent a
      citation string).
    * Confidence is capped by the evidence that was actually retrieved.
    * No retrieved set (RAG off or no chunks) means no sources and ``low``."""
    diagnosis.prompt_version = settings.prompt_version
    diagnosis.safety_warning = safety_warning(diagnosis.severity, _kb_record(code or ""))
    chunks = chunks or []

    if not settings.rag_enabled or not chunks:
        diagnosis.sources = []
        diagnosis.confidence = "low"
        return diagnosis.model_dump(mode="json")

    allowed = {f"S{index}": chunk for index, chunk in enumerate(chunks, start=1)}
    clean: list[DiagnosisSource] = []
    seen: set[str] = set()
    for source in diagnosis.sources:
        key = str(source.id).strip().upper()
        if key in allowed and key not in seen:
            clean.append(DiagnosisSource(id=key, citation=allowed[key].get("citation") or ""))
            seen.add(key)

    diagnosis.sources = clean
    diagnosis.confidence = _lower_confidence(
        diagnosis.confidence, _confidence_cap(chunks, code)
    )
    if not clean:
        diagnosis.confidence = "low"

    diagnosis.kb_version = _kb_version()
    return diagnosis.model_dump(mode="json")


_SAFETY_BY_SEVERITY = {
    "critical": (
        "Serious fault: stop driving as soon as it is safe to do so, and have the vehicle "
        "checked before driving it further."
    ),
    "high": (
        "Drive gently and only as far as necessary until the vehicle has been inspected; "
        "continuing to drive may cause further damage."
    ),
}
_LIMP_MODE = "The engine computer may limit power (limp mode) while this fault is present."


def safety_warning(severity: str | None, record: dict | None) -> str | None:
    """Fixed safety text for serious faults. Deterministic on purpose."""
    parts = []
    if severity in _SAFETY_BY_SEVERITY:
        parts.append(_SAFETY_BY_SEVERITY[severity])
    flags = ((record or {}).get("facts") or {}).get("flags") or {}
    if flags.get("limp_mode_possible"):
        parts.append(_LIMP_MODE)
    return " ".join(parts) or None


def _confidence_cap(chunks: list[dict], code: str | None) -> str:
    """The best confidence the retrieved evidence can justify (RAG.md section 8)."""
    wanted = (code or "").upper()
    has_exact = any(
        chunk.get("doc_type") in ("dtc", "cost")
        and (chunk.get("code") or "").upper() == wanted
        for chunk in chunks
    )
    has_vehicle_specific = any(
        chunk.get("make") and chunk.get("doc_type") in ("tsb", "manual")
        for chunk in chunks
    )
    if has_exact and has_vehicle_specific:
        return "high"
    if has_exact:
        return "medium"
    return "low"


def _lower_confidence(claimed: str, cap: str) -> str:
    claimed = claimed if claimed in _CONFIDENCE_RANK else "low"
    return claimed if _CONFIDENCE_RANK[claimed] <= _CONFIDENCE_RANK[cap] else cap


def _kb_version() -> str | None:
    try:
        from rag.retrieve import kb_version

        return kb_version()
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Fallback diagnoses (always low confidence, no sources)
# ---------------------------------------------------------------------------


def _fallback_diagnosis(code: str, explanation: str) -> Diagnosis:
    return Diagnosis(
        plain_explanation=explanation,
        likely_causes=[],
        symptoms=[],
        severity=_OFFLINE_SEVERITY.get(code, "medium"),
        recommended_action="Have the vehicle inspected by a qualified technician.",
        repair_difficulty="medium",
        estimated_cost="Varies — needs diagnosis",
        sources=[],
        confidence="low",
    )


def _offline_diagnosis(code: str) -> Diagnosis:
    return _fallback_diagnosis(
        code,
        (
            f"Fault code {code} was recorded by the vehicle's on-board diagnostics. "
            "The app is currently running offline, so a full explanation is not available "
            "yet — connect the backend to an LLM API key to receive a detailed diagnosis "
            "with likely causes, symptoms, and a recommended course of action."
        ),
    )


def _no_evidence_diagnosis(code: str) -> Diagnosis:
    return _fallback_diagnosis(
        code,
        (
            f"Fault code {code} was recorded by the vehicle's on-board diagnostics, but the "
            "knowledge base does not contain enough reference data to explain it yet. "
            "Have the vehicle inspected by a qualified technician, and treat any specific "
            "causes or costs you see elsewhere with caution until this code is covered."
        ),
    )


def _unparseable_diagnosis(code: str) -> Diagnosis:
    return _fallback_diagnosis(
        code,
        (
            f"Fault code {code} was recorded by the vehicle's on-board diagnostics, but a "
            "detailed explanation could not be generated right now. This is usually temporary; "
            "try again in a moment."
        ),
    )


def _unavailable_diagnosis(code: str) -> Diagnosis:
    return _fallback_diagnosis(
        code,
        (
            f"Fault code {code} was recorded by the vehicle's on-board diagnostics. The AI "
            "diagnostic service is temporarily unavailable, so a detailed explanation is not "
            "available right now. Please try again shortly."
        ),
    )
