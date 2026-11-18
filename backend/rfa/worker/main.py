"""The ``worker`` container: N threads, each claiming and processing one job at a time (N = RFA_JOB_MAX_ACTIVE)."""

from __future__ import annotations

import logging
import os
import signal
import socket
import threading
import time
from pathlib import Path

from prometheus_client import start_http_server

from rfa.ai.factory import make_embedder, make_llm
from rfa.config import get_settings
from rfa.db import Database
from rfa.forecasting.client import ForecastServiceClient
from rfa.logs import configure_logging
from rfa.services.forecasting import ForecastingService
from rfa.worker.processor import JobProcessor

log = logging.getLogger("rfa.worker")
HEARTBEAT = Path(os.environ.get("RFA_WORKER_HEARTBEAT", "/tmp/rfa-worker-heartbeat"))  # noqa: S108


def main() -> None:
    """Run the worker loop: claim and process jobs until stopped, with a heartbeat file for the health check."""
    settings = get_settings()
    configure_logging(settings.log_level)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    start_http_server(int(os.environ.get("RFA_WORKER_METRICS_PORT", "9101")))

    db = Database(settings.dsn("worker"), name="worker", min_size=1, max_size=settings.job_max_active + 2)
    db.open(wait=False)
    client = ForecastServiceClient(
        settings.forecast_url, settings.secret("internal_token"), timeout_s=settings.forecast_timeout_s
    )
    forecasting = ForecastingService(settings, client)
    embedder = make_embedder(settings)
    host = socket.gethostname()

    def loop(slot: int) -> None:
        processor = JobProcessor(settings, db, forecasting, embedder, make_llm(settings), f"{host}-{slot}")
        while not stop.is_set():
            try:
                busy = processor.run_once()
            except Exception:
                log.exception("worker slot error")
                busy = False
            HEARTBEAT.touch()
            if not busy:
                stop.wait(settings.worker_poll_s)

    threads = [threading.Thread(target=loop, args=(i,), daemon=True) for i in range(settings.job_max_active)]
    for t in threads:
        t.start()
    log.info(
        "worker started",
        extra={"slots": settings.job_max_active, "llm_mode": settings.llm_mode, "embed_mode": settings.embed_mode},
    )
    while not stop.is_set():
        HEARTBEAT.touch()
        time.sleep(1)
    for t in threads:
        t.join(timeout=50)  # let running jobs finish within their deadline
    db.close()
    log.info("worker stopped")


if __name__ == "__main__":
    main()
