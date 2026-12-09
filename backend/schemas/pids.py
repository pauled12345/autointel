"""The live sensors the API accepts, with their units and physical ranges.

Ranges are the full span the SAE J1979 formula can produce, so a value
outside them can only come from a decoding bug or a forged request. Names are
accepted as the canonical key, the Mode 01 PID (``010C``), or the label the
mobile app shows (``Coolant Temp``), and stored canonical.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PidRule:
    key: str
    mode01: str | None
    label: str
    units: tuple[str, ...]
    minimum: float
    maximum: float


PIDS: tuple[PidRule, ...] = (
    PidRule("RPM", "010C", "RPM", ("rpm",), 0, 16383.75),
    PidRule("SPEED", "010D", "Speed", ("km/h",), 0, 255),
    PidRule("COOLANT_TEMP", "0105", "Coolant Temp", ("°C", "C", "degC"), -40, 215),
    PidRule("ENGINE_LOAD", "0104", "Engine Load", ("%",), 0, 100),
    PidRule("FUEL_LEVEL", "012F", "Fuel Level", ("%",), 0, 100),
    PidRule("FUEL_RATE", "015E", "Fuel Rate", ("L/h",), 0, 3276.75),
    PidRule("INTAKE_TEMP", "010F", "Intake Temp", ("°C", "C", "degC"), -40, 215),
    PidRule("THROTTLE_POS", "0111", "Throttle Position", ("%",), 0, 100),
    PidRule("CONTROL_VOLTAGE", "0142", "Control Module Voltage", ("V",), 0, 65.535),
    # Derived by the app (speed / fuel rate). Bounded generously; the app must
    # not send it when the fuel rate is zero.
    PidRule("FUEL_ECONOMY", None, "Fuel Economy", ("km/l",), 0, 200),
)


def _fold(name: str) -> str:
    return "".join(ch for ch in name.upper() if ch.isalnum())


_LOOKUP: dict[str, PidRule] = {}
for _rule in PIDS:
    for _alias in (_rule.key, _rule.label, _rule.mode01, "DERIVED_KM_L" if _rule.key == "FUEL_ECONOMY" else None):
        if _alias:
            _LOOKUP[_fold(_alias)] = _rule


def resolve(name: str) -> PidRule | None:
    return _LOOKUP.get(_fold(name or ""))


def accepted_names() -> list[str]:
    return [rule.key for rule in PIDS]
