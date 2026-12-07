#!/usr/bin/env python3
"""Summarise a validation run: tests run, passed, failed and skipped per suite, and coverage, from the raw files.

Reads the JUnit XML and coverage files that `make validate` and `make validate-stack` write to
eval/results/validation/, and prints a Markdown table (and writes test-summary.json next to them). Nothing is
counted by hand: every figure comes from a raw file that is committed with it.

    python3 scripts/test_summary.py eval/results/validation > eval/results/validation/test-summary.md
"""

from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

# JUnit file, suite label, and how to split it by test-case class name (prefix -> label)
SUITES = [
    ("junit-backend.xml", "Backend", {"tests.unit": "Backend unit", "tests.integration": "Backend integration"}),
    ("junit-forecast.xml", "Forecast service", {}),
    ("junit-web.xml", "Web app (Vitest)", {}),
    ("junit-e2e.xml", "End to end (Playwright, through TLS)", {}),
    ("junit-smoke.xml", "Smoke (deployed stack)", {}),
]


def cases(path: Path) -> list[dict[str, object]]:
    """Every test case in a JUnit file with its outcome and time."""
    out = []
    for case in ET.parse(path).getroot().iter("testcase"):
        outcome = "passed"
        for child in case:
            if child.tag in ("failure", "error"):
                outcome = "failed"
            elif child.tag == "skipped" and outcome == "passed":
                outcome = "skipped"
        out.append(
            {
                "classname": case.get("classname") or case.get("file") or "",
                "name": case.get("name"),
                "outcome": outcome,
                "time": float(case.get("time") or 0),
            }
        )
    return out


def tally(rows: list[dict[str, object]]) -> dict[str, object]:
    """Run, passed, failed, skipped and total seconds."""
    return {
        "run": sum(1 for r in rows if r["outcome"] != "skipped"),
        "passed": sum(1 for r in rows if r["outcome"] == "passed"),
        "failed": sum(1 for r in rows if r["outcome"] == "failed"),
        "skipped": sum(1 for r in rows if r["outcome"] == "skipped"),
        "seconds": round(sum(float(r["time"]) for r in rows), 1),  # type: ignore[arg-type]
        "failures": [f"{r['classname']}::{r['name']}" for r in rows if r["outcome"] == "failed"],
    }


def python_coverage(path: Path) -> str | None:
    if not path.exists():
        return None
    t = json.loads(path.read_text())["totals"]
    lines = 100 * t["covered_lines"] / t["num_statements"] if t["num_statements"] else 0
    branches = 100 * t["covered_branches"] / t["num_branches"] if t.get("num_branches") else 0
    return f"{t['percent_covered']:.1f}% lines and branches ({lines:.1f}% lines, {branches:.1f}% branches)"


def web_coverage(path: Path) -> str | None:
    if not path.exists():
        return None
    t = json.loads(path.read_text())["total"]
    return f"{t['lines']['pct']:.1f}% lines, {t['statements']['pct']:.1f}% statements, {t['branches']['pct']:.1f}% branches"


def main(folder: Path) -> int:
    rows: list[tuple[str, dict[str, object], str]] = []
    coverage = {
        "Backend": python_coverage(folder / "coverage-backend.json"),
        "Forecast service": python_coverage(folder / "coverage-forecast.json"),
        "Web app (Vitest)": web_coverage(folder / "coverage-web" / "coverage-summary.json"),
    }
    for filename, label, split in SUITES:
        path = folder / filename
        if not path.exists():
            continue
        found = cases(path)
        if split:
            for prefix, sub in split.items():
                rows.append((sub, tally([c for c in found if str(c["classname"]).startswith(prefix)]), filename))
        else:
            rows.append((label, tally(found), filename))
    total = {k: sum(int(r[1][k]) for r in rows) for k in ("run", "passed", "failed", "skipped")}  # type: ignore[call-overload]
    lines = [
        "| Suite | Run | Passed | Failed | Skipped | Seconds | Raw file |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    lines += [
        f"| {label} | {t['run']} | {t['passed']} | {t['failed']} | {t['skipped']} | {t['seconds']} | `{f}` |"
        for label, t, f in rows
    ]
    lines.append(f"| **Total** | **{total['run']}** | **{total['passed']}** | **{total['failed']}** | {total['skipped']} | | |")
    lines += ["", "| Coverage | Result | Raw file |", "| --- | --- | --- |"]
    files = {
        "Backend": "coverage-backend.json, coverage-backend.xml",
        "Forecast service": "coverage-forecast.json, coverage-forecast.xml",
        "Web app (Vitest)": "coverage-web/coverage-summary.json, coverage-web/cobertura-coverage.xml",
    }
    lines += [f"| {k} | {v} | `{files[k]}` |" for k, v in coverage.items() if v]
    failures = [f for _, t, _ in rows for f in t["failures"]]  # type: ignore[attr-defined]
    lines += ["", "Failed tests: " + (", ".join(failures) if failures else "none.")]
    skipped = [(label, t["skipped"]) for label, t, _ in rows if t["skipped"]]
    if skipped:
        lines.append("Skipped: " + ", ".join(f"{label} {n}" for label, n in skipped) + ".")
    print("\n".join(lines))
    (folder / "test-summary.json").write_text(
        json.dumps(
            {"suites": [{"suite": label, **t, "file": f} for label, t, f in rows], "total": total, "coverage": coverage},
            indent=1,
        )
        + "\n"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1] if len(sys.argv) > 1 else "eval/results/validation")))
