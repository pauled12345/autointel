"""Typed contract for the diagnosis returned by the LLM.

This is the single source of truth for the shape of a diagnosis. It is used by:

* the service layer, to validate and normalise provider output;
* the LLM client, to derive a JSON schema for structured output (next step);
* the eval harness, so tests read fields instead of poking at dicts.

The mobile app consumes the same payload from ``fault_codes.ai_explanation``,
so :meth:`Diagnosis.model_dump` is effectively the wire format. Adding fields is
backward compatible; renaming or removing existing ones is not.
"""

from __future__ import annotations

import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic.json_schema import SkipJsonSchema

SEVERITIES = ("low", "medium", "high", "critical")
DIFFICULTIES = ("easy", "medium", "hard")
CONFIDENCES = ("low", "medium", "high")

# Providers are not always perfectly compliant with the enum values in the
# prompt, so common synonyms are mapped before validation instead of failing.
_SEVERITY_ALIASES = {
    "moderate": "medium",
    "severe": "high",
    "urgent": "high",
    "critical": "critical",
    "crit": "critical",
    "info": "low",
    "informational": "low",
    "none": "low",
}
_DIFFICULTY_ALIASES = {
    "moderate": "medium",
    "difficult": "hard",
    "complex": "hard",
    "simple": "easy",
    "trivial": "easy",
}

_DEFAULT_COST = "Varies — needs diagnosis"


class DiagnosisSource(BaseModel):
    """A reference the model actually used, cited in the answer."""

    model_config = ConfigDict(extra="ignore")

    id: str = Field(description="Bracketed reference id, e.g. 'S1'.")
    citation: str = Field(description="Human-readable source, shown in the app.")


class Diagnosis(BaseModel):
    """Everything the app needs to explain a fault code to a driver."""

    model_config = ConfigDict(extra="ignore")

    plain_explanation: str = ""
    likely_causes: list[str] = Field(default_factory=list)
    symptoms: list[str] = Field(default_factory=list)
    severity: Literal["low", "medium", "high", "critical"] = "medium"
    recommended_action: str = ""
    repair_difficulty: Literal["easy", "medium", "hard"] = "medium"
    estimated_cost: str = _DEFAULT_COST

    # Populated once retrieval is wired in; empty for ungrounded answers.
    # Until then every answer is, by definition, ungrounded — hence "low".
    sources: list[DiagnosisSource] = Field(default_factory=list)
    confidence: Literal["low", "medium", "high"] = "low"

    # Provenance, stamped by the service layer. Hidden from the provider
    # schema so the model cannot invent a version for its own answer.
    prompt_version: SkipJsonSchema[str | None] = None
    kb_version: SkipJsonSchema[str | None] = None
    # "free": built from the KB record only (no LLM); "pro": LLM-written.
    tier: SkipJsonSchema[str | None] = None
    # Set by the service from severity and the KB record's flags, never by the
    # model: safety text must not depend on what the model chose to say.
    safety_warning: SkipJsonSchema[str | None] = None

    @field_validator("plain_explanation", "recommended_action", mode="before")
    @classmethod
    def _clean_text(cls, value) -> str:
        return "" if value is None else str(value).strip()

    @field_validator("estimated_cost", mode="before")
    @classmethod
    def _clean_cost(cls, value) -> str:
        text = "" if value is None else str(value).strip()
        return text or _DEFAULT_COST

    @field_validator("likely_causes", "symptoms", mode="before")
    @classmethod
    def _coerce_list(cls, value) -> list[str]:
        if value is None:
            return []
        if isinstance(value, (list, tuple, set)):
            return [str(item).strip() for item in value if str(item).strip()]
        text = str(value).strip()
        if not text:
            return []
        # Models occasionally return one string instead of a list. Split it on
        # the most likely separator without losing single-phrase entries.
        for separator in ("\n", ";"):
            if separator in text:
                return [part.strip() for part in text.split(separator) if part.strip()]
        if "," in text:
            return [part.strip() for part in text.split(",") if part.strip()]
        return [text]

    @field_validator("severity", mode="before")
    @classmethod
    def _coerce_severity(cls, value) -> str:
        text = ("" if value is None else str(value)).strip().lower()
        text = _SEVERITY_ALIASES.get(text, text)
        return text if text in SEVERITIES else "medium"

    @field_validator("repair_difficulty", mode="before")
    @classmethod
    def _coerce_difficulty(cls, value) -> str:
        text = ("" if value is None else str(value)).strip().lower()
        text = _DIFFICULTY_ALIASES.get(text, text)
        return text if text in DIFFICULTIES else "medium"

    @field_validator("confidence", mode="before")
    @classmethod
    def _coerce_confidence(cls, value) -> str:
        text = ("" if value is None else str(value)).strip().lower()
        return text if text in CONFIDENCES else "low"

    @field_validator("sources", mode="before")
    @classmethod
    def _coerce_sources(cls, value) -> list:
        """Accepts the usual provider drift: a bare id string, or a single object."""
        if value is None:
            return []
        items = value if isinstance(value, (list, tuple, set)) else [value]
        sources = []
        for item in items:
            if isinstance(item, str):
                sources.append({"id": item.strip(), "citation": ""})
            elif isinstance(item, (dict, DiagnosisSource)):
                sources.append(item)
        return sources


class DiagnosisParseError(ValueError):
    """Raised when a provider response cannot be read as a diagnosis."""


_CODE_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)


def parse_diagnosis(raw: str) -> Diagnosis:
    """Parses a provider response into a :class:`Diagnosis`.

    Handles the three failure modes seen in practice: markdown fences, stray
    prose before/after the object, and a bare empty response. Raises
    :class:`DiagnosisParseError` so callers can decide how to degrade.
    """
    text = (raw or "").strip()
    if not text:
        raise DiagnosisParseError("provider returned an empty response")

    text = _CODE_FENCE.sub("", text)

    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise DiagnosisParseError("no JSON object found in provider response") from None
        try:
            data = json.loads(text[start : end + 1])
        except json.JSONDecodeError as exc:
            raise DiagnosisParseError(f"invalid JSON in provider response: {exc}") from exc

    if not isinstance(data, dict):
        raise DiagnosisParseError("provider response is not a JSON object")

    return Diagnosis.model_validate(data)


# ---------------------------------------------------------------------------
# Provider-specific renderings of the same contract
# ---------------------------------------------------------------------------
#
# OpenAI and Gemini both support "constrained decoding", but they accept
# different JSON Schema dialects. Deriving both from Diagnosis keeps a single
# source of truth instead of two hand-maintained schemas that drift apart.


def diagnosis_schema(*, strict: bool = True) -> dict:
    """Full JSON Schema, hardened for OpenAI's strict structured outputs.

    Strict mode requires every object to disallow extra properties and to list
    every property as required, so the defaults in :class:`Diagnosis` are
    dropped here and re-applied by pydantic when the response is parsed."""
    schema = Diagnosis.model_json_schema()
    if strict:
        _harden_for_strict(schema)
    return schema


def gemini_response_schema() -> dict:
    """Flattened schema for Gemini's restricted ``Schema`` proto.

    Gemini 0.8.x has no ``$ref``/``anyOf``/``title``, so definitions are
    inlined, optional fields become ``nullable``, and unsupported keywords are
    removed. The proto rejects unknown fields, so this must be exhaustive."""
    schema = Diagnosis.model_json_schema()
    return _flatten_for_gemini(schema, schema.get("$defs", {}))


_UNSUPPORTED_BY_GEMINI = {
    "$schema",
    "$defs",
    "additionalProperties",
    "anyOf",
    "default",
    "title",
}


def _harden_for_strict(node) -> None:
    if isinstance(node, dict):
        node.pop("default", None)
        for value in list(node.values()):
            _harden_for_strict(value)
        if node.get("type") == "object" and "properties" in node:
            node["additionalProperties"] = False
            node["required"] = list(node["properties"])
    elif isinstance(node, list):
        for item in node:
            _harden_for_strict(item)


def _flatten_for_gemini(node, defs: dict):
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/$defs/"):
            target = dict(defs[ref[len("#/$defs/") :]])
            target.update({k: v for k, v in node.items() if k != "$ref"})
            return _flatten_for_gemini(target, defs)

        options = node.get("anyOf")
        if isinstance(options, list):
            non_null = [opt for opt in options if opt.get("type") != "null"]
            if len(non_null) == 1:
                base = _flatten_for_gemini(non_null[0], defs)
                if len(non_null) != len(options):
                    base["nullable"] = True
                if node.get("description"):
                    base["description"] = node["description"]
                return base
            raise DiagnosisParseError("Gemini schema cannot express a non-nullable union")

        result = {}
        for key, value in node.items():
            if key in _UNSUPPORTED_BY_GEMINI:
                continue
            if key == "properties" and isinstance(value, dict):
                # Property names are user-defined, not schema keywords, so they
                # must not be filtered by _UNSUPPORTED_BY_GEMINI.
                result[key] = {
                    name: _flatten_for_gemini(sub, defs) for name, sub in value.items()
                }
            else:
                result[key] = _flatten_for_gemini(value, defs)
        return result

    if isinstance(node, list):
        return [_flatten_for_gemini(item, defs) for item in node]

    return node
