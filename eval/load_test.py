#!/usr/bin/env python3
"""NFR-01 load test through the edge (architecture G.2 / NFR-01d), asyncio + httpx.

Scenario 1, mixed: 20 clients (14 dashboard, 4 forecast, 2 brief) until at least --duration seconds have passed
AND at least --min-jobs brief jobs have finished. Scenario 2, brief burst: 6 brief users on separate accounts submit
back-to-back for --burst-duration seconds, so jobs wait and some are refused by admission control.

Measured: p50/p95/p99 latency per request class (sign-in, dashboard, job status, submit acknowledgement, forecast
by cache outcome), job end-to-end time (submit to finished, including queue wait), admission refusals, and the
technical failure rate. A refusal by admission control (503 assistant_busy, 429 user_job_limit) is the designed
behaviour, not a technical failure; 5xx, timeouts, network errors and failed jobs are.

Targets: conventional p95 < 2 s, forecast p95 < 3 s, job end-to-end p95 < 30 s, technical failures < 2%.

    python eval/load_test.py --base-url https://localhost:8443 --accounts secrets/demo-accounts.txt \
        --ca secrets/certs/tls.crt [--duration 600 --min-jobs 100 --burst-duration 180]

Accounts: the script creates its own load-test analysts through the admin API (random passwords, changed at first
sign-in as the policy requires) and deactivates them at the end.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import platform
import random
import secrets
import ssl
import statistics
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "eval" / "results"
QUESTIONS = {
    "en": [
        "What is the readiness forecast for the next 6 months and is it below the threshold?",
        "Summarise the maintenance backlog and its effect on readiness.",
        "How is budget execution trending for this unit?",
        "Is staffing against authorised posts a risk for the next quarter?",
    ],
    "ar": ["ما توقع الجاهزية للأشهر الستة القادمة؟", "لخّص تراكم أعمال الصيانة وأثره على الجاهزية."],
}
UNITS_WIDE = [f"U{n:02d}" for n in range(1, 26)]


@dataclass
class Recorder:
    latencies: dict[str, list[float]] = field(default_factory=lambda: defaultdict(list))
    counts: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    jobs_e2e: list[float] = field(default_factory=list)
    job_outcomes: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    errors: list[str] = field(default_factory=list)

    def ok(self, cls: str, seconds: float) -> None:
        self.latencies[cls].append(seconds)
        self.counts["requests"] += 1

    def fail(self, cls: str, detail: str) -> None:
        self.counts["requests"] += 1
        self.counts["technical_failures"] += 1
        if len(self.errors) < 50:
            self.errors.append(f"{cls}: {detail}")

    def refused(self, code: str) -> None:  # the request itself was already counted by Client.call
        self.counts[f"refused_{code}"] += 1

    def summary(self) -> dict[str, Any]:
        def pct(values: list[float], q: float) -> float:
            if not values:
                return float("nan")
            ordered = sorted(values)
            return ordered[min(len(ordered) - 1, max(0, round(q * (len(ordered) - 1))))]

        classes = {
            cls: {
                "n": len(v),
                "p50_ms": round(pct(v, 0.50) * 1000),
                "p95_ms": round(pct(v, 0.95) * 1000),
                "p99_ms": round(pct(v, 0.99) * 1000),
                "max_ms": round(max(v) * 1000),
                "mean_ms": round(statistics.fmean(v) * 1000),
            }
            for cls, v in sorted(self.latencies.items())
            if v
        }
        total = self.counts["requests"]
        return {
            "requests": total,
            "technical_failures": self.counts["technical_failures"],
            "technical_failure_rate": round(self.counts["technical_failures"] / total, 4) if total else 0.0,
            "refusals": {k[8:]: v for k, v in self.counts.items() if k.startswith("refused_")},
            "classes": classes,
            "jobs": {
                "finished": len(self.jobs_e2e),
                "outcomes": dict(self.job_outcomes),
                "end_to_end_p50_s": round(pct(self.jobs_e2e, 0.50), 2) if self.jobs_e2e else None,
                "end_to_end_p95_s": round(pct(self.jobs_e2e, 0.95), 2) if self.jobs_e2e else None,
                "end_to_end_max_s": round(max(self.jobs_e2e), 2) if self.jobs_e2e else None,
            },
            "sample_errors": self.errors[:10],
        }


class Client:
    def __init__(self, base: str, verify: ssl.SSLContext | bool, rec: Recorder) -> None:
        self.http = httpx.AsyncClient(base_url=f"{base}/api/v1", verify=verify, timeout=httpx.Timeout(30.0))
        self.rec = rec
        self.csrf = ""
        self.units: list[str] = []

    async def call(self, cls: str, method: str, path: str, body: Any = None, **kw: Any) -> httpx.Response | None:
        headers = {"X-CSRF-Token": self.csrf} if method != "GET" else {}
        headers.update(kw.pop("headers", {}))
        started = time.perf_counter()
        try:
            res = await self.http.request(method, path, json=body, headers=headers, **kw)
        except httpx.HTTPError as exc:
            self.rec.fail(cls, f"{exc.__class__.__name__}")
            return None
        elapsed = time.perf_counter() - started
        if res.status_code >= 500 and not (
            res.status_code == 503 and res.json().get("title") in ("assistant_busy", "assistant_unavailable")
        ):
            self.rec.fail(cls, f"{res.status_code} {res.text[:80]}")
            return res
        self.rec.ok(cls, elapsed)
        return res

    async def login(self, username: str, password: str) -> None:
        res = await self.call("sign_in", "POST", "/auth/login", {"username": username, "password": password})
        if res is None or res.status_code != 200:
            raise RuntimeError(f"sign-in failed for {username}: {res.status_code if res else 'network'}")
        self.csrf = res.json()["csrf_token"]
        me = await self.http.get("/auth/me")
        self.units = me.json()["units"]

    async def close(self) -> None:
        await self.http.aclose()


async def dashboard_user(c: Client, stop: asyncio.Event) -> None:
    while not stop.is_set():
        unit = random.choice(c.units)
        await c.call("dashboard", "GET", "/units")
        await c.call("dashboard", "GET", f"/units/{unit}/readiness")
        await c.call("dashboard", "GET", f"/units/{unit}/context")
        await c.call("dashboard", "GET", "/briefs")
        await sleep_or_stop(stop, random.uniform(2.0, 5.0))


async def forecast_user(c: Client, stop: asyncio.Event) -> None:
    while not stop.is_set():
        unit, horizon = random.choice(c.units), random.choice((3, 6, 12))
        started = time.perf_counter()
        try:
            res = await c.http.get(f"/units/{unit}/forecast", params={"horizon": horizon})
        except httpx.HTTPError as exc:
            c.rec.fail("forecast", exc.__class__.__name__)
        else:
            elapsed = time.perf_counter() - started
            if res.status_code == 200:
                c.rec.ok(f"forecast_{res.json()['cache']}", elapsed)
                if res.json()["fallback"]:
                    c.rec.counts["forecast_fallbacks"] += 1
            else:
                c.rec.fail("forecast", f"{res.status_code}")
        await sleep_or_stop(stop, random.uniform(3.0, 6.0))


async def brief_user(c: Client, stop: asyncio.Event, think: tuple[float, float]) -> None:
    while not stop.is_set():
        language = random.choice(("en", "en", "ar"))
        body = {"unit_id": random.choice(c.units), "language": language, "question": random.choice(QUESTIONS[language])}
        submitted = time.perf_counter()
        res = await c.call("submit_ack", "POST", "/assistant/jobs", body, headers={"Idempotency-Key": secrets.token_hex(12)})
        if res is None:
            await sleep_or_stop(stop, 2)
            continue
        if res.status_code != 202:
            title = res.json().get("title", str(res.status_code))
            c.rec.refused(title)
            retry = float(res.headers.get("Retry-After", "2"))
            await sleep_or_stop(stop, min(retry, 10.0))
            continue
        job_id = res.json()["job_id"]
        while True:
            await asyncio.sleep(1.0)
            status = await c.call("job_status", "GET", f"/assistant/jobs/{job_id}")
            if status is None or status.status_code != 200:
                break
            job = status.json()
            if job["status"] in ("succeeded", "failed", "cancelled"):
                c.rec.jobs_e2e.append(time.perf_counter() - submitted)
                outcome = job["status"] if job["status"] != "failed" else f"failed_{job['error_code']}"
                c.rec.job_outcomes[outcome] += 1
                if job["status"] == "failed":
                    c.rec.counts["technical_failures"] += 1
                break
        await sleep_or_stop(stop, random.uniform(*think))


async def sleep_or_stop(stop: asyncio.Event, seconds: float) -> None:
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(stop.wait(), timeout=seconds)


class Accounts:
    """Load-test analysts created through the admin API and deactivated afterwards."""

    def __init__(self, base: str, verify: ssl.SSLContext | bool, admin_password: str) -> None:
        self.base, self.verify = base, verify
        self.admin = httpx.Client(base_url=f"{base}/api/v1", verify=verify, timeout=30)
        res = self.admin.post("/auth/login", json={"username": "admin", "password": admin_password})
        res.raise_for_status()
        self.admin.headers["X-CSRF-Token"] = res.json()["csrf_token"]
        self.created: list[str] = []
        self.tag = secrets.token_hex(2)

    def make(self, name: str, units: list[str]) -> tuple[str, str]:
        username = f"load.{self.tag}.{name}"
        initial, final = f"Init-{secrets.token_urlsafe(12)}", f"Load-{secrets.token_urlsafe(12)}"
        res = self.admin.post(
            "/admin/users", json={"username": username, "role": "analyst", "initial_password": initial, "units": units}
        )
        res.raise_for_status()
        self.created.append(res.json()["user_id"])
        with httpx.Client(base_url=f"{self.base}/api/v1", verify=self.verify, timeout=30) as c:  # forced first change
            csrf = c.post("/auth/login", json={"username": username, "password": initial}).json()["csrf_token"]
            c.post(
                "/auth/password", json={"current_password": initial, "new_password": final}, headers={"X-CSRF-Token": csrf}
            ).raise_for_status()
        time.sleep(1.1)  # stay under the edge's 60 sign-ins per minute
        return username, final

    def cleanup(self) -> None:
        for user_id in self.created:
            self.admin.patch(f"/admin/users/{user_id}", json={"is_active": False})
        self.admin.close()


async def run_scenario(
    base: str,
    verify: ssl.SSLContext | bool,
    plan: list[tuple[str, tuple[str, str]]],
    *,
    duration: float,
    min_jobs: int,
    think: tuple[float, float],
) -> dict[str, Any]:
    rec = Recorder()
    clients: list[tuple[str, Client]] = []
    for kind, (username, password) in plan:
        c = Client(base, verify, rec)
        await c.login(username, password)
        clients.append((kind, c))
        await asyncio.sleep(1.1)
    rec.latencies.clear()  # sign-in latencies are measured, but setup sign-ins are kept apart
    stop = asyncio.Event()
    tasks = []
    for kind, c in clients:
        if kind == "dashboard":
            tasks.append(asyncio.create_task(dashboard_user(c, stop)))
        elif kind == "forecast":
            tasks.append(asyncio.create_task(forecast_user(c, stop)))
        else:
            tasks.append(asyncio.create_task(brief_user(c, stop, think)))
    started = time.monotonic()
    while True:
        await asyncio.sleep(5)
        elapsed = time.monotonic() - started
        done_jobs = len(rec.jobs_e2e)
        print(
            f"  {elapsed:5.0f} s  requests {rec.counts['requests']:6d}  jobs {done_jobs:4d}  "
            f"failures {rec.counts['technical_failures']}",
            flush=True,
        )
        if elapsed >= duration and done_jobs >= min_jobs:
            break
        if elapsed >= duration * 3:  # safety stop
            break
    stop.set()
    await asyncio.gather(*tasks, return_exceptions=True)
    for _, c in clients:
        await c.close()
    out = rec.summary()
    out["duration_s"] = round(time.monotonic() - started)
    return out


def measure_sign_in(base: str, verify: ssl.SSLContext | bool, username: str, password: str, n: int = 20) -> dict[str, Any]:
    times = []
    for _ in range(n):
        with httpx.Client(base_url=f"{base}/api/v1", verify=verify, timeout=30) as c:
            started = time.perf_counter()
            res = c.post("/auth/login", json={"username": username, "password": password})
            times.append(time.perf_counter() - started)
            res.raise_for_status()
        time.sleep(1.1)
    times.sort()
    return {
        "n": n,
        "p50_ms": round(times[n // 2] * 1000),
        "p95_ms": round(times[int(0.95 * (n - 1))] * 1000),
        "max_ms": round(times[-1] * 1000),
    }


def markdown(report: dict[str, Any]) -> str:
    env = report["environment"]
    lines = [
        "# Load test (NFR-01)",
        "",
        f"Run at {report['run_at']} against {report['base_url']} on a {env['cpus']}-CPU machine "
        "(the reference host has 8 cores).",
        "The assistant used the mock model with a simulated 2.0 s generation time, so job times show queueing and the",
        "pipeline around the model, not a language model's speed (D.3 estimates 8-15 s per answer on the lab GPU).",
        "",
        f"Sign-in (Argon2id), {report['sign_in']['n']} sequential: p50 {report['sign_in']['p50_ms']} ms, "
        f"p95 {report['sign_in']['p95_ms']} ms.",
        "",
    ]
    names = {
        "mixed": "Mixed workload: 14 dashboard, 4 forecast and 2 brief clients",
        "burst": "Brief burst: 6 brief users on separate accounts, back to back",
    }
    targets = {"dashboard": 2000, "job_status": 2000, "submit_ack": 2000, "forecast_hit": 3000, "forecast_miss": 3000}
    for key in ("mixed", "burst"):
        if key not in report:
            continue
        s = report[key]
        lines += [
            f"## {names[key]}",
            "",
            f"{s['duration_s']} s, {s['requests']} requests, {s['technical_failures']} technical failures "
            f"({s['technical_failure_rate']:.2%}; target < 2%). Admission refusals (designed behaviour): "
            f"{s['refusals'] or 'none'}.",
            "",
            "| Request class | n | p50 | p95 | p99 | max | p95 target |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        for cls, v in s["classes"].items():
            target = targets.get(cls)
            lines.append(
                f"| {cls.replace('_', ' ')} | {v['n']} | {v['p50_ms']} ms | {v['p95_ms']} ms | {v['p99_ms']} ms | "
                f"{v['max_ms']} ms | {f'< {target} ms' if target else '-'} |"
            )
        j = s["jobs"]
        lines += [
            "",
            f"Jobs finished: {j['finished']} ({j['outcomes']}); end to end, including queue wait: "
            f"p50 {j['end_to_end_p50_s']} s, p95 {j['end_to_end_p95_s']} s, max {j['end_to_end_max_s']} s (target p95 < 30 s).",
            "",
        ]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", default="https://localhost")
    parser.add_argument("--accounts", default=str(ROOT / "secrets" / "demo-accounts.txt"))
    parser.add_argument("--ca", default=str(ROOT / "secrets" / "certs" / "tls.crt"))
    parser.add_argument("--duration", type=float, default=600)
    parser.add_argument("--min-jobs", type=int, default=100)
    parser.add_argument("--burst-duration", type=float, default=180)
    parser.add_argument("--skip-burst", action="store_true")
    parser.add_argument("--markdown-only", action="store_true", help="rewrite load_test.md from load_test.json")
    parser.add_argument("--out", type=Path, default=RESULTS / "load_test", help="file stem of the results (.json, .md)")
    args = parser.parse_args()
    if args.markdown_only:
        args.out.with_suffix(".md").write_text(markdown(json.loads(args.out.with_suffix(".json").read_text())))
        return 0
    base = args.base_url.rstrip("/")
    verify: ssl.SSLContext | bool = ssl.create_default_context(cafile=args.ca) if Path(args.ca).exists() else False
    demo = {p[0]: p[2] for p in (line.split() for line in Path(args.accounts).read_text().splitlines()) if len(p) >= 3}
    accounts = Accounts(base, verify, demo["admin"])
    report: dict[str, Any] = {
        "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "base_url": base,
        "environment": {
            "python": platform.python_version(),
            "machine": platform.machine(),
            "cpus": __import__("os").cpu_count(),
        },
        "targets": {
            "conventional_p95_ms": 2000,
            "forecast_p95_ms": 3000,
            "job_end_to_end_p95_s": 30,
            "technical_failure_rate": 0.02,
        },
    }
    try:
        print("creating load-test accounts ...", flush=True)
        viewer = accounts.make("viewer", UNITS_WIDE)
        briefers = [accounts.make(f"brief{n}", ["U01", "U02", "U03", "U04", "U05"]) for n in range(1, 7)]
        print("measuring sign-in latency ...", flush=True)
        report["sign_in"] = measure_sign_in(base, verify, *viewer)
        plan = [("dashboard", viewer)] * 14 + [("forecast", viewer)] * 4 + [("brief", briefers[0]), ("brief", briefers[1])]
        print(f"mixed workload: 20 clients, >= {args.duration:.0f} s and >= {args.min_jobs} jobs", flush=True)
        report["mixed"] = asyncio.run(
            run_scenario(base, verify, plan, duration=args.duration, min_jobs=args.min_jobs, think=(5.0, 10.0))
        )
        if not args.skip_burst:
            print(f"brief burst: 6 brief users for {args.burst_duration:.0f} s", flush=True)
            burst_plan = [("brief", b) for b in briefers]
            report["burst"] = asyncio.run(
                run_scenario(base, verify, burst_plan, duration=args.burst_duration, min_jobs=0, think=(0.0, 0.5))
            )
    finally:
        accounts.cleanup()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.with_suffix(".json").write_text(json.dumps(report, indent=2))
    args.out.with_suffix(".md").write_text(markdown(report))
    print(json.dumps({k: report[k] for k in report if k in ("sign_in", "mixed", "burst")}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
