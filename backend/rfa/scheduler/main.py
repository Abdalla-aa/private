"""The ``scheduler`` container: APScheduler with ingestion (02:00, retried 02:30 and 03:00), purge (03:30),
reaper (every 30 s), probe (every 60 s) and a calibration check (every 10 min). Ingestion also runs at start-up when
no snapshot exists yet, so a fresh stack becomes usable without waiting for the night, and when the embedding model
changed since the current snapshot, so a model switch needs only a restart."""

from __future__ import annotations

import logging
import os
import signal
from collections.abc import Callable
from pathlib import Path

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from prometheus_client import start_http_server

from rfa.ai.factory import make_embedder
from rfa.config import get_settings
from rfa.db import Database
from rfa.forecasting.client import ForecastServiceClient
from rfa.ingestion.pipeline import current_snapshot_needs_embedding
from rfa.logs import configure_logging
from rfa.scheduler import jobs

log = logging.getLogger("rfa.scheduler")
TICK = Path(os.environ.get("RFA_SCHEDULER_TICK", "/tmp/rfa-scheduler-tick"))  # noqa: S108


def build_deps() -> jobs.SchedulerDeps:
    """Create the scheduler's dependencies from the settings and open its pools."""
    s = get_settings()
    deps = jobs.SchedulerDeps(
        settings=s,
        ingest_db=Database(s.dsn("ingest"), name="ingest", max_size=3),
        retention_db=Database(s.dsn("retention"), name="retention", max_size=1),
        scheduler_db=Database(s.dsn("scheduler"), name="scheduler", max_size=2),
        embedder=make_embedder(s),
        forecast_client=ForecastServiceClient(s.forecast_url, s.secret("internal_token"), timeout_s=30),
    )
    for db in (deps.ingest_db, deps.retention_db, deps.scheduler_db):
        db.open(wait=False)
    return deps


def _safe(name: str, fn: Callable[..., object], *args: object, **kwargs: object) -> object:
    """Run one scheduled job; log and swallow its failure so the scheduler keeps running, and mark the tick."""
    try:
        return fn(*args, **kwargs)
    except Exception:
        log.exception("scheduled job failed", extra={"job": name})
        return None
    finally:
        TICK.touch()


def main() -> None:
    """Run the scheduler loop with its metrics endpoint until stopped."""
    settings = get_settings()
    configure_logging(settings.log_level)
    start_http_server(int(os.environ.get("RFA_SCHEDULER_METRICS_PORT", "9102")))
    deps = build_deps()
    scheduler = BlockingScheduler(timezone=os.environ.get("TZ", "Asia/Dubai"))
    hour = settings.ingest_cron_hour
    for minute_offset in (0, 30, 60):  # 02:00, retries 02:30 and 03:00 (a no-op when nothing is new)
        h, m = hour + minute_offset // 60, minute_offset % 60
        scheduler.add_job(
            _safe,
            CronTrigger(hour=h, minute=m),
            args=("ingest", jobs.ingest, deps),
            id=f"ingest-{h:02d}{m:02d}",
            max_instances=1,
            coalesce=True,
        )
    scheduler.add_job(
        _safe,
        CronTrigger(hour=settings.purge_cron_hour, minute=settings.purge_cron_minute),
        args=("purge", jobs.purge, deps),
        id="purge",
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(_safe, "interval", seconds=30, args=("reap", jobs.reap, deps), id="reaper", max_instances=1)
    scheduler.add_job(
        _safe, "interval", seconds=settings.probe_interval_s, args=("probe", jobs.probe, deps), id="probe", max_instances=1
    )
    scheduler.add_job(
        _safe,
        "interval",
        minutes=10,
        args=("calibration", jobs.ensure_calibrated, deps),
        id="calibration-check",
        max_instances=1,
    )
    scheduler.add_job(_safe, "date", args=("startup-ingest", _startup_ingest, deps), id="startup-ingest")
    signal.signal(signal.SIGTERM, lambda *_: scheduler.shutdown(wait=False))
    log.info("scheduler started")
    TICK.touch()
    scheduler.start()


def _startup_ingest(deps: jobs.SchedulerDeps) -> None:
    """Ingest now when there is no snapshot yet, or when the embedding model changed since the current one."""
    with deps.ingest_db.tx() as conn:
        has_snapshot = conn.execute("SELECT 1 FROM data_snapshot WHERE is_current").fetchone() is not None
        stale = has_snapshot and current_snapshot_needs_embedding(conn, deps.embedder.name)
    if not has_snapshot:
        log.info("no snapshot yet: running the first ingestion now")
        jobs.ingest(deps)
    elif stale:
        log.info("embedding model changed: embedding the current snapshot again", extra={"model": deps.embedder.name})
        jobs.ingest(deps)
    else:
        jobs.ensure_calibrated(deps)


if __name__ == "__main__":
    main()
