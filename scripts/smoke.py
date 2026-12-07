#!/usr/bin/env python3
"""End-to-end smoke test through the edge (architecture F.5, `make smoke`).

Checks, in order: TLS and security headers, sign-in, readiness, a forecast with its interval, one English and one
Arabic assistant job to a checked result, a brief approved under four-eyes (author refused, second analyst
accepted), the leader's view, the audit trail, the availability probe and sign-out. Exits non-zero on the first
failure and prints one line per check.

    python scripts/smoke.py --base-url https://localhost:8443 --accounts secrets/demo-accounts.txt \
        --ca secrets/certs/tls.crt
"""

from __future__ import annotations

import argparse
import ssl
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]

PASS = "✓"
FAIL = "✗"


class SmokeError(Exception):
    pass


CHECKS: list[tuple[str, bool, str, float]] = []  # name, passed, detail, seconds since the previous check
_CLOCK = [time.perf_counter()]


def check(name: str, ok: bool, detail: str = "") -> None:
    now = time.perf_counter()
    CHECKS.append((name, ok, detail, now - _CLOCK[0]))
    _CLOCK[0] = now
    print(f"{PASS if ok else FAIL} {name}{f'  ({detail})' if detail else ''}", flush=True)
    if not ok:
        raise SmokeError(name)


def write_junit(path: Path, error: str | None) -> None:
    """The checks as a JUnit file (one test case each), for the validation summary; an aborted run adds an error."""
    suite = ET.Element("testsuite", name="smoke", tests=str(len(CHECKS) + (1 if error else 0)))
    for name, ok, detail, seconds in CHECKS:
        case = ET.SubElement(suite, "testcase", classname="smoke", name=name, time=f"{seconds:.3f}")
        if not ok:
            ET.SubElement(case, "failure", message=detail or name)
    if error and (not CHECKS or CHECKS[-1][1]):
        ET.SubElement(ET.SubElement(suite, "testcase", classname="smoke", name="run"), "error", message=error)
    suite.set("failures", str(sum(1 for c in CHECKS if not c[1])))
    suite.set("errors", "1" if error and (not CHECKS or CHECKS[-1][1]) else "0")
    path.parent.mkdir(parents=True, exist_ok=True)
    root = ET.Element("testsuites")
    root.append(suite)
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


def read_accounts(path: Path) -> dict[str, str]:
    accounts: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[2].startswith("Demo-"):
            accounts[parts[0]] = parts[2]
    return accounts


class Session:
    def __init__(self, base: str, verify: ssl.SSLContext | bool) -> None:
        self.http = httpx.Client(base_url=base, verify=verify, timeout=20)
        self.csrf = ""

    def login(self, username: str, password: str) -> httpx.Response:
        res = self.http.post("/api/v1/auth/login", json={"username": username, "password": password})
        if res.status_code == 200:
            self.csrf = res.json()["csrf_token"]
        return res

    def get(self, path: str) -> httpx.Response:
        return self.http.get(f"/api/v1{path}")

    def send(self, method: str, path: str, body: object | None = None, headers: dict[str, str] | None = None) -> httpx.Response:
        return self.http.request(method, f"/api/v1{path}", json=body, headers={"X-CSRF-Token": self.csrf, **(headers or {})})


def wait_for_job(s: Session, job_id: str, timeout_s: float = 60) -> dict:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        job = s.get(f"/assistant/jobs/{job_id}").json()
        if job["status"] not in ("queued", "running"):
            return job
        time.sleep(1.0)
    raise SmokeError(f"job {job_id} did not finish in {timeout_s} s")


def run(base: str, accounts: dict[str, str], verify: ssl.SSLContext | bool, unit: str) -> None:
    # TLS and headers
    root = httpx.get(base + "/", verify=verify, timeout=10)
    check("edge serves the web app over TLS", root.status_code == 200 and '<div id="root">' in root.text)
    headers = root.headers
    check(
        "security headers present",
        all(h in headers for h in ("strict-transport-security", "content-security-policy", "x-content-type-options")),
    )

    # Sign-in and data
    author, reviewer, leader, admin = Session(base, verify), Session(base, verify), Session(base, verify), Session(base, verify)
    check("wrong password refused", author.login("analyst.a", "not-the-password").status_code == 401)
    check("analyst signs in", author.login("analyst.a", accounts["analyst.a"]).status_code == 200)
    me = author.get("/auth/me").json()
    check("session and unit scope", unit in me["units"], f"units {','.join(me['units'])}, model {me['llm_mode']}")
    readiness = author.get(f"/units/{unit}/readiness").json()
    check("readiness history", len(readiness["series"]) >= 24, f"{len(readiness['series'])} months to {readiness['as_of']}")
    t0 = time.perf_counter()
    forecast = author.get(f"/units/{unit}/forecast?horizon=6").json()
    ms = (time.perf_counter() - t0) * 1000
    ordered = all(p["p10"] <= p["p50"] <= p["p90"] for p in forecast["points"])
    check(
        "6-month forecast with an 80% interval",
        len(forecast["points"]) == 6 and ordered,
        f"{forecast['model_spec']}, cache {forecast['cache']}, fallback {forecast['fallback']}, {ms:.0f} ms",
    )
    check("unassigned unit looks missing", author.get("/units/U77/readiness").status_code == 404)

    # Assistant: one English, one Arabic job
    job_ids = {}
    for language, question in (
        ("en", "What is the readiness forecast for the next 6 months and is it below the threshold?"),
        ("ar", "ما توقع الجاهزية للأشهر الستة القادمة؟"),
    ):
        res = author.send("POST", "/assistant/jobs", {"unit_id": unit, "language": language, "question": question})
        check(f"{language} question accepted", res.status_code == 202, f"queue position {res.json().get('queue_position')}")
        job = wait_for_job(author, res.json()["job_id"])
        result = job.get("result") or {}
        check(
            f"{language} answer checked and cited",
            job["status"] == "succeeded" and result.get("status") == "answered" and job["checks"]["passed"] == 8,
            f"{job['model']}, {job['timing_ms'].get('total')} ms, label: {result.get('label', '')[:40]}",
        )
        job_ids[language] = job["job_id"]

    # Brief with four-eyes approval
    res = author.send("POST", "/briefs", {"unit_id": unit, "title": f"{unit} smoke brief", "source_job_id": job_ids["en"]})
    check("brief created from the English answer", res.status_code == 201)
    brief = res.json()
    own = author.send("POST", f"/briefs/{brief['brief_id']}/transitions", {"action": "approve", "revision_no": 1})
    check("author cannot approve (four-eyes)", own.status_code == 403 and own.json()["title"] == "self_approval_forbidden")
    check("second analyst signs in", reviewer.login("analyst.b", accounts["analyst.b"]).status_code == 200)
    ok = reviewer.send("POST", f"/briefs/{brief['brief_id']}/transitions", {"action": "approve", "revision_no": 1})
    check("second analyst approves", ok.status_code == 200, f"approver {ok.json().get('approver')}")
    check("leader signs in", leader.login("leader", accounts["leader"]).status_code == 200)
    view = leader.get(f"/briefs/{brief['brief_id']}").json()
    check("leader sees the approved revision", view.get("status") == "approved" and view.get("revisions") == [])
    check(
        "leader cannot use the assistant",
        leader.send("POST", "/assistant/jobs", {"unit_id": unit, "language": "en", "question": "Forecast?"}).status_code == 403,
    )

    # Administration and audit
    check("admin signs in", admin.login("admin", accounts["admin"]).status_code == 200)
    audit = admin.get("/admin/audit?limit=200").json()
    actions = {a["action"] for a in audit}
    check("audit trail records the approval", any("approve" in a for a in actions), f"{len(audit)} recent events")
    quality = admin.get("/admin/quality").json()
    probes = quality["availability_7d"]
    check(
        "data quality report",
        set(quality["sources"]) == {"readiness", "budget", "maintenance", "personnel"},
        f"snapshot {quality['snapshot_version']}, probes {probes['ok']}/{probes['probes']}",
    )

    # Sign-out
    check(
        "sign-out revokes the session",
        author.send("POST", "/auth/logout").status_code == 204 and author.get("/units").status_code == 401,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", default="https://localhost")
    parser.add_argument("--accounts", default=str(ROOT / "secrets" / "demo-accounts.txt"))
    parser.add_argument(
        "--ca", default=str(ROOT / "secrets" / "certs" / "tls.crt"), help="CA or certificate to trust; 'insecure' to skip"
    )
    parser.add_argument("--unit", default="U01")
    parser.add_argument("--junit", type=Path, help="also write the checks as a JUnit XML file")
    args = parser.parse_args()
    verify: ssl.SSLContext | bool = False if args.ca == "insecure" else ssl.create_default_context(cafile=args.ca)
    try:
        run(args.base_url.rstrip("/"), read_accounts(Path(args.accounts)), verify, args.unit)
    except (SmokeError, httpx.HTTPError, KeyError) as exc:
        print(f"\nsmoke test failed: {exc}", file=sys.stderr)
        if args.junit:
            write_junit(args.junit, f"{type(exc).__name__}: {exc}")
        return 1
    if args.junit:
        write_junit(args.junit, None)
    print("\nsmoke test passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
