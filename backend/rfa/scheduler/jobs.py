"""Time-based work run by the ``scheduler`` container (ADR-14): ingestion, calibration and pre-warm, the nightly
retention purge, the stale-job reaper and the availability probe. None of them depends on the LLM being up."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any

import httpx

from rfa.ai.embed import Embedder
from rfa.config import Settings
from rfa.db import Database
from rfa.forecasting.client import ForecastServiceClient
from rfa.ingestion.pipeline import IngestionPipeline, index_documents
from rfa.metrics import INGEST_RUNS, PROBE, PROBE_LAST_RUN, PROBE_SUCCESS
from rfa.repositories import ops
from rfa.services.calibration import calibrate_snapshot, prewarm
from rfa.services.forecasting import ForecastingService

log = logging.getLogger(__name__)
PROBE_UNIT = "U99"
# One ingestion at a time: the nightly runs, the start-up run and `rfa ingest` all take this advisory lock, because
# two runs would share the staging table and the document index.
INGEST_LOCK_KEY = 0x52464149


@dataclass
class SchedulerDeps:
    """The scheduler's database pools (one role each), embedder and forecast client."""

    settings: Settings
    ingest_db: Database
    retention_db: Database
    scheduler_db: Database
    embedder: Embedder
    forecast_client: ForecastServiceClient


def ingest(deps: SchedulerDeps, *, force: bool = False) -> dict[str, Any]:
    """Index documents and ingest new exports; on publish, calibrate the snapshot and pre-warm the forecast cache.

    Returns at once with status ``skipped`` when another ingestion holds the lock.
    """
    with deps.ingest_db.advisory_lock(INGEST_LOCK_KEY) as taken:
        if not taken:
            log.info("ingestion skipped: another run is in progress")
            return {"ingest": {"status": "skipped", "message": "another ingestion is running"}, "documents": {}}
        return _ingest_locked(deps, force=force)


def _ingest_locked(deps: SchedulerDeps, *, force: bool) -> dict[str, Any]:
    """The ingestion run itself, while holding the ingestion lock."""
    s = deps.settings
    docs = index_documents(s, deps.ingest_db, deps.embedder)
    report = IngestionPipeline(s, deps.ingest_db, deps.embedder).run(force=force)
    INGEST_RUNS.labels(report.status).inc()
    out: dict[str, Any] = {"ingest": report.__dict__, "documents": docs}
    if report.status == "published":
        try:
            out["calibration"] = calibrate_snapshot(s, deps.ingest_db, deps.forecast_client, report.snapshot_version)
            out["prewarm"] = prewarm(s, deps.ingest_db, ForecastingService(s, deps.forecast_client))
        except Exception as exc:  # noqa: BLE001 - forecasts fall back until the next run succeeds
            log.error("calibration or pre-warm failed", extra={"error": str(exc)})
            out["calibration"] = {"status": "failed", "error": str(exc)}
    log.info("ingestion run", extra={"status": report.status, "snapshot": report.snapshot_version, "detail": report.message})
    return out


def ensure_calibrated(deps: SchedulerDeps) -> dict[str, Any]:
    """Recover after a forecast-service outage during a publish: calibrate the current snapshot if needed."""
    with deps.ingest_db.tx() as conn:
        row = conn.execute(
            """SELECT s.snapshot_version, count(c.h) AS rows FROM data_snapshot s
                 LEFT JOIN forecast_calibration c ON c.snapshot_version = s.snapshot_version
                WHERE s.is_current GROUP BY s.snapshot_version"""
        ).fetchone()
    if row is None or row["rows"] == 12:
        return {"status": "ok"}
    result = calibrate_snapshot(deps.settings, deps.ingest_db, deps.forecast_client, row["snapshot_version"])
    prewarm(deps.settings, deps.ingest_db, ForecastingService(deps.settings, deps.forecast_client))
    return result


def purge(deps: SchedulerDeps) -> dict[str, int]:
    """Nightly retention (E.4, NFR-10) as role rfa_retention."""
    s = deps.settings
    counts: dict[str, int] = {}
    with deps.retention_db.tx() as conn:

        def run(name: str, sql: str, params: tuple[Any, ...] = ()) -> None:
            counts[name] = conn.execute(sql, params).rowcount

        run(
            "jobs",
            """DELETE FROM assistant_job WHERE created_at < now() - make_interval(days => %s)
                       AND status IN ('succeeded', 'failed', 'cancelled')""",
            (s.retention_days_results,),
        )
        run("raw_outputs", "DELETE FROM assistant_result_raw WHERE expires_at < now()")
        run(
            "sessions",
            "DELETE FROM session WHERE absolute_expiry < now() - interval '1 day' OR revoked_at < now() - interval '1 day'",
        )
        run("idempotency", "DELETE FROM idempotency_record WHERE expires_at < now() - interval '1 day'")
        run("throttle", "DELETE FROM login_throttle WHERE updated_at < now() - interval '1 day'")
        run("forecast_cache", "DELETE FROM forecast_run WHERE expires_at < now()")
        run(
            "generation_samples",
            """DELETE FROM generation_sample WHERE id < (
                                         SELECT coalesce(min(id), 0) FROM (SELECT id FROM generation_sample
                                         ORDER BY id DESC LIMIT 1000) s)""",
        )
        keep = [
            r["snapshot_version"]
            for r in conn.execute(
                "SELECT snapshot_version FROM data_snapshot ORDER BY published_at DESC NULLS LAST LIMIT 3"
            ).fetchall()
        ]
        if keep:
            for table in (
                "readiness_monthly",
                "budget_monthly",
                "maintenance_monthly",
                "personnel_monthly",
                "snapshot_evidence",
                "forecast_calibration",
            ):
                run(f"old_{table}", f"DELETE FROM {table} WHERE snapshot_version <> ALL(%s)", (keep,))
            run(
                "orphan_cards",
                """DELETE FROM evidence_item e WHERE NOT EXISTS (
                                       SELECT 1 FROM snapshot_evidence s WHERE s.evidence_id = e.evidence_id)""",
            )
        ops.audit(
            conn,
            actor_ref="system:scheduler",
            action="retention.purge",
            object_type="database",
            object_id="nightly",
            request_id="purge",
            manifest_id=s.manifest_id,
            details=counts,
        )
    log.info("purge finished", extra=counts)
    return counts


def reap(deps: SchedulerDeps) -> int:
    """Fail running jobs whose worker stopped sending heartbeats; returns how many."""
    with deps.scheduler_db.tx() as conn:
        row = conn.execute("SELECT rfa_reap_jobs(%s) AS n", (deps.settings.reaper_stale_s,)).fetchone()
    reaped = int(row["n"]) if row else 0
    if reaped:
        log.warning("reaped stale jobs", extra={"count": reaped})
    return reaped


def probe(deps: SchedulerDeps) -> dict[str, Any]:
    """NFR-02: sign in as the probe account through the edge (TLS) and read U99's readiness."""
    s = deps.settings
    password = s.secret("probe_password", required=False)
    started = time.perf_counter()
    step, ok, detail = "login", False, ""
    if not password:
        step, detail = "config", "probe_password secret missing"
    else:
        try:
            with httpx.Client(base_url=s.probe_url, verify=s.probe_verify_tls, timeout=10.0) as client:
                res = client.post("/api/v1/auth/login", json={"username": "probe", "password": password})
                res.raise_for_status()
                step = "readiness"
                res = client.get(f"/api/v1/units/{PROBE_UNIT}/readiness", params={"months": 3})
                res.raise_for_status()
                step = "logout"
                csrf = client.get("/api/v1/auth/me").json()["csrf_token"]
                client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
                ok, step = True, ""
        except httpx.HTTPError as exc:
            detail = f"{exc.__class__.__name__}: {exc}"[:300]
    latency = round((time.perf_counter() - started) * 1000)
    with deps.scheduler_db.tx() as conn:
        ops.insert_probe(conn, success=ok, latency_ms=latency, step_failed=step or None, detail=detail or None)
    PROBE.labels("ok" if ok else "failed").inc()
    PROBE_SUCCESS.set(1 if ok else 0)
    PROBE_LAST_RUN.set_to_current_time()
    return {"success": ok, "latency_ms": latency, "step_failed": step or None}
