"""Vehicle metadata normalisation for retrieval scoping.

Drivers type "VW", "volkswagen" or "Volkswagen "; KB rows say "Volkswagen".
Scoping compares normalised, case-folded names so a vehicle-specific TSB is
found however the make was entered. Models are only case/space-folded: model
naming is too varied to alias safely.
"""

from __future__ import annotations

from datetime import datetime, timezone

_MAKE_ALIASES = {
    "vw": "volkswagen",
    "merc": "mercedes-benz",
    "mercedes": "mercedes-benz",
    "mercedes benz": "mercedes-benz",
    "benz": "mercedes-benz",
    "chevy": "chevrolet",
    "landrover": "land rover",
    "range rover": "land rover",
    "mitsu": "mitsubishi",
    "subaru motors": "subaru",
    "toyota motor": "toyota",
}

# Earliest plausible model year for OBD-relevant data, and how far ahead a
# model year can run (next year's models go on sale early).
_MIN_YEAR = 1980


def _fold(value: str | None) -> str | None:
    if value is None:
        return None
    folded = " ".join(str(value).replace("_", " ").split()).lower()
    return folded or None


def normalize_make(make: str | None) -> str | None:
    folded = _fold(make)
    if folded is None:
        return None
    return _MAKE_ALIASES.get(folded, folded)


def normalize_model(model: str | None) -> str | None:
    return _fold(model)


def normalize_year(year) -> int | None:
    """A usable model year, or None (unscoped) for anything implausible."""
    try:
        value = int(year)
    except (TypeError, ValueError):
        return None
    latest = datetime.now(timezone.utc).year + 2
    return value if _MIN_YEAR <= value <= latest else None
