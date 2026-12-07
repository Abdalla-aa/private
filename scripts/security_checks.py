#!/usr/bin/env python3
"""Basic security checks against the running stack and the repository, with one pass/fail line per check.

Against the edge (BASE_URL): TLS 1.2 refused and TLS 1.3 accepted; security headers; no server version; session
cookie flags; no data without a session; CSRF required; sign-in rate limit. In the database: forced row-level
security (the API role sees no unit rows without a unit scope). In the repository and stack: dependency audits,
secret scan, the container network plan and the egress test.

    backend/.venv/bin/python scripts/security_checks.py --base-url https://localhost:8443 \
        --compose "docker compose --env-file .env.offline" --probe-image rfa-local/nginx:1.24.0-noble \
        --out eval/results/validation/security-checks.md
"""

from __future__ import annotations

import argparse
import shlex
import ssl
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

import httpx

ROOT = Path(__file__).resolve().parents[1]
ROWS: list[tuple[str, str, str, bool]] = []  # area, check, observed, passed
HEADERS = {
    "strict-transport-security": "max-age=",
    "content-security-policy": "default-src 'self'",
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
}


def record(area: str, check: str, observed: str, passed: bool) -> None:
    ROWS.append((area, check, observed, passed))
    print(f"{'PASS' if passed else 'FAIL'}  {area}: {check} -> {observed}", flush=True)


def run(cmd: list[str], cwd: Path = ROOT, stdin: str | None = None) -> tuple[int, str]:
    proc = subprocess.run(cmd, cwd=cwd, input=stdin, capture_output=True, text=True, check=False)
    return proc.returncode, (proc.stdout + proc.stderr).strip()


def tls_checks(host: str, port: int) -> None:
    for version, expect in (("-tls1_2", False), ("-tls1_3", True)):
        code, out = run(["openssl", "s_client", "-connect", f"{host}:{port}", version, "-servername", host], stdin="")
        accepted = code == 0 and "Cipher is (NONE)" not in out and "New, TLSv1" in out
        # openssl prints e.g. "New, TLSv1.3, Cipher is TLS_AES_256_GCM_SHA384" for a completed handshake
        protocol = next((line.split("New, ", 1)[1].strip() for line in out.splitlines() if "New, TLSv1" in line), "-")
        record(
            "TLS",
            f"{version[1:].replace('_', '.')} {'accepted' if expect else 'refused'}",
            "accepted" + (f" ({protocol})" if accepted else "") if accepted else "refused",
            accepted == expect,
        )


def http_checks(base: str, verify: ssl.SSLContext, accounts: dict[str, str]) -> None:
    res = httpx.get(f"{base}/", verify=verify, timeout=10)
    for name, needle in HEADERS.items():
        value = res.headers.get(name, "")
        record("Headers", f"{name} present", value[:60] or "missing", needle in value)
    server = res.headers.get("server", "")
    record("Headers", "server version not disclosed", server or "no Server header", not any(ch.isdigit() for ch in server))

    anon = httpx.Client(base_url=f"{base}/api/v1", verify=verify, timeout=10)
    code = anon.get("/units").status_code
    record("Access", "no session: unit list refused", str(code), code == 401)
    login = anon.post("/auth/login", json={"username": "analyst.a", "password": accounts["analyst.a"]})
    cookie = login.headers.get("set-cookie", "")
    flags = [f for f in ("HttpOnly", "Secure", "SameSite=Strict") if f.lower() in cookie.lower()]
    record("Session", "cookie flags HttpOnly, Secure, SameSite=Strict", ", ".join(flags) or "none", len(flags) == 3)
    body = {"unit_id": "U01", "language": "en", "question": "Security check: no CSRF token"}
    code = anon.post("/assistant/jobs", json=body).status_code
    record("Session", "state change without CSRF token refused", str(code), code == 403)
    anon.post("/auth/logout", headers={"X-CSRF-Token": login.json().get("csrf_token", "")})

    codes = [
        httpx.post(
            f"{base}/api/v1/auth/login", json={"username": "no-such-user", "password": "x" * 12}, verify=verify, timeout=10
        ).status_code
        for _ in range(30)
    ]
    limited = codes.count(429)
    record(
        "Sign-in",
        "30 rapid sign-in attempts are rate-limited (60/min, burst 10)",
        f"{limited} of 30 answered 429",
        limited >= 15,
    )


def rls_check(compose: list[str]) -> None:
    password = (ROOT / "secrets" / "db_api_password").read_text().strip()
    sql = "SELECT count(*) FROM evidence_item; SELECT count(*) FROM readiness_monthly;"
    dsn = f"host=localhost dbname=rfa user=rfa_api password={password}"
    code, out = run([*compose, "exec", "-T", "db", "psql", dsn, "-At", "-c", sql])
    rows = out.split()
    record(
        "Database",
        "API role without a unit scope sees no unit rows (forced RLS)",
        ", ".join(rows) if code == 0 else out[:80],
        code == 0 and all(r == "0" for r in rows),
    )
    code, out = run(
        [
            *compose,
            "exec",
            "-T",
            "db",
            "psql",
            "-U",
            "postgres",
            "-d",
            "rfa",
            "-At",
            "-c",
            "SELECT count(*) FROM pg_class WHERE relrowsecurity AND relforcerowsecurity",
        ]
    )
    record("Database", "tables with forced row-level security", out, code == 0 and out.strip() == "16")


def repo_checks(compose: list[str], probe_image: str, port: int) -> None:
    for name, cmd, cwd in (
        ("pip-audit (backend)", ["uv", "run", "--frozen", "pip-audit", "--progress-spinner", "off"], ROOT / "backend"),
        ("pip-audit (forecast)", ["uv", "run", "--frozen", "pip-audit", "--progress-spinner", "off"], ROOT / "forecast"),
        ("pnpm audit (production dependencies)", ["pnpm", "audit", "--prod"], ROOT / "frontend"),
        ("secret scan of tracked files", [sys.executable, "scripts/secret_scan.py"], ROOT),
        ("container network plan (F.3)", ["python3", "scripts/check_networks.py"], ROOT),
    ):
        code, out = run(cmd, cwd=cwd)
        summary = next(
            (line for line in out.splitlines() if "vulnerabilit" in line.lower() or "passed" in line.lower()), out[-100:]
        )
        record("Repository", name, summary.strip()[:90], code == 0)
    env_prefix = ["env", f"RFA_HTTPS_PORT={port}", f"COMPOSE={' '.join(compose)}"]
    code, out = run([*env_prefix, "bash", "scripts/egress_test.sh", probe_image])
    fails = [line for line in out.splitlines() if line.startswith("FAIL")]
    passes = [line for line in out.splitlines() if line.startswith("PASS")]
    record(
        "Network",
        "internal containers cannot reach the internet",
        f"{len(passes)} pass, {len(fails)} fail",
        code == 0 and not fails,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", default="https://localhost:8443")
    parser.add_argument("--accounts", default=str(ROOT / "secrets" / "demo-accounts.txt"))
    parser.add_argument("--ca", default=str(ROOT / "secrets" / "certs" / "tls.crt"))
    parser.add_argument("--compose", default="docker compose")
    parser.add_argument("--probe-image", default="curlimages/curl:8.23.0")
    parser.add_argument("--out", type=Path, default=ROOT / "eval" / "results" / "validation" / "security-checks.md")
    args = parser.parse_args()
    base = args.base_url.rstrip("/")
    url = urlparse(base)
    verify = ssl.create_default_context(cafile=args.ca)
    acc = {p[0]: p[2] for p in (line.split() for line in Path(args.accounts).read_text().splitlines()) if len(p) >= 3}
    compose = shlex.split(args.compose)
    tls_checks(url.hostname or "localhost", url.port or 443)
    http_checks(base, verify, acc)
    rls_check(compose)
    repo_checks(compose, args.probe_image, url.port or 443)
    passed = sum(r[3] for r in ROWS)
    lines = [
        f"# Security checks ({datetime.now(UTC).isoformat(timespec='seconds')}, {base})",
        "",
        f"{passed} of {len(ROWS)} checks pass.",
        "",
        "| Area | Check | Observed | Result |",
        "| --- | --- | --- | --- |",
        *(f"| {a} | {c} | {o.replace('|', '/')} | {'pass' if ok else '**fail**'} |" for a, c, o, ok in ROWS),
    ]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text("\n".join(lines) + "\n")
    return 0 if passed == len(ROWS) else 1


if __name__ == "__main__":
    sys.exit(main())
