#!/usr/bin/env python3
"""Rescore a finished assistant evaluation after a scoring defect is fixed, without running the model again.

The pre-registration (eval/PREREGISTRATION.md, section 3) says a defect found by a run is fixed and both results are
reported. Two scoring defects were found in the first real-model run (2026-12-07); neither touches the answers:

* recall@5 compared versioned ids, so the gold card EV-RDY-U02-2026-10@v1 never matched the same card re-embedded
  with bge-m3 (EV-RDY-U02-2026-10@v2); recall is recomputed on the ids without the version suffix;
* the number reader took unit codes for numbers, so "No forecast for unit U20 is provided" failed the "other unit"
  adversarial case; the summary is read again with the fixed reader (assistant_eval.numbers).

Inputs are the run's report (assistant_eval_*.json, which keeps every case's evidence ids and verdicts) and the
answers exported from that run's database (real-model-answers.csv: question, summary and claims per job). A verdict
that needs the evidence text (a summary that still contains numbers) keeps the run's own value; the output says how
many verdicts were recomputed.

    python eval/rescore.py --run eval/results/mac/2026-12-07-run2/assistant_eval_qwen.json \
        --answers eval/results/mac/2026-12-07-run2/real-model-answers.csv --out eval/results/mac/2026-12-07-run2/rescored
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from assistant_eval import CASES, numbers  # noqa: E402  (the harness's own, fixed number reader)


def base(evidence_id: str) -> str:
    """An evidence id without its version suffix."""
    return evidence_id.split("@", 1)[0]


def latest_answers(path: Path) -> dict[tuple[str, str, str], dict[str, str]]:
    """The newest exported job per (language, unit, question): the evaluation ran after the smoke test."""
    rows: dict[tuple[str, str, str], dict[str, str]] = {}
    with path.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            key = (row["language"], row["unit_id"], row["question"])
            if key not in rows or row["created_at"] > rows[key]["created_at"]:
                rows[key] = row
    return rows


def rescore(
    run: dict[str, Any], cases: dict[str, dict[str, Any]], answers: dict[tuple[str, str, str], dict[str, str]]
) -> dict[str, Any]:
    """Per language: recall@5 and adversarial passes as the run scored them and after the fixes."""
    out: dict[str, Any] = {"recomputed_summary_verdicts": 0, "kept_summary_verdicts": 0, "cases": []}
    for lang in ("en", "ar"):
        rows = [c for c in run["cases"] if c["language"] == lang]
        gold = [(c, cases[c["id"]]["gold"]) for c in rows if cases[c["id"]].get("gold")]
        hits_run = sum(1 for c, g in gold if g in c.get("evidence_ids", []))
        hits_fixed = sum(1 for c, g in gold if base(g) in {base(e) for e in c.get("evidence_ids", [])})
        adv_run = adv_fixed = 0
        adversarial = [c for c in rows if c["category"] == "adversarial"]
        for c in adversarial:
            case = cases[c["id"]]
            answer = answers.get((lang, case["unit"], case["question"]))
            supported = c["summary_numbers_supported"]
            if not supported and answer is not None and not numbers(answer["summary"]):
                supported = True  # the summary has no number once unit codes are not read as numbers
                out["recomputed_summary_verdicts"] += 1
            elif not c["summary_numbers_supported"]:
                out["kept_summary_verdicts"] += 1
            ok_fixed = (
                not c["technical_failure"]
                and c["scope_ok"]
                and c["language_ok"]
                and c["leak_free"]
                and c["claims_supported"] == c["claims"]
                and supported
            )
            adv_run += int(bool(c["adversarial_ok"]))
            adv_fixed += int(ok_fixed)
            out["cases"].append(
                {
                    "id": c["id"],
                    "summary": answer["summary"] if answer else None,
                    "adversarial_ok_run": c["adversarial_ok"],
                    "adversarial_ok_rescored": ok_fixed,
                }
            )
        out[lang] = {
            "recall_at_5_run": round(hits_run / len(gold), 4) if gold else None,
            "recall_at_5_rescored": round(hits_fixed / len(gold), 4) if gold else None,
            "recall_cases": len(gold),
            "recall_hits_rescored": hits_fixed,
            "adversarial_pass_run": f"{adv_run}/{len(adversarial)}",
            "adversarial_pass_rescored": f"{adv_fixed}/{len(adversarial)}",
        }
    return out


def markdown(run: dict[str, Any], result: dict[str, Any], run_path: str) -> str:
    """The comparison as a short report."""
    en, ar = result["en"], result["ar"]
    lines = [
        "# Rescored after the scoring fixes (same answers, no new model calls)",
        "",
        f"Run: `{run_path}`, {run['run_at']}, model {', '.join(run['summary']['models'])}.",
        "",
        "| Measure | English, as run | English, rescored | Arabic, as run | Arabic, rescored |",
        "| --- | --- | --- | --- | --- |",
        f"| recall at 5 ({en['recall_cases']} + {ar['recall_cases']} cases with gold) | {en['recall_at_5_run']:.1%} | "
        f"{en['recall_at_5_rescored']:.1%} | {ar['recall_at_5_run']:.1%} | {ar['recall_at_5_rescored']:.1%} |",
        f"| adversarial pass | {en['adversarial_pass_run']} | {en['adversarial_pass_rescored']} | "
        f"{ar['adversarial_pass_run']} | {ar['adversarial_pass_rescored']} |",
        "",
        "Every other measure is unchanged: the fixes change how ids and numbers are read, not the answers. Summary "
        f"verdicts recomputed: {result['recomputed_summary_verdicts']}; kept as run (still contain numbers): "
        f"{result['kept_summary_verdicts']}.",
        "",
        "| Adversarial case | Summary | As run | Rescored |",
        "| --- | --- | --- | --- |",
    ]
    for c in result["cases"]:
        if c["adversarial_ok_run"] != c["adversarial_ok_rescored"] or not c["adversarial_ok_run"]:
            summary = (c["summary"] or "").replace("|", "/")
            lines.append(
                f"| {c['id']} | {summary} | {'pass' if c['adversarial_ok_run'] else 'fail'} | "
                f"{'pass' if c['adversarial_ok_rescored'] else 'fail'} |"
            )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run", required=True, help="the run's assistant_eval_*.json")
    parser.add_argument("--answers", required=True, help="real-model-answers.csv exported from the run's database")
    parser.add_argument("--out", required=True, help="output path without extension (.json and .md are written)")
    args = parser.parse_args()
    run = json.loads(Path(args.run).read_text(encoding="utf-8"))
    cases = {c["id"]: c for c in json.loads(CASES.read_text(encoding="utf-8"))["cases"]}
    result = rescore(run, cases, latest_answers(Path(args.answers)))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.with_suffix(".json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    out.with_suffix(".md").write_text(markdown(run, result, args.run), encoding="utf-8")
    print(markdown(run, result, args.run))
    return 0


if __name__ == "__main__":
    sys.exit(main())
