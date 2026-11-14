"""Per-snapshot forecast calibration and cache pre-warm (run by the scheduler after each publish)."""

from __future__ import annotations

import logging
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from rfa_contracts import CalibrationRequest, SeriesPoint, UnitSeries

from rfa.config import Settings
from rfa.db import Database
from rfa.forecasting.client import ForecastServiceClient
from rfa.services.forecasting import ForecastingService

log = logging.getLogger(__name__)
PROBE_UNIT = "U99"


def calibrate_snapshot(
    settings: Settings, db: Database, client: ForecastServiceClient, snapshot_version: str | None = None
) -> dict[str, Any]:
    """Compute the 12 calibration rows for a snapshot (the current one by default) and store them."""
    started = time.perf_counter()
    with db.tx() as conn:
        if snapshot_version is None:
            row = conn.execute("SELECT snapshot_version FROM data_snapshot WHERE is_current").fetchone()
            if row is None:
                return {"status": "skipped", "reason": "no snapshot"}
            snapshot_version = row["snapshot_version"]
        rows = conn.execute(
            """SELECT unit_id, to_char(reporting_month, 'YYYY-MM') AS month, readiness_pct::float8 AS value
                 FROM readiness_monthly WHERE snapshot_version = %s AND unit_id <> %s
                ORDER BY unit_id, reporting_month""",
            (snapshot_version, PROBE_UNIT),
        ).fetchall()
    series: dict[str, list[SeriesPoint]] = {}
    for r in rows:
        series.setdefault(r["unit_id"], []).append(SeriesPoint(month=r["month"], value=r["value"]))
    units = [UnitSeries(unit_id=u, series=pts[-240:]) for u, pts in series.items() if len(pts) >= 24]
    if not units:
        return {"status": "skipped", "reason": "no unit with 24 months"}
    response = client.calibrate(
        CalibrationRequest(request_id=uuid.uuid4().hex[:16], snapshot_version=snapshot_version, units=units)
    )
    with db.tx() as conn:
        conn.execute(
            "DELETE FROM forecast_calibration WHERE snapshot_version = %s AND policy_version = %s",
            (snapshot_version, response.policy),
        )
        for cal in response.rows:
            conn.execute(
                """INSERT INTO forecast_calibration (snapshot_version, policy_version, h, q10, q90, n_residuals, members)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (snapshot_version, response.policy, cal.h, cal.q10, cal.q90, response.n_residuals, response.members),
            )
    return {
        "status": "ok",
        "snapshot_version": snapshot_version,
        "members": response.members,
        "n_residuals": response.n_residuals,
        "seconds": round(time.perf_counter() - started, 1),
    }


def prewarm(settings: Settings, db: Database, forecasting: ForecastingService, workers: int = 2) -> dict[str, Any]:
    """Compute and cache one forecast per unit so the first dashboard reads are cache hits."""
    started = time.perf_counter()
    with db.tx() as conn:
        units = [
            r["unit_id"]
            for r in conn.execute(
                """SELECT DISTINCT r.unit_id FROM readiness_monthly r
                 JOIN data_snapshot s ON s.snapshot_version = r.snapshot_version AND s.is_current
                 JOIN unit u ON u.id = r.unit_id AND u.is_active
                ORDER BY r.unit_id"""
            ).fetchall()
        ]

    def one(unit_id: str) -> str:
        try:
            result = forecasting.get(db, None, unit_id, use_cache=False, timeout_s=30.0)
            return "fallback" if result.fallback else "ok"
        except Exception as exc:  # noqa: BLE001 - pre-warm is best effort; the API computes on demand
            log.warning("prewarm failed", extra={"unit": unit_id, "error": str(exc)})
            return "error"

    with ThreadPoolExecutor(max_workers=workers) as pool:
        outcomes = list(pool.map(one, units))
    return {
        "status": "ok",
        "units": len(units),
        "ok": outcomes.count("ok"),
        "fallback": outcomes.count("fallback"),
        "error": outcomes.count("error"),
        "seconds": round(time.perf_counter() - started, 1),
    }
