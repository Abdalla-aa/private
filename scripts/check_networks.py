#!/usr/bin/env python3
"""Fail if any container joins a network the architecture does not list (F.3, NFR-11).

    python scripts/check_networks.py            # runs `docker compose ... config --format json` with every profile
    python scripts/check_networks.py config.json

The `tools` one-off container (CLI for seeding, accounts and restores) is an addition to the F.3 table: it joins
the networks its commands need and is not running in normal operation.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

EXPECTED: dict[str, set[str]] = {
    "edge_public": {"edge"},
    "edge_api": {"edge", "api"},
    "data_net": {"api", "worker", "scheduler", "migrate", "db", "postgres-exporter", "tools"},
    "ai_net": {"api", "worker", "scheduler", "forecast", "tools"},
    "llm_net": {"worker", "scheduler", "llm", "tools"},
    "probe_net": {"scheduler", "edge", "tools"},
    "stub_net": {"edge", "nginx-exporter"},
    "scrape_api": {"prometheus", "api"},
    "scrape_worker": {"prometheus", "worker"},
    "scrape_scheduler": {"prometheus", "scheduler"},
    "scrape_forecast": {"prometheus", "forecast"},
    "scrape_pgexp": {"prometheus", "postgres-exporter"},
    "scrape_nginx": {"prometheus", "nginx-exporter"},
    "scrape_node": {"prometheus", "node-exporter"},
    "alert_net": {"prometheus", "alertmanager"},
    "alert_egress": {"alertmanager"},
    "mon_ui": {"prometheus"},
}
EXTERNAL = {"edge_public", "alert_egress", "mon_ui"}  # the only networks allowed to be non-internal


def load(argv: list[str]) -> dict:
    if len(argv) > 1:
        return json.loads(Path(argv[1]).read_text())
    cmd = ["docker", "compose"]
    for profile in ("gpu", "monitoring", "tools"):
        cmd += ["--profile", profile]
    out = subprocess.run([*cmd, "config", "--format", "json"], check=True, capture_output=True, text=True).stdout
    return json.loads(out)


def main(argv: list[str]) -> int:
    config = load(argv)
    actual: dict[str, set[str]] = {}
    for service, spec in config["services"].items():
        for network in spec.get("networks") or {}:
            actual.setdefault(network, set()).add(service)
    problems = []
    for network, members in sorted(actual.items()):
        allowed = EXPECTED.get(network)
        if allowed is None:
            problems.append(f"network {network!r} is not in the architecture ({sorted(members)})")
        elif members - allowed:
            problems.append(f"{network}: unexpected members {sorted(members - allowed)}")
    for network, spec in config.get("networks", {}).items():
        internal = bool(spec.get("internal"))
        if network in EXTERNAL and internal:
            problems.append(f"{network} must not be internal")
        if network not in EXTERNAL and not internal:
            problems.append(f"{network} must be internal (no route outside the host)")
    if problems:
        print("network check failed:\n  " + "\n  ".join(problems))
        return 1
    print(f"network check passed: {len(actual)} networks, {len(config['services'])} services")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
