# Golden answers (human-reviewed)

Empty on purpose: nothing here has been reviewed yet. Every generated eval item
is marked `"reviewed": false`, and its answer-quality numbers are provisional
until a person has checked them.

Workflow: `python -m eval.export_for_review eval/results/<run>.json > review.csv`,
have a qualified reviewer fill in the verdict columns, then record accepted
rows in `answers.jsonl` here (format in `eval/export_for_review.py`).
