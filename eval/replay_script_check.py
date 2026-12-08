#!/usr/bin/env python3
"""Replay the product's script check (check 4) over the summaries of a real-model run.

Real-model run 3 showed an Arabic refusal that switched to Chinese after two words and still passed check 4, which
then counted only Arabic and Latin letters. This script runs the current check (every letter counts) over every
summary exported from a run's database and lists the ones it now rejects, so the effect of the fix can be checked
against stored answers without calling the model again.

    backend/.venv/bin/python eval/replay_script_check.py eval/results/mac/2026-12-08-run3/real-model-answers.csv
"""

from __future__ import annotations

import csv
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from rfa.ai.validator import script_ok  # noqa: E402  (the product's own check)


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    rejected: Counter[tuple[str, str]] = Counter()
    total: Counter[tuple[str, str]] = Counter()
    with open(sys.argv[1], encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if not row.get("summary"):
                continue
            key = (row.get("prompt_version") or "v4", row["language"])
            total[key] += 1
            if not script_ok(row["summary"], row["language"]):
                rejected[key] += 1
                print(f"{key[0]} {key[1]} {row['unit_id']} {row['answer_status']}: {row['summary']}")
    print()
    print("| Prompt | Language | Summaries | Rejected by check 4 now |")
    print("| --- | --- | --- | --- |")
    for key in sorted(total):
        print(f"| {key[0]} | {key[1]} | {total[key]} | {rejected[key]} |")
    return 0


if __name__ == "__main__":
    sys.exit(main())
