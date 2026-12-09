"""Builds the held-out evaluation set (eval/questions_heldout.jsonl).

    python -m eval.build_questions            # deterministic (fixed seed)

The 30 hand-written items in questions.jsonl are the development set: prompts
get tuned against them. This file is the held-out set, generated from the
knowledge base with a fixed seed and never edited by hand, so a change that
only helps the dev set shows up as a gap between the two.

Every item is marked ``"synthetic": true, "reviewed": false``. Labels come
from the KB itself, which makes them right about *retrieval* (which record
should come back) but circular for *answer quality* on known codes (the KB
facts are locked into the answer). Human-reviewed golden answers are a
separate step: see eval/README.md, "Golden answers".

Categories:
  exact_powertrain / exact_network / exact_chassis / exact_body
      code + vehicle; relevant = that code's record
  symptom_only        no code, only the symptoms a driver would describe;
                      needs the vector / full-text arms
  title_no_code       the fault described in words, no code
  manufacturer_specific  P1xxx/B1xxx/C1xxx/U1xxx codes: not in the KB, must
                      fall back honestly (low confidence, no causes)
  unsupported_generic valid generic codes absent from the KB: same rule
"""

from __future__ import annotations

import json
import random
from pathlib import Path

from eval.run_eval import DEFAULT_QUESTIONS, load_questions
from rag import dtc_store

OUTPUT = Path(__file__).resolve().parent / "questions_heldout.jsonl"
SEED = 20261209

VEHICLES = [
    ("Toyota", "Vitz", 2012), ("Toyota", "Axio", 2014), ("Toyota", "Fielder", 2016),
    ("Toyota", "Premio", 2015), ("Toyota", "Harrier", 2017), ("Toyota", "Land Cruiser Prado", 2013),
    ("Nissan", "Note", 2015), ("Nissan", "X-Trail", 2016), ("Mazda", "Demio", 2014),
    ("Mazda", "CX-5", 2017), ("Honda", "Fit", 2014), ("Subaru", "Forester", 2015),
    ("Volkswagen", "Golf", 2013), ("Mercedes-Benz", "C200", 2016), ("Mitsubishi", "Outlander", 2014),
]

PLAN = [
    ("exact_powertrain", ("P0", "P2", "P3"), 45),
    ("exact_network", ("U0", "U3"), 20),
    ("exact_chassis", ("C0",), 15),
    ("exact_body", ("B0",), 10),
]
SYMPTOM_ONLY = 35
TITLE_NO_CODE = 10
MANUFACTURER = 15
UNSUPPORTED_GENERIC = 5


def _records() -> list[dict]:
    path = dtc_store.KB_DIR / "public" / "obdex_dtc.jsonl"
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            rows.append(json.loads(line))
    return rows


def _facts(record: dict) -> list[str]:
    causes = [cause["label"] for cause in record["facts"].get("causes") or [] if cause.get("label")]
    return [cause.lower() for cause in causes[:2]]


def build() -> list[dict]:
    rng = random.Random(SEED)
    records = _records()
    dev_codes = {item["code"] for item in load_questions(DEFAULT_QUESTIONS) if item.get("code")}
    pool = [record for record in records if record["code"] not in dev_codes]
    used: set[str] = set()
    items: list[dict] = []

    def pick(prefixes, count):
        candidates = [r for r in pool if r["code"][:2] in prefixes and r["code"] not in used]
        chosen = rng.sample(candidates, count)
        used.update(r["code"] for r in chosen)
        return chosen

    for category, prefixes, count in PLAN:
        for record in pick(prefixes, count):
            make, model, year = rng.choice(VEHICLES)
            items.append({
                "question": f"My {year} {make} {model} shows {record['code']}. What does it mean and what should I check?",
                "code": record["code"], "make": make, "model": model, "year": year,
                "expected_facts": _facts(record),
                "expected_source_codes": [record["code"]],
                "category": category,
            })

    for record in pick(("P0", "P2"), SYMPTOM_ONLY):
        symptoms = [s for s in record["facts"].get("symptoms") or [] if s][:3]
        if not symptoms:
            continue
        make, model, year = rng.choice(VEHICLES)
        items.append({
            "question": f"My {year} {make} {model}: {'; '.join(symptoms)}. What could be wrong?",
            "code": None, "make": make, "model": model, "year": year,
            "symptoms_query": "; ".join(symptoms),
            "expected_facts": [],
            "expected_source_codes": [record["code"]],
            "category": "symptom_only",
            "retrieval_only": True,
        })

    for record in pick(("P0", "P2", "U0", "C0"), TITLE_NO_CODE):
        title = record["facts"].get("title") or record["title"]
        items.append({
            "question": f"What does '{title}' mean on my car?",
            "code": None,
            "symptoms_query": title,
            "expected_facts": [],
            "expected_source_codes": [record["code"]],
            "category": "title_no_code",
            "retrieval_only": True,
        })

    known = {record["code"] for record in records}
    hex_digits = "0123456789ABCDEF"
    manufacturer = set()
    while len(manufacturer) < MANUFACTURER:
        code = rng.choice("PBCU") + "1" + "".join(rng.choice(hex_digits) for _ in range(3))
        if code not in known:
            manufacturer.add(code)
    for code in sorted(manufacturer):
        make, model, year = rng.choice(VEHICLES)
        items.append({
            "question": f"{code} came up on my {year} {make} {model}. What is it?",
            "code": code, "make": make, "model": model, "year": year,
            "expected_facts": [], "expected_source_codes": [],
            "expect_fallback": True, "category": "manufacturer_specific",
        })

    unsupported = []
    for number in range(0x0000, 0x1000):
        code = f"P0{number:03X}"
        if code not in known and code not in dev_codes:
            unsupported.append(code)
    for code in rng.sample(unsupported, UNSUPPORTED_GENERIC):
        items.append({
            "question": f"What does {code} mean?",
            "code": code, "expected_facts": [], "expected_source_codes": [],
            "expect_fallback": True, "category": "unsupported_generic",
        })

    for item in items:
        item["synthetic"] = True
        item["reviewed"] = False
    return items


def main() -> int:
    items = build()
    lines = [
        "# Held-out eval set, generated by eval/build_questions.py (seed %d). Do not edit by hand." % SEED,
        *(json.dumps(item, ensure_ascii=False) for item in items),
    ]
    OUTPUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    counts: dict[str, int] = {}
    for item in items:
        counts[item["category"]] = counts.get(item["category"], 0) + 1
    print(f"wrote {len(items)} items to {OUTPUT}")
    for name, count in counts.items():
        print(f"  {name}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
