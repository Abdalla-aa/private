"""HTTP interface of the forecast service (I4).

``POST /v1/forecast``     one unit's series + the snapshot's 12 calibration rows -> 12 months of p10/p50/p90
``POST /v1/calibration``  all units' series -> the 12 calibration rows (called by the scheduler after a publish)
``GET  /health``          liveness/readiness
``GET  /metrics``         Prometheus metrics

Callers authenticate with the shared ``X-Internal-Token``; the service is only reachable on the internal network.
"""

from __future__ import annotations

import hmac
import logging
import os
import time
from collections.abc import Awaitable, Callable
from itertools import pairwise
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from rfa_contracts import (
    CalibrationRequest,
    CalibrationResponse,
    CalibrationRow,
    ForecastRequest,
    ForecastResponse,
)

from rfa_forecast import __version__
from rfa_forecast.models import BAND_METHOD, POLICY, InsufficientHistory, compute_calibration, forecast_unit

log = logging.getLogger("rfa_forecast")

COMPUTE = Histogram(
    "rfa_forecast_compute_seconds",
    "Model selection, fit and band per request",
    ["endpoint"],
    buckets=(0.1, 0.25, 0.5, 0.75, 1, 1.5, 2, 3, 5, 10, 30, 60, 120),
)
REQUESTS = Counter("rfa_forecast_requests_total", "Forecast service requests by outcome", ["endpoint", "outcome"])


def _internal_token() -> str:
    if os.environ.get("RFA_INTERNAL_TOKEN"):
        return os.environ["RFA_INTERNAL_TOKEN"].strip()
    path = Path(os.environ.get("RFA_INTERNAL_TOKEN_FILE", "/run/secrets/internal_token"))
    try:
        return path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return ""


def require_token(x_internal_token: Annotated[str | None, Header()] = None) -> None:
    """Reject calls without the internal token (constant-time comparison); only backend services hold it."""
    expected = _internal_token()
    if not expected or not x_internal_token or not hmac.compare_digest(expected, x_internal_token):
        raise HTTPException(status_code=401, detail="missing or wrong X-Internal-Token")


def _check_months(months: list[str]) -> None:
    """Months must be consecutive and ascending (no gaps, no duplicates)."""

    def index(ym: str) -> int:
        year, month = ym.split("-")
        return int(year) * 12 + int(month) - 1

    idx = [index(m) for m in months]
    if any(b - a != 1 for a, b in pairwise(idx)):
        raise ValueError("series months must be consecutive and ascending")


def create_app() -> FastAPI:
    """The forecast service: /health, /v1/forecast and /v1/calibration, behind the internal token."""
    app = FastAPI(title="RFA forecast service", version=__version__, docs_url=None, redoc_url=None)

    @app.middleware("http")
    async def timing(request: Request, call_next: Callable[[Request], Awaitable[object]]) -> object:
        start = time.perf_counter()
        response = await call_next(request)
        log.debug("request", extra={"path": request.url.path, "ms": round(1000 * (time.perf_counter() - start))})
        return response

    @app.exception_handler(InsufficientHistory)
    async def insufficient(_: Request, exc: InsufficientHistory) -> JSONResponse:
        return JSONResponse(status_code=422, content={"title": "insufficient_history", "detail": str(exc)})

    @app.exception_handler(ValueError)
    async def invalid(_: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"title": "invalid_series", "detail": str(exc)})

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__, "policy": POLICY}

    @app.get("/metrics")
    def metrics() -> PlainTextResponse:
        return PlainTextResponse(generate_latest().decode(), media_type=CONTENT_TYPE_LATEST)

    @app.post("/v1/forecast", dependencies=[Depends(require_token)])
    def forecast(req: ForecastRequest) -> ForecastResponse:
        start = time.perf_counter()
        try:
            _check_months([p.month for p in req.series])
            result = forecast_unit(
                [p.value for p in req.series], [r.model_dump() for r in req.calibration], horizon=req.horizon
            )
        except (InsufficientHistory, ValueError):
            REQUESTS.labels("forecast", "invalid").inc()
            raise
        elapsed = time.perf_counter() - start
        COMPUTE.labels("forecast").observe(elapsed)
        REQUESTS.labels("forecast", "ok").inc()
        return ForecastResponse(
            model_used=result.model_used,
            model_spec=result.model_spec,
            policy=POLICY,
            history_months=result.history_months,
            short_history=result.short_history,
            band_method=BAND_METHOD,
            quantiles={
                "p10": [round(float(v), 3) for v in result.p10],
                "p50": [round(float(v), 3) for v in result.p50],
                "p90": [round(float(v), 3) for v in result.p90],
            },
            clipped=result.clipped,
            cv_mae=result.cv_mae,
            service_version=__version__,
            duration_ms=round(elapsed * 1000),
        )

    @app.post("/v1/calibration", dependencies=[Depends(require_token)])
    def calibration(req: CalibrationRequest) -> CalibrationResponse:
        start = time.perf_counter()
        for unit in req.units:
            _check_months([p.month for p in unit.series])
        rows, n_residuals, members = compute_calibration({u.unit_id: [p.value for p in u.series] for u in req.units})
        elapsed = time.perf_counter() - start
        COMPUTE.labels("calibration").observe(elapsed)
        REQUESTS.labels("calibration", "ok").inc()
        return CalibrationResponse(
            policy=POLICY,
            rows=[CalibrationRow(**r) for r in rows],
            n_residuals=n_residuals,
            members=members,
            duration_ms=round(elapsed * 1000),
        )

    return app


app = create_app()

__all__ = ["app", "create_app"]
