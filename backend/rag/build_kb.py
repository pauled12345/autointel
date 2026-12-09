"""Build the DTC knowledge base from OBDex (https://github.com/foerbsnavi/OBDex).

OBDex is a CC0 (public-domain) database of all 9,533 generic OBD-II codes,
each rewritten from at least two verified sources (CARB 13 CCR 1968.2,
manufacturer documents, NHTSA bulletins). That licence is what lets the
result live in the public repo under ``kb/public/``.

Usage, from backend/ with the venv active:

    git clone --depth 1 https://github.com/foerbsnavi/OBDex <somewhere>
    python -m rag.build_kb --obdex-dir <somewhere>/data/generic

Each output line serves two consumers:

* ``rag.ingest`` embeds the text rendered from ``facts`` into pgvector (vector + full-text arms);
* ``rag.dtc_store`` loads ``facts`` for the exact-match arm and for the
  evidence-locked fields of a diagnosis (causes, symptoms, cost, difficulty,
  severity), which are copied verbatim rather than generated.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

import yaml

from finetune.build_obdex_dataset import derive_action, derive_severity
# rag.dtc_store.render_content derives the embedded text from ``facts`` at load
# time, so the file stores each description once.

OUTPUT = Path(__file__).resolve().parent / "kb" / "public" / "obdex_dtc.jsonl"
LICENSE = "cc0-1.0"
_LIKELIHOOD_ORDER = {"high": 0, "medium": 1, "low": 2}
_DIFFICULTY = {"easy": "easy", "medium": "medium", "hard": "hard", "shop_only": "hard"}
_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def _en(value) -> str:
    if isinstance(value, dict):
        value = value.get("en") or ""
    return " ".join(str(value or "").split())


def format_cost(repair: dict) -> str | None:
    cost = repair.get("estimated_cost_eur")
    if not cost or len(cost) != 2:
        return None
    low, high = cost
    # Quoted in the source currency on purpose: converting at a guessed rate
    # would be exactly the kind of invented number the KB exists to prevent.
    return f"€{low} - €{high} (OBDex estimate)"


def convert(entry: dict, upstream_sha: str | None) -> dict:
    code = entry["code"].strip().upper()
    title = _en(entry.get("title"))
    description = _en(entry.get("description"))
    repair = entry.get("repair") or {}
    flags = entry.get("flags") or {}
    raw_difficulty = repair.get("difficulty")

    causes = sorted(
        (
            {"label": _en(cause.get("label")), "likelihood": cause.get("likelihood") or "low"}
            for cause in entry.get("common_causes") or []
        ),
        key=lambda cause: _LIKELIHOOD_ORDER.get(cause["likelihood"], 3),
    )
    causes = [cause for cause in causes if cause["label"]]
    symptoms = [text for text in (_en(symptom) for symptom in entry.get("symptoms") or []) if text]
    sources = [str(url) for url in entry.get("sources") or []]
    related = [str(other) for other in entry.get("related_codes") or []]
    cost = format_cost(repair)

    facts = {
        "title": title,
        "description": description,
        "causes": causes,
        "symptoms": symptoms,
        "severity": derive_severity(flags, raw_difficulty),
        "recommended_action": derive_action(flags, raw_difficulty),
        "repair_difficulty": _DIFFICULTY.get(raw_difficulty, "medium"),
        "estimated_cost": cost,
        "diy_possible": repair.get("diy_possible"),
        "estimated_hours": repair.get("estimated_hours"),
        "flags": flags,
        "related_codes": related,
        "sources": sources,
        "reviewed": str(entry.get("reviewed") or "") or None,
    }

    return {
        "id": f"obdex-{code.lower()}",
        "doc_type": "dtc",
        "code": code,
        "system": entry.get("category"),
        "make": None,
        "model": None,
        "year_from": None,
        "year_to": None,
        "title": f"{code} - {title}",
        "citation": f"OBDex {code} - {title}",
        "source_url": sources[0] if sources else None,
        "license": LICENSE,
        "upstream": f"foerbsnavi/OBDex@{upstream_sha}" if upstream_sha else "foerbsnavi/OBDex",
        "facts": facts,
    }


def _upstream_sha(obdex_dir: Path) -> str | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(obdex_dir), "rev-parse", "HEAD"],
            capture_output=True, text=True, check=True,
        )
        return result.stdout.strip() or None
    except Exception:
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build kb/public/obdex_dtc.jsonl from OBDex.")
    parser.add_argument("--obdex-dir", type=Path, required=True, help="OBDex data/generic directory")
    parser.add_argument("-o", "--output", type=Path, default=OUTPUT)
    args = parser.parse_args(argv)

    files = sorted(args.obdex_dir.glob("*.yaml"))
    if not files:
        raise SystemExit(f"no *.yaml files in {args.obdex_dir}")
    sha = _upstream_sha(args.obdex_dir)

    rows: dict[str, dict] = {}
    for path in files:
        for entry in yaml.load(path.read_text(encoding="utf-8"), Loader=_LOADER) or []:
            row = convert(entry, sha)
            if row["code"] in rows:
                raise SystemExit(f"duplicate code {row['code']} in {path.name}")
            rows[row["code"]] = row

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(
            f"# Generated by rag/build_kb.py from foerbsnavi/OBDex@{sha or 'unknown'} "
            "(CC0-1.0). Do not edit by hand; re-run the builder.\n"
        )
        for code in sorted(rows):
            handle.write(json.dumps(rows[code], ensure_ascii=False) + "\n")

    print(f"wrote {len(rows)} codes to {args.output} ({args.output.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
