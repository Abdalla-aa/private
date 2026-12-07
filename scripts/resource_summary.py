#!/usr/bin/env python3
"""Summarise container CPU and memory samples taken with `docker stats` during a load test.

Input: a CSV written by scripts/validate.sh (epoch seconds, container, CPU %, "used / limit", memory %), one row per
container every 5 s. Output: a Markdown table per container (samples, mean and peak CPU, mean and peak memory
against its limit) and the stack's total at the busiest sample.

    python3 scripts/resource_summary.py eval/results/validation/resources.csv > eval/results/validation/resources.md
"""

from __future__ import annotations

import csv
import statistics
import sys
from collections import defaultdict
from pathlib import Path

UNITS = {"B": 1, "KiB": 1024, "MiB": 1024**2, "GiB": 1024**3, "kB": 1000, "MB": 1000**2, "GB": 1000**3}


def to_bytes(text: str) -> float:
    text = text.strip()
    for unit in sorted(UNITS, key=len, reverse=True):
        if text.endswith(unit):
            return float(text[: -len(unit)]) * UNITS[unit]
    return float(text)


def main(path: Path) -> int:
    rows: dict[str, list[tuple[float, float, float, float]]] = defaultdict(list)  # time, cpu %, used, limit
    for ts, name, cpu, mem, _ in csv.reader(path.open()):
        used, limit = (to_bytes(part) for part in mem.split("/"))
        rows[name.removeprefix("rfa-").removesuffix("-1")].append((float(ts), float(cpu.rstrip("%")), used, limit))
    if not rows:
        print("no samples")
        return 1
    span = max(r[0] for v in rows.values() for r in v) - min(r[0] for v in rows.values() for r in v)
    print(f"Samples every 5 s over {span / 60:.1f} min of the load test (`docker stats`); CPU 100% = one core.\n")
    print("| Container | Samples | CPU mean | CPU peak | Memory mean | Memory peak | Limit | Peak / limit |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for name in sorted(rows):
        v = rows[name]
        cpu = [r[1] for r in v]
        mem = [r[2] for r in v]
        limit = v[0][3]
        print(
            f"| {name} | {len(v)} | {statistics.mean(cpu):.0f}% | {max(cpu):.0f}% | {statistics.mean(mem) / 2**20:.0f} MiB "
            f"| {max(mem) / 2**20:.0f} MiB | {limit / 2**30:.1f} GiB | {max(mem) / limit:.0%} |"
        )
    by_time: dict[int, list[tuple[float, float]]] = defaultdict(list)
    for v in rows.values():
        for ts, cpu_pct, used, _ in v:
            by_time[round(ts / 5)].append((cpu_pct, used))
    busiest = max(by_time.values(), key=lambda s: sum(c for c, _ in s))
    print(
        f"\nBusiest sample: {sum(c for c, _ in busiest):.0f}% CPU in total (of the machine's cores) and "
        f"{sum(m for _, m in busiest) / 2**30:.2f} GiB of memory across the stack."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
