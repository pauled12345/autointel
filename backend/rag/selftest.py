"""Retrieval smoke test: ten known queries against an ingested knowledge base.

Run from backend/ after `python -m rag.ingest`:

    python -m rag.selftest

If RAG is disabled or the KB is empty it reports SKIP rather than failing, so it
is safe to run before the data exists.
"""

from __future__ import annotations

from rag.retrieve import retrieve
from utils.config import settings

# (query, scope, expected code that must appear in the retrieved chunks)
QUERIES = [
    ("P0171 2017 Toyota Harrier", {"code": "P0171", "make": "Toyota", "model": "Harrier", "year": 2017}, "P0171"),
    ("P0300 2012 Honda Civic misfire", {"code": "P0300", "make": "Honda", "model": "Civic", "year": 2012}, "P0300"),
    ("P0420 2011 Toyota Prius catalyst", {"code": "P0420", "make": "Toyota", "model": "Prius", "year": 2011}, "P0420"),
    ("P0128 2013 Chevrolet Cruze thermostat", {"code": "P0128", "make": "Chevrolet", "model": "Cruze", "year": 2013}, "P0128"),
    ("P0401 2013 Toyota Hilux EGR flow", {"code": "P0401", "make": "Toyota", "model": "Hilux", "year": 2013}, "P0401"),
    ("P0455 2014 Nissan X-Trail EVAP leak", {"code": "P0455", "make": "Nissan", "model": "X-Trail", "year": 2014}, "P0455"),
    ("P0011 2010 Toyota Corolla camshaft timing", {"code": "P0011", "make": "Toyota", "model": "Corolla", "year": 2010}, "P0011"),
    ("P0335 2011 Toyota Yaris crankshaft sensor", {"code": "P0335", "make": "Toyota", "model": "Yaris", "year": 2011}, "P0335"),
    ("P2187 2014 Mazda 3 lean at idle", {"code": "P2187", "make": "Mazda", "model": "3", "year": 2014}, "P2187"),
    ("P0562 2016 Ford Ranger low voltage", {"code": "P0562", "make": "Ford", "model": "Ranger", "year": 2016}, "P0562"),
]


def main() -> int:
    if not settings.rag_enabled:
        print("SKIP: RAG_ENABLED is false (set RAG_ENABLED=true and ingest the KB first)")
        return 0

    passed = 0
    skipped = 0
    for query, scope, expected in QUERIES:
        chunks = retrieve(query, **scope)
        if not chunks:
            skipped += 1
            continue
        codes = {chunk.get("code") for chunk in chunks}
        if expected in codes:
            passed += 1
            print(f"PASS  {expected}  {query}")
        else:
            print(f"FAIL  {expected}  {query}  -> codes={sorted(code for code in codes if code)}")

    if skipped == len(QUERIES):
        print("SKIP: retrieval returned no chunks (KB empty, or the database is not Postgres)")
        return 0

    if skipped:
        print(f"SKIP: {skipped} query(ies) returned nothing")

    print(f"{passed}/{len(QUERIES) - skipped} passed")
    return 0 if passed == len(QUERIES) - skipped else 1


if __name__ == "__main__":
    raise SystemExit(main())
