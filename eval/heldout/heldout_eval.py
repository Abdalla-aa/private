#!/usr/bin/env python3
"""Held-out retrieval test for policy r2 (see eval/PREREGISTRATION.md).

Runs the cases in eval/heldout/cases_v1.json through the production retrieval code inside the running ``worker``
container (``retrieval_probe.py``), then scores recall@5 and MRR@5 for r2 and three single-leg baselines, with
Wilson 95 % intervals, and checks the pre-registered criteria HO-1 to HO-3.

    python eval/heldout/heldout_eval.py                       # held-out set, once per embedder
    python eval/heldout/heldout_eval.py --tuning              # the 48 tuning-set gold items (harness check)
    python eval/heldout/heldout_eval.py --compose "docker compose --env-file .env.offline"

The held-out run refuses to start if the case file differs from the registered SHA-256, and refuses to overwrite an
earlier result for the same embedder unless ``--force-rerun`` is given (a rerun is then recorded in the output).
Results: eval/results/heldout/retrieval-<embedder>.json and .md.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import re
import shlex
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
CASES = HERE / "cases_v1.json"
PREREG = ROOT / "eval" / "PREREGISTRATION.md"
TUNING = ROOT / "eval" / "assistant_cases.json"
RESULTS = ROOT / "eval" / "results" / "heldout"
METHODS = ("r2", "recency_only", "text_only", "vector_only")
# Tuning-set recall@5 of r2 (eval/results/assistant_eval.md), the reference for HO-2.
TUNED = {"en": 0.958, "ar": 0.750}
HO1_MIN = 0.80
HO2_MAX_DROP = 0.10


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson score interval for k successes in n trials."""
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4))


def base(evidence_id: str) -> str:
    """An evidence id without its version suffix."""
    return evidence_id.split("@", 1)[0]


def registered_sha() -> str | None:
    """The case-file SHA-256 written in eval/PREREGISTRATION.md."""
    match = re.search(r"SHA-256 of cases_v1\.json: `([0-9a-f]{64})`", PREREG.read_text(encoding="utf-8"))
    return match.group(1) if match else None


def load_cases(tuning: bool) -> tuple[list[dict[str, Any]], str, str]:
    """The cases to run, the case-set name and the SHA-256 of the file they came from."""
    path = TUNING if tuning else CASES
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    data = json.loads(raw)
    if not tuning:
        return data["cases"], data["version"], digest
    cases = [
        {
            "id": c["id"],
            "language": c["language"],
            "stratum": "tuning",
            "unit": c["unit"],
            "source": "document" if c["gold"].startswith("DOC-") else "card",
            "question": c["question"],
            "gold": {"rule": "id", "id": c["gold"]},
        }
        for c in data["cases"]
        if c.get("gold")
    ]
    return cases, data["version"] + " (gold items only)", digest


def run_probe(compose: str, cases: list[dict[str, Any]]) -> dict[str, Any]:
    """Send the probe and the cases to the worker container; return its JSON output."""
    words = shlex.split(compose)
    env = dict(os.environ)
    while words and re.match(r"^[A-Z_][A-Z0-9_]*=", words[0]):  # leading VAR=value, as in the Makefile's COMPOSE
        key, value = words.pop(0).split("=", 1)
        env[key] = value
    payload = json.dumps({"cases": cases}, ensure_ascii=False)
    script = f"PAYLOAD_JSON = {payload!r}\n" + (HERE / "retrieval_probe.py").read_text(encoding="utf-8")
    proc = subprocess.run(
        [*words, "exec", "-T", "worker", "python", "-"],
        input=script,
        capture_output=True,
        text=True,
        env=env,
        cwd=ROOT,
        check=False,
    )
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr[-4000:])
        raise SystemExit(f"the probe failed in the worker container (exit {proc.returncode})")
    return json.loads(proc.stdout)


def score(rows: list[dict[str, Any]], method: str) -> dict[str, Any]:
    """Recall@5, its Wilson interval and MRR@5 for one method over some cases."""
    hits, rr = 0, 0.0
    for row in rows:
        ranked = [base(e) for e in row[method]]
        if row["gold"] in ranked:
            hits += 1
            rr += 1.0 / (ranked.index(row["gold"]) + 1)
    n = len(rows)
    return {
        "n": n,
        "hits": hits,
        "recall_at_5": round(hits / n, 4) if n else None,
        "ci95": wilson(hits, n),
        "mrr_at_5": round(rr / n, 4) if n else None,
    }


def summarise(cases: list[dict[str, Any]], probe: dict[str, Any]) -> dict[str, Any]:
    """Scores per language, stratum, source and method; primary = current + document strata."""
    meta = {c["id"]: c for c in cases}
    rows = [{**row, **{k: meta[row["id"]][k] for k in ("language", "stratum", "source", "unit")}} for row in probe["cases"]]
    out: dict[str, Any] = {
        "unresolved_gold": [r["id"] for r in rows if not r["gold"]],
        "degraded": sum(r["r2_degraded"] for r in rows),
    }
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        for key in (
            f"{row['language']}/all",
            f"{row['language']}/{row['stratum']}",
            f"{row['language']}/{row['stratum']}/{row['source']}",
        ):
            groups.setdefault(key, []).append(row)
        if row["stratum"] in ("current", "document"):
            groups.setdefault(f"{row['language']}/primary", []).append(row)
    out["groups"] = {key: {m: score(group, m) for m in METHODS} for key, group in sorted(groups.items())}
    pairs: dict[int, dict[str, bool]] = {}
    for row in rows:
        if "pair" in meta[row["id"]]:
            pairs.setdefault(meta[row["id"]]["pair"], {})[row["language"]] = row["gold"] in [base(e) for e in row["r2"]]
    both = [p for p in pairs.values() if len(p) == 2]
    out["pairs_r2"] = {
        "both_hit": sum(p["en"] and p["ar"] for p in both),
        "en_only": sum(p["en"] and not p["ar"] for p in both),
        "ar_only": sum(p["ar"] and not p["en"] for p in both),
        "both_miss": sum(not p["en"] and not p["ar"] for p in both),
    }
    out["r2_latency_ms"] = {
        "p50": sorted(r["r2_ms"] for r in rows)[len(rows) // 2],
        "max": max(r["r2_ms"] for r in rows),
    }
    out["rows"] = rows
    return out


def criteria(summary: dict[str, Any]) -> dict[str, Any]:
    """HO-1 to HO-3 on the primary stratum, per language (eval/PREREGISTRATION.md)."""
    result: dict[str, Any] = {}
    for lang in ("en", "ar"):
        g = summary["groups"][f"{lang}/primary"]
        r2 = g["r2"]["recall_at_5"]
        best_baseline = max(g[m]["recall_at_5"] for m in METHODS if m != "r2")
        result[lang] = {
            "HO-1": {"criterion": f"r2 recall@5 >= {HO1_MIN:.2f}", "value": r2, "pass": r2 >= HO1_MIN},
            "HO-2": {
                "criterion": f"r2 recall@5 >= tuned {TUNED[lang]:.3f} - {HO2_MAX_DROP:.2f}",
                "value": r2,
                "pass": r2 >= round(TUNED[lang] - HO2_MAX_DROP, 3),
            },
            "HO-3": {
                "criterion": "r2 recall@5 >= best single-leg baseline",
                "value": r2,
                "baseline": best_baseline,
                "pass": r2 >= best_baseline,
            },
        }
    return result


def pct(v: float | None) -> str:
    return "-" if v is None else f"{v:.1%}"


def markdown(report: dict[str, Any]) -> str:
    s = report["summary"]
    lines = [
        f"# Held-out retrieval test: {report['case_set']} with {report['embedder']}",
        "",
        f"Run at {report['run_at']} on commit `{report['commit'][:12]}`{' (uncommitted changes)' if report['dirty'] else ''}; "
        f"policy {report['policy']}, top {report['top_k']}; snapshot {report['snapshot']}; "
        f"case file SHA-256 `{report['cases_sha256'][:16]}...`; {report['n_cases']} cases.",
        "",
    ]
    if report.get("rerun"):
        lines += ["> **Rerun.** An earlier result for this embedder existed and was replaced with --force-rerun.", ""]
    lines += [
        "Recall@5 is the share of cases whose gold evidence is among the five items r2 gives the model; brackets are",
        "Wilson 95 % intervals. Baselines use r2's own legs and filters alone.",
        "",
        "| Group | n | r2 | recency only | full text only | vectors only | r2 MRR@5 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    order = sorted(s["groups"], key=lambda k: (k.split("/")[0] != "en", k.count("/"), k))
    for key in order:
        g = s["groups"][key]
        cells = [
            f"{pct(g[m]['recall_at_5'])} [{g[m]['ci95'][0]:.0%}-{g[m]['ci95'][1]:.0%}]"
            if m == "r2"
            else pct(g[m]["recall_at_5"])
            for m in METHODS
        ]
        lines.append(f"| {key} | {g['r2']['n']} | {' | '.join(cells)} | {g['r2']['mrr_at_5']:.3f} |")
    if report.get("criteria"):
        lines += [
            "",
            "## Pre-registered criteria (primary stratum: current-state and document questions)",
            "",
            "| Language | Criterion | Value | Result |",
            "| --- | --- | --- | --- |",
        ]
        for lang, crit in report["criteria"].items():
            for cid, c in crit.items():
                extra = f" (best baseline {pct(c['baseline'])})" if "baseline" in c else ""
                verdict = "pass" if c["pass"] else "**fail**"
                lines.append(f"| {lang.upper()} | {cid}: {c['criterion']} | {pct(c['value'])}{extra} | {verdict} |")
    p = s["pairs_r2"]
    lines += [
        "",
        f"English-Arabic pairs (r2): both found {p['both_hit']}, English only {p['en_only']}, Arabic only {p['ar_only']}, "
        f"neither {p['both_miss']}. Degraded retrievals: {s['degraded']}. Unresolved gold ids: {len(s['unresolved_gold'])}. "
        f"r2 retrieval time per case: median {s['r2_latency_ms']['p50']} ms, max {s['r2_latency_ms']['max']} ms.",
        "",
        "## Misses (r2)",
        "",
        "| Case | Stratum | Gold | r2 top five |",
        "| --- | --- | --- | --- |",
    ]
    for row in s["rows"]:
        if row["gold"] not in [base(e) for e in row["r2"]]:
            lines.append(f"| {row['id']} | {row['stratum']} | {row['gold']} | {', '.join(base(e) for e in row['r2'])} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tuning", action="store_true", help="run the tuning set's gold items instead (harness check)")
    parser.add_argument("--compose", default="docker compose", help="the compose command, e.g. with --env-file flags")
    parser.add_argument("--force-rerun", action="store_true", help="replace an earlier result for the same embedder")
    parser.add_argument("--results-dir", type=Path, default=RESULTS, help="where to write (default eval/results/heldout)")
    args = parser.parse_args()
    results = args.results_dir

    cases, case_set, digest = load_cases(args.tuning)
    if not args.tuning:
        expected = registered_sha()
        if digest != expected:
            raise SystemExit(
                f"cases_v1.json has SHA-256 {digest}, but eval/PREREGISTRATION.md registers {expected}: not running"
            )
    probe = run_probe(args.compose, cases)
    label = re.sub(r"[^a-z0-9]+", "-", probe["embedder"].lower().replace("(mock)", "")).strip("-")
    stem = f"{'tuning' if args.tuning else 'retrieval'}-{label}"
    results.mkdir(parents=True, exist_ok=True)
    rerun = (results / f"{stem}.json").exists()
    if rerun and not args.tuning and not args.force_rerun:
        raise SystemExit(
            f"{results / stem}.json exists: the held-out test runs once per embedder (--force-rerun to replace it)"
        )

    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=ROOT, check=False).stdout.strip()
    dirty = bool(
        subprocess.run(
            ["git", "status", "--porcelain", "--", "backend", "eval/heldout"],
            capture_output=True,
            text=True,
            cwd=ROOT,
            check=False,
        ).stdout.strip()
    )
    summary = summarise(cases, probe)
    report: dict[str, Any] = {
        "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "case_set": case_set,
        "cases_sha256": digest,
        "n_cases": len(cases),
        "commit": commit,
        "dirty": dirty,
        "host": f"{platform.system()} {platform.release()} {platform.machine()}",
        "embedder": probe["embedder"],
        "policy": probe["policy"],
        "top_k": probe["top_k"],
        "snapshot": probe["snapshot"],
        "index_version": probe["index_version"],
        "rerun": rerun and not args.tuning,
        "summary": summary,
        "criteria": None if args.tuning else criteria(summary),
    }
    (results / f"{stem}.json").write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (results / f"{stem}.md").write_text(markdown(report), encoding="utf-8")
    print(markdown(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
