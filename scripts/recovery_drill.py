#!/usr/bin/env python3
"""Recovery drill on the running stack: inject three failures and time how the system behaves and recovers.

Criteria RC-1 to RC-3 were fixed in eval/PREREGISTRATION.md (section 4) before this script first ran.

* RC-1 worker crash during a job: the worker process is killed (SIGKILL from the host, as a crash would end it, so
  Docker's restart policy applies). The worker must be healthy again within 60 s, the interrupted job must reach a
  visible final state within 120 s (the stale-job reaper), and the next job must succeed.
* RC-2 database unavailable for 20 s (`docker compose stop db`, then `start`): while it is down the API must answer
  within 6 s (its pool waits 5 s for a connection) with 503 problem documents, never 500 or a hang; within 30 s of
  the database returning, readiness, sign-in, a forecast and a job must work again without restarting anything else.
* RC-3 forecast service down: a forecast read on a cache miss must be answered within 3 s with the labelled
  seasonal-naive fallback; after the service returns, the next miss must come from the service again.

The host-level kill needs a Linux Docker host (on Docker Desktop or Colima the container runs inside a VM).

    backend/.venv/bin/python scripts/recovery_drill.py --base-url https://localhost:8443 \
        --compose "docker compose --env-file .env.offline" --out eval/results/validation/recovery-drill
"""

from __future__ import annotations

import argparse
import json
import shlex
import ssl
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
LOG: list[str] = []
T0 = time.monotonic()


def secs(value: float | None) -> str:
    return "never" if value is None else f"{value:.1f}"


def log(message: str) -> None:
    line = f"{time.monotonic() - T0:7.1f}s  {message}"
    LOG.append(line)
    print(line, flush=True)


def sh(cmd: list[str]) -> str:
    return subprocess.run(cmd, capture_output=True, text=True, check=False, cwd=ROOT).stdout.strip()


class Api:
    """A signed-in session (CSRF token kept) with short timeouts, so a hang shows up as a failure."""

    def __init__(self, base: str, verify: ssl.SSLContext | bool, user: str, password: str, compose: list[str]) -> None:
        self.http = httpx.Client(base_url=f"{base}/api/v1", verify=verify, timeout=10)
        self.base, self.verify, self.user, self.password, self.compose = base, verify, user, password, compose
        self.csrf = ""
        self.login()

    def login(self) -> int:
        res = self.http.post("/auth/login", json={"username": self.user, "password": self.password})
        if res.status_code == 200:
            self.csrf = res.json()["csrf_token"]
        return res.status_code

    def ask(self, unit: str, question: str) -> str:
        res = self.http.post(
            "/assistant/jobs",
            json={"unit_id": unit, "language": "en", "question": question, "horizon_months": 6},
            headers={"X-CSRF-Token": self.csrf, "Idempotency-Key": f"drill-{time.time_ns()}"},
        )
        res.raise_for_status()
        return str(res.json()["job_id"])

    def job(self, job_id: str) -> dict[str, Any]:
        return dict(self.http.get(f"/assistant/jobs/{job_id}").json())

    def wait_job(self, job_id: str, limit_s: float) -> tuple[dict[str, Any], float]:
        start = time.monotonic()
        while time.monotonic() - start < limit_s:
            job = self.job(job_id)
            if job["status"] not in ("queued", "running"):
                return job, time.monotonic() - start
            time.sleep(0.5)
        return self.job(job_id), time.monotonic() - start

    def ready(self) -> tuple[int, float]:
        """The API's own readiness (/health/ready), asked inside the api container as Docker's health check does:
        the edge does not publish health endpoints, so the same path through the edge is the web app (always 200)."""
        start = time.monotonic()
        # The call is timed inside the container, so docker exec's own start-up is not counted.
        probe = (
            "import time, urllib.request, urllib.error\n"
            "t = time.perf_counter()\n"
            "try:\n    code = urllib.request.urlopen('http://127.0.0.1:8000/health/ready', timeout=10).status\n"
            "except urllib.error.HTTPError as e:\n    code = e.code\n"
            "print(code, round(time.perf_counter() - t, 3))\n"
        )
        out = subprocess.run(
            [*self.compose, "exec", "-T", "api", "python", "-c", probe], capture_output=True, text=True, check=False
        ).stdout.split()
        if len(out) == 2 and out[0].isdigit():
            return int(out[0]), float(out[1])
        return 0, time.monotonic() - start


def container_state(name: str) -> str:
    return sh(["docker", "inspect", "-f", "{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}}", name])


def wait_healthy(name: str, limit_s: float) -> float | None:
    start = time.monotonic()
    while time.monotonic() - start < limit_s:
        if container_state(name) == "running healthy":
            return time.monotonic() - start
        time.sleep(1)
    return None


def expire_forecast_cache(compose: list[str], unit: str) -> None:
    sql = f"UPDATE forecast_run SET expires_at = now() - interval '1 second' WHERE unit_id = '{unit}'"
    subprocess.run([*compose, "exec", "-T", "db", "psql", "-U", "postgres", "-d", "rfa", "-qc", sql], check=True, cwd=ROOT)


def rc1_worker_crash(api: Api) -> dict[str, Any]:
    log("RC-1: submit a job, kill the worker process while the job runs")
    job_id = api.ask("U01", "What is the readiness forecast for the recovery drill?")
    for _ in range(100):
        if api.job(job_id)["status"] == "running":
            break
        time.sleep(0.1)
    pid = sh(["docker", "inspect", "-f", "{{.State.Pid}}", "rfa-worker-1"])
    status_at_kill = api.job(job_id)["status"]
    subprocess.run(["kill", "-9", pid], check=True)
    log(f"  killed worker pid {pid} while the job was '{status_at_kill}'")
    healthy_after = wait_healthy("rfa-worker-1", 120)
    restarts = sh(["docker", "inspect", "-f", "{{.RestartCount}}", "rfa-worker-1"])
    log(f"  worker healthy again after {secs(healthy_after)} s (restart count {restarts})")
    job, waited = api.wait_job(job_id, 180)
    log(f"  interrupted job final state: {job['status']} / {job.get('error_code')} ({round(waited, 1)} s after the restart)")
    next_id = api.ask("U01", "What is the current readiness of the unit?")
    nxt, took = api.wait_job(next_id, 90)
    log(f"  next job: {nxt['status']} in {round(took, 1)} s")
    ok = (
        healthy_after is not None
        and healthy_after <= 60
        and job["status"] == "failed"
        and job.get("error_code") == "worker_interrupted"
        and waited <= 120
        and nxt["status"] == "succeeded"
    )
    return {
        "id": "RC-1",
        "failure": "worker process killed during a job",
        "worker_healthy_s": None if healthy_after is None else round(healthy_after, 1),
        "interrupted_job": f"{job['status']} ({job.get('error_code')})",
        "interrupted_job_final_s": round(waited, 1),
        "next_job": nxt["status"],
        "pass": ok,
    }


def rc2_database_outage(api: Api, compose: list[str]) -> dict[str, Any]:
    log("RC-2: stop the database for 20 s")
    subprocess.run([*compose, "stop", "db"], check=True, cwd=ROOT, capture_output=True)
    stopped = time.monotonic()
    during = []
    while time.monotonic() - stopped < 20:
        t = time.monotonic()
        try:
            code: int | str = api.http.get("/units").status_code
        except httpx.HTTPError as exc:
            code = f"error {type(exc).__name__}"
        units_s = time.monotonic() - t
        ready, ready_s = api.ready()
        during.append({"units": code, "units_s": round(units_s, 2), "ready": ready, "ready_s": round(ready_s, 2)})
        time.sleep(2)
    units = sorted({str(d["units"]) for d in during})
    ready = sorted({str(d["ready"]) for d in during})
    slowest = max(max(d["units_s"], d["ready_s"]) for d in during)
    log(f"  during the outage ({len(during)} samples): /units {units}, /health/ready {ready}, slowest single call {slowest} s")
    subprocess.run([*compose, "start", "db"], check=True, cwd=ROOT, capture_output=True)
    back = time.monotonic()
    recovered = None
    while time.monotonic() - back < 90:
        if api.ready()[0] == 200 and api.login() == 200 and api.http.get("/units/U01/forecast?horizon=6").status_code == 200:
            recovered = time.monotonic() - back
            break
        time.sleep(1)
    log(f"  readiness, sign-in and a forecast work again {secs(recovered)} s after the database restarted")
    job, took = api.wait_job(api.ask("U01", "What is the readiness forecast after the database outage?"), 90)
    log(f"  job after the outage: {job['status']} in {round(took, 1)} s")
    fast = all(d["units_s"] < 6 and d["ready_s"] < 6 for d in during)
    only_503 = all(d["units"] == 503 and d["ready"] == 503 for d in during)
    return {
        "id": "RC-2",
        "failure": "database stopped for 20 s",
        "during_outage": sorted({f"/units {d['units']}, /health/ready {d['ready']}" for d in during}),
        "slowest_call_during_outage_s": slowest,
        "samples": during,
        "recovered_s": None if recovered is None else round(recovered, 1),
        "job_after": job["status"],
        "pass": fast and only_503 and recovered is not None and recovered <= 30 and job["status"] == "succeeded",
    }


def rc3_forecast_outage(api: Api, compose: list[str]) -> dict[str, Any]:
    log("RC-3: stop the forecast service; read a forecast on a cache miss")
    subprocess.run([*compose, "stop", "forecast"], check=True, cwd=ROOT, capture_output=True)
    expire_forecast_cache(compose, "U02")
    t = time.monotonic()
    res = api.http.get("/units/U02/forecast?horizon=6")
    took = time.monotonic() - t
    body = res.json() if res.status_code == 200 else {}
    log(f"  service down: HTTP {res.status_code} in {took:.2f} s, fallback={body.get('fallback')}, cache={body.get('cache')}")
    subprocess.run([*compose, "start", "forecast"], check=True, cwd=ROOT, capture_output=True)
    wait_healthy("rfa-forecast-1", 120)
    expire_forecast_cache(compose, "U02")
    t2 = time.monotonic()
    res2 = api.http.get("/units/U02/forecast?horizon=6")
    took2 = time.monotonic() - t2
    body2 = res2.json() if res2.status_code == 200 else {}
    log(
        f"  service back: HTTP {res2.status_code} in {took2:.2f} s, fallback={body2.get('fallback')}, "
        f"cache={body2.get('cache')}"
    )
    return {
        "id": "RC-3",
        "failure": "forecast service stopped",
        "while_down": f"HTTP {res.status_code}, fallback {body.get('fallback')}, {round(took, 2)} s",
        "after_restart": f"HTTP {res2.status_code}, fallback {body2.get('fallback')}, {round(took2, 2)} s",
        "pass": res.status_code == 200
        and body.get("fallback") is True
        and took < 3
        and res2.status_code == 200
        and body2.get("fallback") is False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", default="https://localhost:8443")
    parser.add_argument("--accounts", default=str(ROOT / "secrets" / "demo-accounts.txt"))
    parser.add_argument("--ca", default=str(ROOT / "secrets" / "certs" / "tls.crt"))
    parser.add_argument("--compose", default="docker compose")
    parser.add_argument("--out", type=Path, default=ROOT / "eval" / "results" / "validation" / "recovery-drill")
    args = parser.parse_args()
    compose = shlex.split(args.compose)
    verify = ssl.create_default_context(cafile=args.ca)
    acc = {p[0]: p[2] for p in (line.split() for line in Path(args.accounts).read_text().splitlines()) if len(p) >= 3}
    api = Api(args.base_url.rstrip("/"), verify, "analyst.a", acc["analyst.a"], compose)
    results = [rc1_worker_crash(api), rc2_database_outage(api, compose), rc3_forecast_outage(api, compose)]
    report = {
        "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "base_url": args.base_url,
        "results": results,
        "log": LOG,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.with_suffix(".json").write_text(json.dumps(report, indent=1) + "\n")
    lines = [
        f"# Recovery drill ({report['run_at']}, {args.base_url})",
        "",
        "| Criterion | Failure injected | Observed | Result |",
        "| --- | --- | --- | --- |",
    ]
    for r in results:
        observed = "; ".join(
            f"{k.replace('_', ' ')}: {v}" for k, v in r.items() if k not in ("id", "failure", "pass", "samples")
        )
        lines.append(f"| {r['id']} | {r['failure']} | {observed} | {'pass' if r['pass'] else '**fail**'} |")
    lines += ["", "```", *LOG, "```"]
    args.out.with_suffix(".md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines[:7]))
    return 0 if all(r["pass"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
