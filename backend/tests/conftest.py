"""Shared fixtures.

Integration tests need PostgreSQL 16 with pgvector. Each test session creates a throw-away database, runs the real
bootstrap (``deploy/db/bootstrap.sql``) and the Alembic migrations, and drops the database at the end.
Connection settings: RFA_TEST_PGHOST (127.0.0.1), RFA_TEST_PGPORT (5432), RFA_TEST_PGUSER (postgres),
RFA_TEST_PGPASSWORD (empty). Without a reachable server, integration tests are skipped, unit tests still run.
"""

from __future__ import annotations

import os
import secrets
import subprocess
import uuid
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
ROLES = ("migrator", "api", "worker", "ingest", "retention", "scheduler")

PGHOST = os.environ.get("RFA_TEST_PGHOST", "127.0.0.1")
PGPORT = os.environ.get("RFA_TEST_PGPORT", "5432")
PGUSER = os.environ.get("RFA_TEST_PGUSER", "postgres")
PGPASSWORD = os.environ.get("RFA_TEST_PGPASSWORD", "")


def _super_dsn(dbname: str = "postgres") -> str:
    dsn = f"host={PGHOST} port={PGPORT} user={PGUSER} dbname={dbname} connect_timeout=3"
    return dsn + (f" password={PGPASSWORD}" if PGPASSWORD else "")


def _server_available() -> bool:
    try:
        with psycopg.connect(_super_dsn()) as conn:
            conn.execute("SELECT 1")
        return True
    except psycopg.Error:
        return False


@pytest.fixture(scope="session")
def pg_database(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, str]]:
    """Create, bootstrap and migrate a fresh database; yields its name and role passwords."""
    if not _server_available():
        pytest.skip("PostgreSQL is not reachable (set RFA_TEST_PG* to run integration tests)")
    dbname = f"rfa_test_{uuid.uuid4().hex[:8]}"
    passwords = {role: secrets.token_urlsafe(18) for role in ROLES}
    secrets_dir = tmp_path_factory.mktemp("secrets")
    for role, pw in passwords.items():
        (secrets_dir / f"db_{role}_password").write_text(pw)
    for name in ("hmac_pepper", "internal_token"):
        (secrets_dir / name).write_text(secrets.token_urlsafe(24))

    with psycopg.connect(_super_dsn(), autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{dbname}"')
    env = dict(
        os.environ,
        PGHOST=PGHOST,
        PGPORT=PGPORT,
        PGUSER=PGUSER,
        PGPASSWORD=PGPASSWORD,
        SECRETS_DIR=str(secrets_dir),
        RFA_DB_NAME=dbname,
    )
    subprocess.run(["bash", str(ROOT / "deploy/db/bootstrap.sh")], check=True, env=env, capture_output=True)

    os.environ.update(
        {
            "RFA_ENV": "test",
            "RFA_DB_HOST": PGHOST,
            "RFA_DB_PORT": PGPORT,
            "RFA_DB_NAME": dbname,
            "RFA_SECRETS_DIR": str(secrets_dir),
            "RFA_ARTIFACTS_DIR": str(tmp_path_factory.mktemp("artifacts")),
            "RFA_DELETION_LOG": str(tmp_path_factory.mktemp("backups") / "deletion-log.jsonl"),
            "RFA_COOKIE_SECURE": "false",
            "RFA_MANIFEST_ID": "rm-test",
            "RFA_LLM_MODE": "mock",
            "RFA_EMBED_MODE": "hashing",
        }
    )
    from rfa.config import get_settings

    get_settings.cache_clear()
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    command.upgrade(cfg, "head")
    try:
        yield {"dbname": dbname, **{f"pw_{k}": v for k, v in passwords.items()}}
    finally:
        get_settings.cache_clear()
        with psycopg.connect(_super_dsn(), autocommit=True) as conn:
            conn.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()",
                (dbname,),
            )
            conn.execute(f'DROP DATABASE IF EXISTS "{dbname}"')


@pytest.fixture(scope="session")
def superuser_conn(pg_database: dict[str, str]) -> Iterator[psycopg.Connection[tuple[object, ...]]]:
    """Superuser connection to the test database (for assertions that must bypass RLS)."""
    with psycopg.connect(_super_dsn(pg_database["dbname"]), autocommit=True) as conn:
        yield conn


# ------------------------------------------------------------------ live forecast service and seeded data
import socket  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402

import httpx  # noqa: E402

TEST_UNITS = 8  # U01-U08 (+ the probe unit U99): enough for every regime, fast to ingest


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="session")
def forecast_url(pg_database: dict[str, str]) -> Iterator[str]:
    """Run the real forecast service (its own virtualenv) on a free port for the whole session."""
    python = os.environ.get("RFA_TEST_FORECAST_PYTHON", str(ROOT / "forecast/.venv/bin/python"))
    if not Path(python).exists():
        pytest.skip("forecast service virtualenv not found (set RFA_TEST_FORECAST_PYTHON)")
    port = _free_port()
    token = (Path(os.environ["RFA_SECRETS_DIR"]) / "internal_token").read_text()
    env = dict(os.environ, RFA_INTERNAL_TOKEN=token, PYTHONPATH=str(ROOT / "forecast"))
    proc = subprocess.Popen(
        [
            python,
            "-m",
            "uvicorn",
            "rfa_forecast.app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--workers",
            "1",
            "--log-level",
            "warning",
        ],
        env=env,
        cwd=str(ROOT / "forecast"),
        stdout=subprocess.DEVNULL,
        stderr=sys.stderr,
    )
    url = f"http://127.0.0.1:{port}"
    for _ in range(300):  # up to ~30 s: a cold start imports statsmodels, pandas and NumPy
        try:
            if httpx.get(url + "/health", timeout=0.5).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.1)
    else:
        proc.terminate()
        pytest.fail("forecast service did not start")
    os.environ["RFA_FORECAST_URL"] = url
    from rfa.config import get_settings

    get_settings.cache_clear()
    try:
        yield url
    finally:
        proc.terminate()
        proc.wait(timeout=10)


@pytest.fixture(scope="session")
def seeded(pg_database: dict[str, str], forecast_url: str) -> dict[str, object]:
    """Generate a small synthetic drop, ingest it, index the documents, calibrate and pre-warm."""
    from rfa.ai.embed import HashingEmbedder
    from rfa.config import get_settings
    from rfa.db import Database
    from rfa.forecasting.client import ForecastServiceClient
    from rfa.ingestion.generator import generate
    from rfa.ingestion.pipeline import IngestionPipeline, index_documents
    from rfa.services.calibration import calibrate_snapshot, prewarm
    from rfa.services.forecasting import ForecastingService

    settings = get_settings()
    generate(settings.generator_seed, n_units=TEST_UNITS).write(settings.artifacts_dir / "raw", "2026-11-01")
    db = Database(settings.dsn("ingest"), name="ingest-test", max_size=3)
    db.open()
    embedder = HashingEmbedder()
    report = IngestionPipeline(settings, db, embedder).run(request_id="test-seed")
    docs = index_documents(settings, db, embedder)
    client = ForecastServiceClient(settings.forecast_url, settings.secret("internal_token"), timeout_s=30)
    calibration = calibrate_snapshot(settings, db, client)
    warm = prewarm(settings, db, ForecastingService(settings, client))
    db.close()
    return {"report": report, "documents": docs, "calibration": calibration, "prewarm": warm}


# ------------------------------------------------------------------ API, users and an in-process worker
PASSWORD = "Correct-Horse-Battery-9"
USERS = {
    # username: (role, units, must_change)
    "ana.one": ("analyst", ["U01", "U02", "U05"], False),
    "ana.two": ("analyst", ["U01", "U02", "U05"], False),
    "ana.three": ("analyst", ["U03"], False),
    "ana.four": ("analyst", ["U04"], False),
    "ana.five": ("analyst", ["U04"], False),
    "ana.six": ("analyst", ["U04"], False),
    "lead.one": ("leader", ["U01"], False),
    "adm.one": ("admin", [], False),
    "new.user": ("analyst", ["U06"], True),
}


@pytest.fixture(scope="session")
def users(seeded: dict[str, object]) -> dict[str, str]:
    """Create the test accounts (direct repository calls, like `rfa create-user`)."""
    from rfa.config import get_settings
    from rfa.db import Database
    from rfa.repositories import users as user_repo
    from rfa.security.passwords import PasswordHasher

    settings = get_settings()
    db = Database(settings.dsn("api"), name="api-seed", max_size=1)
    db.open()
    hasher = PasswordHasher()
    ids: dict[str, str] = {}
    try:
        password_hash = hasher.hash(PASSWORD)
        with db.tx() as conn:
            for username, (role, units, must_change) in USERS.items():
                user_id = user_repo.create(
                    conn, username=username, password_hash=password_hash, role=role, must_change_password=must_change
                )
                user_repo.set_assignments(conn, user_id, units)
                ids[username] = str(user_id)
    finally:
        db.close()
    return ids


@pytest.fixture(scope="session")
def app(users: dict[str, str]):  # type: ignore[no-untyped-def]
    from fastapi.testclient import TestClient

    from rfa.api.app import create_app
    from rfa.config import get_settings

    get_settings.cache_clear()
    application = create_app(get_settings())
    with TestClient(application) as client:  # runs the lifespan once for the session
        yield application, client


class Session:
    """A signed-in browser session: cookie jar + CSRF token."""

    def __init__(self, application, username: str, password: str = PASSWORD) -> None:  # type: ignore[no-untyped-def]
        from fastapi.testclient import TestClient

        self.client = TestClient(application)
        res = self.client.post("/api/v1/auth/login", json={"username": username, "password": password})
        assert res.status_code == 200, res.text
        self.csrf = res.json()["csrf_token"]
        self.username = username

    def get(self, path: str, **kw):  # type: ignore[no-untyped-def]
        return self.client.get("/api/v1" + path, **kw)

    def send(self, method: str, path: str, json=None, headers=None):  # type: ignore[no-untyped-def]
        h = {"X-CSRF-Token": self.csrf, **(headers or {})}
        return self.client.request(method, "/api/v1" + path, json=json, headers=h)

    def post(self, path: str, json=None, headers=None):  # type: ignore[no-untyped-def]
        return self.send("POST", path, json, headers)


@pytest.fixture
def login(app):  # type: ignore[no-untyped-def]
    application, _ = app
    return lambda username, password=PASSWORD: Session(application, username, password)


@pytest.fixture(scope="session")
def worker(seeded: dict[str, object]):  # type: ignore[no-untyped-def]
    """Process queued jobs in-process with the real pipeline and the deterministic mock model."""
    from rfa.ai.embed import HashingEmbedder
    from rfa.ai.llm import MockChat
    from rfa.config import get_settings
    from rfa.db import Database
    from rfa.forecasting.client import ForecastServiceClient
    from rfa.services.forecasting import ForecastingService
    from rfa.worker.processor import JobProcessor

    settings = get_settings()
    db = Database(settings.dsn("worker"), name="worker-test", max_size=3)
    db.open()
    client = ForecastServiceClient(settings.forecast_url, settings.secret("internal_token"), timeout_s=10)
    processor = JobProcessor(
        settings, db, ForecastingService(settings, client), HashingEmbedder(), MockChat(delay_s=0), "test-worker"
    )

    def drain() -> int:
        n = 0
        while processor.run_once():
            n += 1
        return n

    processor.drain = drain  # type: ignore[attr-defined]
    yield processor
    db.close()
