"""HTTP client for the forecast service (I4), with the in-process seasonal-naive fallback and read-time flags."""

from __future__ import annotations

import math
from typing import Literal

import httpx
import numpy as np
from rfa_contracts import CalibrationRequest, CalibrationResponse, ForecastRequest, ForecastResponse

Flag = Literal["lower_bound_below_threshold", "interval_below_threshold", "large_movement"]


class ForecastUnavailable(RuntimeError):
    """The service did not answer in time or answered with an error."""


class InsufficientHistory(ValueError):
    """Fewer than 24 consecutive months of history."""


class ForecastServiceClient:
    """HTTP client for the forecast service, authenticated with the internal token."""

    def __init__(
        self, base_url: str, token: str, *, timeout_s: float = 2.5, transport: httpx.BaseTransport | None = None
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s
        self._headers = {"X-Internal-Token": token}
        self._transport = transport

    def _post(self, path: str, payload: dict[str, object], timeout_s: float) -> dict[str, object]:
        try:
            with httpx.Client(
                base_url=self.base_url, timeout=timeout_s, headers=self._headers, transport=self._transport
            ) as client:
                res = client.post(path, json=payload)
        except httpx.HTTPError as exc:
            raise ForecastUnavailable(f"forecast service: {exc.__class__.__name__}") from exc
        if res.status_code == 422 and res.json().get("title") == "insufficient_history":
            raise InsufficientHistory(res.json().get("detail", ""))
        if res.status_code >= 400:
            raise ForecastUnavailable(f"forecast service returned HTTP {res.status_code}")
        return dict(res.json())

    def forecast(self, request: ForecastRequest, timeout_s: float | None = None) -> ForecastResponse:
        """Forecast one unit; raises ForecastUnavailable or InsufficientHistory."""
        body = self._post("/v1/forecast", request.model_dump(), timeout_s or self.timeout_s)
        return ForecastResponse.model_validate(body)

    def calibrate(self, request: CalibrationRequest, timeout_s: float = 300.0) -> CalibrationResponse:
        """Compute a snapshot's per-horizon calibration quantiles; the slowest call, hence the long timeout."""
        body = self._post("/v1/calibration", request.model_dump(), timeout_s)
        return CalibrationResponse.model_validate(body)

    def healthy(self, timeout_s: float = 1.0) -> bool:
        """Whether the forecast service answers its health check."""
        try:
            with httpx.Client(base_url=self.base_url, timeout=timeout_s, transport=self._transport) as client:
                return client.get("/health").status_code == 200
        except httpx.HTTPError:
            return False


def seasonal_naive_fallback(values: list[float], horizon: int = 12) -> dict[str, list[float]]:
    """In-process fallback when the service is unreachable or slow (labelled ``fallback: true``)."""
    y = np.asarray(values, dtype=float)
    if len(y) < 24:
        raise InsufficientHistory(f"{len(y)} months; at least 24 are required")
    m = 12
    point = np.tile(y[-m:], math.ceil(horizon / m))[:horizon]
    resid = y[m:] - y[:-m]
    lo_r, hi_r = np.quantile(resid, [0.10, 0.90])
    scale = np.sqrt(np.ceil(np.arange(1, horizon + 1) / m))
    lo, hi = point + lo_r * scale, point + hi_r * scale
    p10, p50, p90 = (np.clip(a, 0, 100) for a in (np.minimum(lo, point), point, np.maximum(hi, point)))
    return {
        "p10": [round(float(v), 3) for v in p10],
        "p50": [round(float(v), 3) for v in p50],
        "p90": [round(float(v), 3) for v in p90],
    }


def compute_flags(
    *, p10: float, p90: float, p50_h1: float, last_actual: float, threshold: float, large_movement_points: float
) -> list[Flag]:
    """Read-time flags (FR-05), always from the *current* threshold, never cached."""
    flags: list[Flag] = []
    if p10 < threshold:
        flags.append("lower_bound_below_threshold")
    if p90 < threshold:
        flags.append("interval_below_threshold")
    if abs(p50_h1 - last_actual) > large_movement_points:
        flags.append("large_movement")
    return flags
