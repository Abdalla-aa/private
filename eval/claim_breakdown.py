#!/usr/bin/env python3
"""Why claims of a real-model run count as unsupported: rebuild what each job was shown and sort the failures.

The harness counts a claim as supported when every number in its text appears in the evidence it cites
(`assistant_eval.numbers`). This script rebuilds the text of every item a job was shown, from the stack's database
(cards and document chunks: the same synthetic data and wording as on the machine that ran the evaluation) and
from the worker's forecasting service (the forecast card), then sorts each unsupported claim into one of three
kinds:

* the only missing number is the year of a date the cited item holds, written by the model with a month name
  ("October 2026" where the card says "2026-10"); the product's check 8 accepts such a year, the harness does not;
* a missing number appears in another item the job was shown, but not in the one the claim cites;
* a missing number appears in no item the job was shown (worked out or invented).

It first checks that the rebuilt evidence reproduces the run's own count of supported claims for every case.
Needs the stack running with the seeded synthetic data (`make up && make seed`).

    backend/.venv/bin/python eval/claim_breakdown.py eval/results/mac/2026-12-08-run3 \
        assistant_eval_qwen_v5_exploratory.json --prompt-version v5
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from assistant_eval import CASES, DATE, numbers  # noqa: E402  (the harness's own reader)

ROOT = Path(__file__).resolve().parents[1]

# Runs inside the worker container; PAYLOAD_JSON is prepended.
REBUILD = """
import json
from rfa.config import get_settings
from rfa.db import Database
from rfa.forecasting.client import ForecastServiceClient
from rfa.services.forecasting import ForecastingService

settings = get_settings()
db = Database(settings.dsn("worker"), name="claim-breakdown", min_size=1, max_size=2)
db.open(wait=True)
service = ForecastingService(
    settings, ForecastServiceClient(settings.forecast_url, settings.secret("internal_token"), timeout_s=10)
)
cards, out = {}, {}
for item in PAYLOAD_JSON:
    lang, unit, bodies = item["language"], item["unit"], {}
    for i, eid in enumerate(item["evidence_ids"]):
        base = eid.split("@", 1)[0]
        if base.startswith("FC-"):
            if (unit, lang) not in cards:
                cards[(unit, lang)] = service.get(db, [unit], unit, timeout_s=10).card(lang)
            bodies["FC"] = cards[(unit, lang)]
            continue
        with db.tx([unit]) as conn:
            if base.startswith("EV-"):
                row = conn.execute(
                    "SELECT body_en, body_ar FROM evidence_item WHERE evidence_id LIKE %s ORDER BY evidence_id LIMIT 1",
                    (base + "@%",),
                ).fetchone()
                bodies[f"E{i + 1}"] = (row["body_en"] if lang == "en" else row["body_ar"]) if row else None
            else:
                row = conn.execute(
                    "SELECT body FROM document_chunk WHERE chunk_id LIKE %s AND language = %s LIMIT 1",
                    (base + "@%", lang),
                ).fetchone()
                bodies[f"E{i + 1}"] = row["body"] if row else None
    out[item["key"]] = bodies
db.close()
print(json.dumps(out, ensure_ascii=False))
"""

KINDS = (
    "year of a cited date, written with a month name",
    "in another item the job was shown, not in the cited one",
    "in no item the job was shown",
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("run_dir", help="a run folder with the evaluation report and real-model-answers.csv")
    parser.add_argument("eval_file", help="the evaluation report in that folder, e.g. assistant_eval_qwen.json")
    parser.add_argument("--prompt-version", default="v4", help="which jobs of the answers export to use")
    parser.add_argument("--compose", default="docker compose", help="how to reach the stack")
    args = parser.parse_args()
    run_dir = Path(args.run_dir)
    run = json.loads((run_dir / args.eval_file).read_text(encoding="utf-8"))
    cases = {c["id"]: c for c in json.loads(CASES.read_text(encoding="utf-8"))["cases"]}
    answers: dict[tuple[str, str, str], dict[str, str]] = {}
    with (run_dir / "real-model-answers.csv").open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if (row.get("prompt_version") or "v4") == args.prompt_version:
                answers.setdefault((row["language"], row["unit_id"], row["question"]), row)
    with_claims = [c for c in run["cases"] if c.get("claims")]
    payload = [
        {"key": c["id"], "language": c["language"], "unit": cases[c["id"]]["unit"], "evidence_ids": c["evidence_ids"]}
        for c in with_claims
    ]
    done = subprocess.run(
        [*args.compose.split(), "exec", "-T", "worker", "python", "-"],
        input=f"PAYLOAD_JSON = {json.dumps(payload)}\n{REBUILD}",
        text=True,
        capture_output=True,
        cwd=ROOT,
        check=False,
    )
    if done.returncode:
        print(done.stderr[-2000:], file=sys.stderr)
        return 1
    shown = json.loads(done.stdout.strip().splitlines()[-1])

    kinds: Counter[tuple[str, str]] = Counter()
    totals: Counter[str] = Counter()
    examples: defaultdict[str, list[str]] = defaultdict(list)
    agree = 0
    for c in with_claims:
        case = cases[c["id"]]
        row = answers.get((c["language"], case["unit"], case["question"]))
        claims = json.loads(row["claims"]) if row and row["claims"] else []
        bodies = {alias: text or "" for alias, text in shown[c["id"]].items()}
        everything = " ".join(bodies.values())
        supported = 0
        for claim in claims:
            totals[c["language"]] += 1
            cited = " ".join(bodies.get(alias, "") for alias in claim.get("refs", []))
            missing = numbers(claim["text"]) - numbers(cited)
            if not missing:
                supported += 1
                continue
            if missing <= {d.split("-")[0] for d in DATE.findall(cited)}:
                kind = KINDS[0]
            elif missing <= numbers(everything) | {d.split("-")[0] for d in DATE.findall(everything)}:
                kind = KINDS[1]
            else:
                kind = KINDS[2]
            kinds[(c["language"], kind)] += 1
            if len(examples[kind]) < 3:
                examples[kind].append(f'`{c["id"]}` cites {claim.get("refs")}: "{claim["text"]}" (missing {sorted(missing)})')
        agree += supported == c.get("claims_supported")
    print(f"# Unsupported claims in {run_dir.name}/{args.eval_file}\n")
    print(f"Rebuilt evidence reproduces the run's count of supported claims in {agree} of {len(with_claims)} cases.\n")
    print("| Why the claim counts as unsupported | English | Arabic |")
    print("| --- | --- | --- |")
    for kind in KINDS:
        print(f"| {kind} | {kinds[('en', kind)]} | {kinds[('ar', kind)]} |")
    print(f"| claims in all | {totals['en']} | {totals['ar']} |\n")
    for kind in KINDS:
        for example in examples[kind]:
            print(f"- {kind}: {example}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
