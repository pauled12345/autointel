"""Exports an eval run as a CSV for human review (golden answers).

    python -m eval.export_for_review eval/results/<run>.json > review.csv

A reviewer (ideally a mechanic) fills in the last three columns per row:

    verdict          correct | partly | wrong | unsafe
    unsupported      claims in the answer that are wrong or unsupported
    golden_answer    what a correct answer must contain (short)

Reviewed rows go into eval/golden/answers.jsonl (one JSON object per line:
code, make, model, year, golden_facts, reviewer, reviewed_on). Items in
questions*.jsonl then get "reviewed": true and their expected_facts from the
golden file. Until that happens every generated item stays "reviewed": false
and its answer-quality numbers are provisional.
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if len(args) != 1:
        print(__doc__)
        return 2
    run = json.loads(Path(args[0]).read_text(encoding="utf-8"))
    writer = csv.writer(sys.stdout)
    writer.writerow([
        "code", "vehicle", "question", "severity", "confidence", "judge_unsupported",
        "verdict", "unsupported", "golden_answer",
    ])
    for item in run.get("items", []):
        vehicle = " ".join(str(part) for part in (item.get("year"), item.get("make"), item.get("model")) if part)
        writer.writerow([
            item.get("code"), vehicle, item.get("question"), item.get("severity"), item.get("confidence"),
            "; ".join(item.get("unsupported_claims") or []), "", "", "",
        ])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
