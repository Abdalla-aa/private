#!/usr/bin/env python3
"""Model-side latency from an Ollama server log: one [GIN] line per request, with the time Ollama spent on it.

The assistant evaluation times whole jobs (queue, retrieval, forecast, prompt, generation, checks). This script
reads the other side: how long Ollama itself took per /api/chat (generation) and /api/embed (question and card
embeddings) request, so model time and pipeline time can be told apart.

    python eval/ollama_latency.py eval/results/mac/2026-12-07-run2/ollama-server.log.gz --since 23:51:40 --until 23:55:00
"""

from __future__ import annotations

import argparse
import gzip
import re
import sys
from pathlib import Path

GIN = re.compile(r'\[GIN\] \S+ - (\S+) \| (\d{3}) \|\s+([\d.]+)(µs|ms|s)\s*\|[^|]*\|\s+(\w+)\s+"([^"]+)"')
UNIT = {"µs": 1e-6, "ms": 1e-3, "s": 1.0}


def quantile(values: list[float], q: float) -> float:
    """Linear-interpolated quantile of a non-empty list."""
    s = sorted(values)
    k = (len(s) - 1) * q
    lo = int(k)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("log", help="ollama server log (plain or .gz)")
    parser.add_argument("--since", default="00:00:00", help="first local time to count (HH:MM:SS)")
    parser.add_argument("--until", default="23:59:59", help="last local time to count (HH:MM:SS)")
    args = parser.parse_args()
    path = Path(args.log)
    opener = gzip.open if path.suffix == ".gz" else open
    seconds: dict[str, list[float]] = {"/api/chat": [], "/api/embed": []}
    errors = 0
    with opener(path, "rt", encoding="utf-8", errors="replace") as f:
        for line in f:
            m = GIN.search(line)
            if not m:
                continue
            clock, status, value, unit, _method, route = m.groups()
            if route not in seconds or not (args.since <= clock <= args.until):
                continue
            seconds[route].append(float(value) * UNIT[unit])
            errors += int(status != "200")
    print(f"Ollama requests between {args.since} and {args.until} (local time), {path.name}")
    print()
    print("| Request | Count | p50 s | p95 s | max s |")
    print("| --- | --- | --- | --- | --- |")
    for route, values in seconds.items():
        if values:
            print(
                f"| {route} | {len(values)} | {quantile(values, 0.5):.2f} | {quantile(values, 0.95):.2f} | {max(values):.2f} |"
            )
    print()
    print(f"Responses other than 200: {errors}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
