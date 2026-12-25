"""Minimum severity for faults in safety systems.

The OBDex import rates every body (B) code "low", including every airbag and
seatbelt fault, and rates some brake and steering faults "low" too. An airbag
that may not deploy, or low brake fluid, is not a low-severity fault for a
driver deciding whether to keep driving. These rules only ever raise a
severity, never lower it, so a correct high or critical rating stays.
"""

from __future__ import annotations

import re

_RANK = {"low": 0, "medium": 1, "high": 2, "critical": 3}

# (pattern on the code's title, code systems it applies to, minimum severity).
# Checked in order; the highest matching floor wins.
_RULES: list[tuple[re.Pattern, str, str]] = [
    # Airbags, seatbelt pretensioners, crash sensors and their modules.
    (
        re.compile(
            r"air ?bag|deploy|restraint|pretension|seat ?belt|occupant|crash|squib|\bsrs\b|knee bolster",
            re.I,
        ),
        "BU",
        "high",
    ),
    # Brakes: fluid, overheating, the brake system itself.
    (re.compile(r"brake fluid|brake temperature|brake system|brake booster|brake assist", re.I), "CUP", "high"),
    # ABS, stability and traction control, wheel speed sensors.
    (re.compile(r"\babs\b|anti-?lock|stability|wheel speed", re.I), "CU", "high"),
    # Steering, other brake parts, brake lamps, tyre pressure: worth fixing soon.
    (re.compile(r"steering|brake|tire pressure|tyre pressure|traction", re.I), "BCU", "medium"),
]


def severity_floor(code: str, title: str) -> str | None:
    """The lowest severity this fault may be shown with, or None."""
    system = (code or " ")[0].upper()
    best: str | None = None
    for pattern, systems, floor in _RULES:
        if system in systems and pattern.search(title or ""):
            if best is None or _RANK[floor] > _RANK[best]:
                best = floor
    return best


def apply_floor(severity: str | None, code: str, title: str) -> str:
    """``severity`` raised to the safety floor where one applies."""
    current = severity if severity in _RANK else "medium"
    floor = severity_floor(code, title)
    if floor and _RANK[floor] > _RANK[current]:
        return floor
    return current
