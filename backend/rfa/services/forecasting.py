"""Forecast orchestration (FR-04, FR-05): cache, the forecast service, the labelled fallback and read-time flags.

One cache entry per (unit, as_of, snapshot, policy, manifest) holds all 12 months; the horizon only selects a view.
Flags are computed on every read from the current threshold and are never cached. A fallback result is labelled
``fallback: true`` and is not cached, so the next request tries the service again.
"""

from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from rfa_contracts import CalibrationRow, ForecastRequest, SeriesPoint

from rfa.ai.cards import forecast_card_id, forecast_values, render_forecast_card
from rfa.config import Settings
from rfa.db import Database
from rfa.errors import ProblemError, not_found
from rfa.forecasting.client import (
    ForecastServiceClient,
    ForecastUnavailable,
    InsufficientHistory,
    compute_flags,
    seasonal_naive_fallback,
)
from rfa.repositories import data as data_repo

log = logging.getLogger(__name__)


def _ym(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def _add_months(ym: str, k: int) -> str:
    year, month = map(int, ym.split("-"))
    total = year * 12 + month - 1 + k
    return f"{total // 12:04d}-{total % 12 + 1:02d}"


@dataclass
class ForecastResult:
    unit_id: str
    as_of: str
    snapshot_version: str
    policy: str
    manifest_id: str
    model_used: str
    model_spec: str
    band_method: str
    quantiles: dict[str, list[float]]
    history_months: int
    short_history: bool
    fallback: bool
    clipped: bool
    run_id: str
    cache: str
    last_actual: float
    threshold: float
    duration_ms: int = 0
    cv_mae: dict[str, float] = field(default_factory=dict)

    @property
    def card_id(self) -> str:
        return forecast_card_id(self.unit_id, self.as_of, self.run_id)

    def values(self) -> dict[str, float]:
        return forecast_values(self.quantiles)

    def points(self, horizon: int) -> list[dict[str, Any]]:
        return [
            {
                "month": _add_months(self.as_of, k + 1),
                "p10": round(self.quantiles["p10"][k], 2),
                "p50": round(self.quantiles["p50"][k], 2),
                "p90": round(self.quantiles["p90"][k], 2),
            }
            for k in range(horizon)
        ]

    def flags(self, horizon: int, large_movement_points: float) -> list[str]:
        k = horizon - 1
        return list(
            compute_flags(
                p10=self.quantiles["p10"][k],
                p90=self.quantiles["p90"][k],
                p50_h1=self.quantiles["p50"][0],
                last_actual=self.last_actual,
                threshold=self.threshold,
                large_movement_points=large_movement_points,
            )
        )

    def card(self, language: str) -> str:
        return render_forecast_card(
            unit_id=self.unit_id,
            as_of=self.as_of,
            policy=self.policy,
            model_spec=self.model_spec,
            values=self.values(),
            last_actual=self.last_actual,
            threshold=self.threshold,
            fallback=self.fallback,
            language=language,
        )


class ForecastingService:
    def __init__(self, settings: Settings, client: ForecastServiceClient) -> None:
        self.settings = settings
        self.client = client

    def get(
        self, db: Database, scope: list[str] | None, unit_id: str, *, timeout_s: float | None = None, use_cache: bool = True
    ) -> ForecastResult:
        s = self.settings
        with db.tx(scope) as conn:
            snap = data_repo.current_snapshot(conn)
            if snap is None:
                raise ProblemError(503, "db_unavailable", "no published data snapshot yet")
            version = snap["snapshot_version"]
            series = data_repo.readiness_series(conn, unit_id, version)
            if not series:
                raise not_found("unit_not_found", "unit")
            threshold = data_repo.effective_threshold(conn, unit_id, s.default_threshold_pct)
            as_of_date: date = series[-1]["reporting_month"]
            as_of = _ym(as_of_date)
            last_actual = float(series[-1]["readiness_pct"])
            if use_cache:
                cached = data_repo.cached_forecast(conn, unit_id, as_of_date, version, s.forecast_policy, s.manifest_id)
                if cached is not None:
                    return ForecastResult(
                        unit_id=unit_id,
                        as_of=as_of,
                        snapshot_version=version,
                        policy=cached["policy_version"],
                        manifest_id=cached["manifest_id"],
                        model_used=cached["model_used"],
                        model_spec=cached["model_spec"],
                        band_method=cached["band_method"],
                        quantiles=cached["quantiles"],
                        history_months=cached["history_months"],
                        short_history=cached["short_history"],
                        fallback=cached["fallback"],
                        clipped=cached["clipped"],
                        run_id=str(cached["id"]),
                        cache="hit",
                        last_actual=last_actual,
                        threshold=threshold,
                        duration_ms=cached["duration_ms"],
                        cv_mae=cached["cv_mae"] or {},
                    )
            calibration = data_repo.calibration_rows(conn, version, s.forecast_policy)

        values = [float(r["readiness_pct"]) for r in series]
        if len(values) < 24:
            raise ProblemError(422, "insufficient_history", f"{len(values)} months; at least 24 are required")
        started = time.perf_counter()
        fallback = False
        response = None
        if len(calibration) == 12:
            request = ForecastRequest(
                request_id=uuid.uuid4().hex[:16],
                unit_id=unit_id,
                as_of=as_of,
                horizon=12,
                policy="auto-cv-v2",
                snapshot_version=version,
                series=[SeriesPoint(month=_ym(r["reporting_month"]), value=float(r["readiness_pct"])) for r in series[-240:]],
                calibration=[CalibrationRow(h=r["h"], q10=r["q10"], q90=r["q90"]) for r in calibration],
            )
            try:
                response = self.client.forecast(request, timeout_s=timeout_s or s.forecast_timeout_s)
            except ForecastUnavailable as exc:
                log.warning("forecast service unavailable; using fallback", extra={"reason": str(exc)})
            except InsufficientHistory as exc:
                raise ProblemError(422, "insufficient_history", str(exc)) from exc
        else:
            log.warning("no calibration rows for snapshot; using fallback", extra={"snapshot": version})
        if response is not None:
            quantiles = response.quantiles.model_dump()
            model_used, model_spec, band = response.model_used, response.model_spec, response.band_method
            short, clipped, cv_mae = response.short_history, response.clipped, response.cv_mae
        else:
            fallback = True
            quantiles = seasonal_naive_fallback(values)
            model_used, model_spec, band = "seasonal_naive", "SNAIVE(12) fallback", "seasonal_differences"
            short, clipped, cv_mae = len(values) < 36, False, {}
        duration_ms = round((time.perf_counter() - started) * 1000)
        result = ForecastResult(
            unit_id=unit_id,
            as_of=as_of,
            snapshot_version=version,
            policy=s.forecast_policy,
            manifest_id=s.manifest_id,
            model_used=model_used,
            model_spec=model_spec,
            band_method=band,
            quantiles=quantiles,
            history_months=len(values),
            short_history=short,
            fallback=fallback,
            clipped=clipped,
            run_id=uuid.uuid4().hex,
            cache="miss",
            last_actual=last_actual,
            threshold=threshold,
            duration_ms=duration_ms,
            cv_mae=cv_mae,
        )
        if not fallback:
            with db.tx(scope) as conn:
                result.run_id = data_repo.store_forecast(
                    conn,
                    {
                        "unit_id": unit_id,
                        "as_of": as_of_date,
                        "snapshot_version": version,
                        "policy_version": s.forecast_policy,
                        "manifest_id": s.manifest_id,
                        "model_used": model_used,
                        "model_spec": model_spec,
                        "band_method": band,
                        "quantiles": quantiles,
                        "history_months": len(values),
                        "short_history": short,
                        "fallback": False,
                        "clipped": clipped,
                        "cv_mae": cv_mae,
                        "duration_ms": duration_ms,
                    },
                    s.forecast_cache_ttl_h,
                )
        return result
