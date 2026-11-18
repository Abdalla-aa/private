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

from rfa_contracts import CalibrationRow, ForecastRequest, ForecastResponse, SeriesPoint

from rfa.ai.cards import forecast_card_id, forecast_values, render_forecast_card
from rfa.config import Settings
from rfa.db import Conn, Database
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
    """One unit's 12-month forecast with its provenance; views select a horizon and compute flags at read time."""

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
        """The evidence id of this forecast's card, as cited by answers (FC)."""
        return forecast_card_id(self.unit_id, self.as_of, self.run_id)

    def values(self) -> dict[str, float]:
        """The forecast values an answer may quote, keyed for the numeric-grounding check."""
        return forecast_values(self.quantiles)

    def points(self, horizon: int) -> list[dict[str, Any]]:
        """The forecast points up to ``horizon`` months ahead."""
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
        """Threshold and large-movement flags at ``horizon``, from the current threshold."""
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
        """The forecast card in English or Arabic, as shown to the model."""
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


@dataclass
class _UnitSeries:
    """What every forecast for a unit needs from the current snapshot."""

    unit_id: str
    version: str
    series: list[dict[str, Any]]
    threshold: float
    as_of_date: date
    as_of: str
    last_actual: float


class ForecastingService:
    """Serves forecasts from the cache, the forecast service or the labelled fallback (FR-04)."""

    def __init__(self, settings: Settings, client: ForecastServiceClient) -> None:
        self.settings = settings
        self.client = client

    def get(
        self, db: Database, scope: list[str] | None, unit_id: str, *, timeout_s: float | None = None, use_cache: bool = True
    ) -> ForecastResult:
        """The unit's forecast for the current snapshot.

        Served from the cache when possible; otherwise from the forecast service within ``timeout_s``, or as the
        labelled seasonal-naive fallback when the service is unavailable. Fallbacks are never cached.
        """
        with db.tx(scope) as conn:
            unit = self._unit_series(conn, unit_id)
            if use_cache and (hit := self._from_cache(conn, unit)) is not None:
                return hit
            calibration = data_repo.calibration_rows(conn, unit.version, self.settings.forecast_policy)
        values = [float(r["readiness_pct"]) for r in unit.series]
        if len(values) < 24:
            raise ProblemError(422, "insufficient_history", f"{len(values)} months; at least 24 are required")
        started = time.perf_counter()
        response = self._call_service(unit, calibration, timeout_s)
        result = self._result(unit, values, response, started)
        if not result.fallback:
            with db.tx(scope) as conn:
                result.run_id = data_repo.store_forecast(
                    conn, self._cache_row(unit, result), self.settings.forecast_cache_ttl_h
                )
        return result

    def _unit_series(self, conn: Conn, unit_id: str) -> _UnitSeries:
        """The unit's readiness history and effective threshold in the current snapshot."""
        snap = data_repo.current_snapshot(conn)
        if snap is None:
            raise ProblemError(503, "db_unavailable", "no published data snapshot yet")
        version = snap["snapshot_version"]
        series = data_repo.readiness_series(conn, unit_id, version)
        if not series:
            raise not_found("unit_not_found", "unit")
        threshold = data_repo.effective_threshold(conn, unit_id, self.settings.default_threshold_pct)
        as_of_date: date = series[-1]["reporting_month"]
        return _UnitSeries(unit_id, version, series, threshold, as_of_date, _ym(as_of_date), float(series[-1]["readiness_pct"]))

    def _from_cache(self, conn: Conn, unit: _UnitSeries) -> ForecastResult | None:
        """The cached forecast for this unit, snapshot, policy and release, if there is one."""
        s = self.settings
        cached = data_repo.cached_forecast(conn, unit.unit_id, unit.as_of_date, unit.version, s.forecast_policy, s.manifest_id)
        if cached is None:
            return None
        return ForecastResult(
            unit_id=unit.unit_id,
            as_of=unit.as_of,
            snapshot_version=unit.version,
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
            last_actual=unit.last_actual,
            threshold=unit.threshold,
            duration_ms=cached["duration_ms"],
            cv_mae=cached["cv_mae"] or {},
        )

    def _call_service(
        self, unit: _UnitSeries, calibration: list[dict[str, Any]], timeout_s: float | None
    ) -> ForecastResponse | None:
        """Ask the forecast service; None means use the fallback (service unavailable or snapshot not calibrated)."""
        if len(calibration) != 12:
            log.warning("no calibration rows for snapshot; using fallback", extra={"snapshot": unit.version})
            return None
        request = ForecastRequest(
            request_id=uuid.uuid4().hex[:16],
            unit_id=unit.unit_id,
            as_of=unit.as_of,
            horizon=12,
            policy="auto-cv-v2",
            snapshot_version=unit.version,
            series=[SeriesPoint(month=_ym(r["reporting_month"]), value=float(r["readiness_pct"])) for r in unit.series[-240:]],
            calibration=[CalibrationRow(h=r["h"], q10=r["q10"], q90=r["q90"]) for r in calibration],
        )
        try:
            return self.client.forecast(request, timeout_s=timeout_s or self.settings.forecast_timeout_s)
        except ForecastUnavailable as exc:
            log.warning("forecast service unavailable; using fallback", extra={"reason": str(exc)})
            return None
        except InsufficientHistory as exc:
            raise ProblemError(422, "insufficient_history", str(exc)) from exc

    def _result(
        self, unit: _UnitSeries, values: list[float], response: ForecastResponse | None, started: float
    ) -> ForecastResult:
        """A fresh (cache-miss) result from the service response, or the seasonal-naive fallback."""
        if response is not None:
            fallback = False
            quantiles = response.quantiles.model_dump()
            model_used, model_spec, band = response.model_used, response.model_spec, response.band_method
            short, clipped, cv_mae = response.short_history, response.clipped, response.cv_mae
        else:
            fallback = True
            quantiles = seasonal_naive_fallback(values)
            model_used, model_spec, band = "seasonal_naive", "SNAIVE(12) fallback", "seasonal_differences"
            short, clipped, cv_mae = len(values) < 36, False, {}
        return ForecastResult(
            unit_id=unit.unit_id,
            as_of=unit.as_of,
            snapshot_version=unit.version,
            policy=self.settings.forecast_policy,
            manifest_id=self.settings.manifest_id,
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
            last_actual=unit.last_actual,
            threshold=unit.threshold,
            duration_ms=round((time.perf_counter() - started) * 1000),
            cv_mae=cv_mae,
        )

    def _cache_row(self, unit: _UnitSeries, result: ForecastResult) -> dict[str, Any]:
        """The cache entry for a successful service forecast."""
        return {
            "unit_id": unit.unit_id,
            "as_of": unit.as_of_date,
            "snapshot_version": unit.version,
            "policy_version": self.settings.forecast_policy,
            "manifest_id": self.settings.manifest_id,
            "model_used": result.model_used,
            "model_spec": result.model_spec,
            "band_method": result.band_method,
            "quantiles": result.quantiles,
            "history_months": result.history_months,
            "short_history": result.short_history,
            "fallback": False,
            "clipped": result.clipped,
            "cv_mae": result.cv_mae,
            "duration_ms": result.duration_ms,
        }
