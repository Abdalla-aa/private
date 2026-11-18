"""``rfa`` command line: service entry points, migrations, data generation, ingestion, accounts and the admin client.

Examples::

    rfa migrate                         # alembic upgrade head + register the release manifest
    rfa generate --out /srv/rfa/artifacts/raw
    rfa ingest                          # one ingestion run (documents, publish, calibration, pre-warm)
    rfa create-user --username admin --role admin --password-stdin
    rfa seed-demo                       # demo accounts with random passwords (refused when RFA_ENV=prod)
    rfa admin threshold set --unit U12 --value 70
    rfa restore-deletions --log /srv/backups/deletion-log.jsonl
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import secrets
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from rfa.config import Settings

DEMO_USERS = [
    # username, role, units
    ("analyst.a", "analyst", ["U01", "U02", "U03", "U12", "U35"]),
    ("analyst.b", "analyst", ["U01", "U02", "U03", "U12", "U35"]),
    ("analyst.c", "analyst", ["U20"]),
    ("leader", "leader", ["U01", "U02", "U03", "U12", "U35"]),
    ("admin", "admin", []),
]


def _settings() -> Settings:
    from rfa.config import get_settings

    return get_settings()


def cmd_api(args: argparse.Namespace) -> None:
    """Run the HTTP API (uvicorn)."""
    import uvicorn

    uvicorn.run(
        "rfa.api.app:create_app",
        factory=True,
        host=args.host,
        port=args.port,
        workers=int(os.environ.get("RFA_API_WORKERS", "2")),
        proxy_headers=False,
        access_log=False,
        log_level=os.environ.get("RFA_LOG_LEVEL", "info").lower(),
    )


def cmd_worker(_: argparse.Namespace) -> None:
    """Run the assistant worker."""
    from rfa.worker.main import main

    main()


def cmd_scheduler(_: argparse.Namespace) -> None:
    """Run the scheduler: ingestion, calibration, retention, reaper and the availability probe."""
    from rfa.scheduler.main import main

    main()


def cmd_migrate(_: argparse.Namespace) -> None:
    """Apply database migrations (raw SQL through Alembic)."""
    from importlib.resources import files

    from alembic import command
    from alembic.config import Config

    import rfa

    candidates = [Path(os.environ["RFA_ALEMBIC_INI"])] if os.environ.get("RFA_ALEMBIC_INI") else []
    candidates += [Path.cwd() / "alembic.ini", Path(str(files("rfa"))).parent / "alembic.ini"]
    ini = next((p for p in candidates if p.exists()), None)
    if ini is None:
        raise SystemExit("alembic.ini not found (set RFA_ALEMBIC_INI)")
    cfg = Config(str(ini))
    cfg.set_main_option("script_location", str(ini.parent / "migrations"))
    command.upgrade(cfg, "head")
    _register_manifest()
    print("migrations applied; manifest registered", rfa.__version__)


def _register_manifest() -> None:
    import psycopg

    s = _settings()
    manifest_path = Path(os.environ.get("RFA_MANIFEST_FILE", "/opt/rfa/release-manifest.json"))
    manifest: dict[str, Any] = (
        json.loads(manifest_path.read_text())
        if manifest_path.exists()
        else {"id": s.manifest_id, "note": "development build without a manifest file"}
    )
    with psycopg.connect(s.dsn("migrator")) as conn:
        conn.execute("UPDATE release_manifest SET is_active = false WHERE is_active AND id <> %s", (s.manifest_id,))
        conn.execute(
            """INSERT INTO release_manifest (id, manifest, is_active, activated_at) VALUES (%s, %s, true, now())
               ON CONFLICT (id) DO UPDATE SET is_active = true, activated_at = now(), manifest = EXCLUDED.manifest""",
            (s.manifest_id, json.dumps(manifest)),
        )


def cmd_generate(args: argparse.Namespace) -> None:
    """Write the synthetic exports and documents for the configured seed."""
    from rfa.ingestion.generator import GENERATOR_VERSION, generate

    s = _settings()
    out = Path(args.out or s.artifacts_dir / "raw")
    dataset = generate(args.seed or s.generator_seed, n_units=args.units)
    drop = args.date or datetime.now(UTC).strftime("%Y-%m-%d")
    paths = dataset.write(out, drop)
    print(
        json.dumps(
            {
                "generator": GENERATOR_VERSION,
                "seed": dataset.seed,
                "drop": drop,
                "files": {k: str(v) for k, v in paths.items()},
                "dataset_sha256": dataset.sha256(),
            },
            indent=2,
        )
    )


def cmd_ingest(args: argparse.Namespace) -> None:
    """Run one ingestion now; ``--force`` re-ingests files that were already published."""
    from rfa.scheduler.jobs import ingest
    from rfa.scheduler.main import build_deps

    result = ingest(build_deps(), force=args.force)
    print(json.dumps(result, indent=2, default=str))
    sys.exit(0 if result["ingest"]["status"] in ("published", "skipped") else 1)


def _create_user(username: str, role: str, units: list[str], password: str, *, force_change: bool) -> str:
    from rfa.db import Database
    from rfa.repositories import users as user_repo
    from rfa.security.passwords import PasswordHasher, password_problems

    s = _settings()
    problems = password_problems(password, username, s.min_password_length) if role != "probe" else []
    if problems:
        raise SystemExit(f"password rejected: {'; '.join(problems)}")
    db = Database(s.dsn("api"), name="cli", max_size=1)
    db.open()
    try:
        password_hash = PasswordHasher().hash(password)
        with db.tx() as conn:
            existing = user_repo.get_by_username(conn, username)
            if existing:
                user_repo.set_password(conn, existing["id"], password_hash, must_change=force_change)
                user_id = existing["id"]
            else:
                user_id = user_repo.create(
                    conn, username=username, password_hash=password_hash, role=role, must_change_password=force_change
                )
            user_repo.set_assignments(conn, user_id, units)
    finally:
        db.close()
    return str(user_id)


def cmd_create_user(args: argparse.Namespace) -> None:
    """Create an account directly in the database (bootstrap; normal accounts go through the admin API)."""
    if args.password_file:
        password = Path(args.password_file).read_text().strip()
    elif args.password_stdin:
        password = sys.stdin.readline().strip()
    else:
        password = getpass.getpass("password: ")
    units = [u for u in (args.units or "").split(",") if u]
    user_id = _create_user(args.username, args.role, units, password, force_change=not args.no_force_change)
    print(f"user {args.username} ({args.role}) ready: {user_id}")


def cmd_create_probe(_: argparse.Namespace) -> None:
    """Create the availability-probe account, limited to the probe unit U99."""
    s = _settings()
    password = s.secret("probe_password")
    _create_user("probe", "probe", ["U99"], password, force_change=False)
    print("probe account ready (unit U99)")


def cmd_seed_demo(args: argparse.Namespace) -> None:
    """Create the demo accounts and write their passwords to secrets/demo-accounts.txt; refused in prod."""
    s = _settings()
    if s.env == "prod":
        raise SystemExit("seed-demo is disabled when RFA_ENV=prod")
    lines = []
    for username, role, units in DEMO_USERS:
        password = f"Demo-{secrets.token_urlsafe(9)}"
        _create_user(username, role, units, password, force_change=False)
        lines.append(f"{username:10s} {role:8s} {password}   units: {','.join(units) or '-'}")
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n")
    out.chmod(0o600)
    print("\n".join(lines))
    print(f"\n(also written to {out}; these accounts are for local demos only)")


def cmd_restore_deletions(args: argparse.Namespace) -> None:
    """After a database restore, re-apply every deletion request recorded in the deletion log (FR-11)."""
    import psycopg

    s = _settings()
    path = Path(args.log or s.deletion_log)
    if not path.exists():
        print(f"no deletion log at {path}; nothing to re-apply")
        return
    applied = 0
    with psycopg.connect(s.dsn("retention")) as conn:
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            entry = json.loads(line)
            row = conn.execute("SELECT * FROM rfa_delete_user_jobs(%s)", (entry["user_id"],)).fetchone()
            applied += 1
            print(f"re-applied {entry['request_id']}: {row}")
    print(f"{applied} deletion request(s) re-applied")


# ------------------------------------------------------------------ admin HTTP client (I15, I17, I20)
class AdminClient:
    """Minimal HTTPS client for the admin API: signs in, then sends the CSRF token on every call."""

    def __init__(self, base_url: str, username: str, password: str, verify: bool) -> None:
        import httpx

        self.http = httpx.Client(base_url=base_url, verify=verify, timeout=15)
        res = self.http.post("/api/v1/auth/login", json={"username": username, "password": password})
        if res.status_code != 200:
            raise SystemExit(f"login failed: {res.status_code} {res.text}")
        self.csrf = res.json()["csrf_token"]

    def call(self, method: str, path: str, body: Any = None) -> Any:
        """Call an admin endpoint and return its JSON; exits with the status and response body on an error."""
        res = self.http.request(method, "/api/v1" + path, json=body, headers={"X-CSRF-Token": self.csrf})
        if res.status_code >= 400:
            raise SystemExit(f"{method} {path}: {res.status_code} {res.text}")
        return res.json() if res.content else None


def cmd_admin(args: argparse.Namespace) -> None:
    """Run an ``rfa admin`` subcommand against the API (accounts, thresholds, audit, quality, feedback)."""
    url = os.environ.get("RFA_API_URL", "https://localhost")
    username = os.environ.get("RFA_ADMIN_USER") or input("admin username: ")
    password = os.environ.get("RFA_ADMIN_PASSWORD") or getpass.getpass("admin password: ")
    client = AdminClient(url, username, password, verify=os.environ.get("RFA_API_VERIFY_TLS", "true") == "true")
    action = args.action
    if action == "users":
        result = client.call("GET", "/admin/users")
    elif action == "create-user":
        result = client.call(
            "POST",
            "/admin/users",
            {
                "username": args.username,
                "role": args.role,
                "initial_password": getpass.getpass("initial password: "),
                "units": [u for u in (args.units or "").split(",") if u],
            },
        )
    elif action == "assign":
        result = client.call(
            "PUT", f"/admin/users/{args.user_id}/assignments", {"unit_ids": [u for u in args.units.split(",") if u]}
        )
    elif action == "deactivate":
        result = client.call("PATCH", f"/admin/users/{args.user_id}", {"is_active": False})
    elif action == "thresholds":
        result = client.call("GET", "/admin/thresholds")
    elif action == "set-threshold":
        result = client.call("PUT", "/admin/thresholds", {"unit_id": args.unit, "threshold_pct": args.value})
    elif action == "feedback":
        result = client.call("GET", "/admin/feedback")
    elif action == "triage":
        result = client.call("PATCH", f"/admin/feedback/{args.feedback_id}", {"triage_status": args.status, "note": args.note})
    elif action == "audit":
        result = client.call("GET", "/admin/audit?limit=50")
    elif action == "quality":
        result = client.call("GET", "/admin/quality")
    else:
        raise SystemExit(f"unknown admin action {action}")
    print(json.dumps(result, indent=2, ensure_ascii=False))


def build_parser() -> argparse.ArgumentParser:
    """The ``rfa`` command-line parser and its subcommands."""
    parser = argparse.ArgumentParser(prog="rfa", description="RFA backend command line")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("api", help="run the HTTP API")
    p.add_argument("--host", default="0.0.0.0")  # noqa: S104 - container network only
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(fn=cmd_api)
    sub.add_parser("worker", help="run the assistant job worker").set_defaults(fn=cmd_worker)
    sub.add_parser("scheduler", help="run the scheduler").set_defaults(fn=cmd_scheduler)
    sub.add_parser("migrate", help="apply migrations and register the manifest").set_defaults(fn=cmd_migrate)
    p = sub.add_parser("generate", help="write a synthetic export drop")
    p.add_argument("--out")
    p.add_argument("--seed", type=int)
    p.add_argument("--units", type=int, default=50)
    p.add_argument("--date", help="drop folder name (YYYY-MM-DD)")
    p.set_defaults(fn=cmd_generate)
    p = sub.add_parser("ingest", help="run one ingestion")
    p.add_argument("--force", action="store_true")
    p.set_defaults(fn=cmd_ingest)
    p = sub.add_parser("create-user", help="create or reset an account directly in the database")
    p.add_argument("--username", required=True)
    p.add_argument("--role", required=True, choices=["analyst", "leader", "admin"])
    p.add_argument("--units", help="comma-separated unit ids")
    p.add_argument("--password-file")
    p.add_argument("--password-stdin", action="store_true")
    p.add_argument("--no-force-change", action="store_true", help="do not force a change at first sign-in")
    p.set_defaults(fn=cmd_create_user)
    sub.add_parser("create-probe-user", help="create the availability probe account").set_defaults(fn=cmd_create_probe)
    p = sub.add_parser("seed-demo", help="create demo accounts (not in prod)")
    p.add_argument("--out", default="secrets/demo-accounts.txt")
    p.set_defaults(fn=cmd_seed_demo)
    p = sub.add_parser("restore-deletions", help="re-apply the deletion log after a restore")
    p.add_argument("--log")
    p.set_defaults(fn=cmd_restore_deletions)
    p = sub.add_parser("admin", help="admin client over the API")
    p.add_argument(
        "action",
        choices=[
            "users",
            "create-user",
            "assign",
            "deactivate",
            "thresholds",
            "set-threshold",
            "feedback",
            "triage",
            "audit",
            "quality",
        ],
    )
    p.add_argument("--username")
    p.add_argument("--role", choices=["analyst", "leader", "admin"])
    p.add_argument("--units")
    p.add_argument("--user-id")
    p.add_argument("--unit")
    p.add_argument("--value", type=float)
    p.add_argument("--feedback-id")
    p.add_argument("--status", choices=["triaged", "regression_case", "dismissed"])
    p.add_argument("--note")
    p.set_defaults(fn=cmd_admin)
    return parser


def main(argv: list[str] | None = None) -> None:
    """Entry point of the ``rfa`` command."""
    args = build_parser().parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
