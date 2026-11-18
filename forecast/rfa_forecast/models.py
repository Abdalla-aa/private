"""Forecast policy ``auto-cv-v2`` (architecture D.1, validated in V1-V1e).

* Candidates: seasonal-naive (m = 12) and ETS (additive error; forms chosen by AICc).
* Per-unit selection by rolling-origin cross-validation inside the history: origins T-12 and T-6, 6-step MAE;
  ties go to the simpler model. Short histories (24-35 months) use one origin (T-6) and non-seasonal ETS only.
* Band: union of the chosen model's own 80% band and ``p50 + sigma_u * [q10_h, q90_h]`` where q10/q90 are pooled,
  volatility-scaled residual quantiles computed once per snapshot (``compute_calibration``) and sent with each
  request, so the service stays stateless.
* Post-processing: non-finite values rejected, p10 <= p50 <= p90, clipped to 0-100.
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from statsmodels.tsa.exponential_smoothing.ets import ETSModel

warnings.filterwarnings("ignore")  # statsmodels convergence chatter; failures are handled explicitly below

H = 12
POLICY = "auto-cv-v2"
CALIBRATION_OFFSETS = (18, 15, 12)  # origins T-18, T-15, T-12, all strictly inside the history
MIN_HISTORY = 24
FULL_HISTORY = 36
BAND_METHOD = "union(model_80, volatility_scaled_conformal)"

_FULL_FORMS = [  # (trend, damped, seasonal)
    (None, False, None),
    ("add", True, None),
    (None, False, "add"),
    ("add", True, "add"),
]
_SHORT_FORMS = _FULL_FORMS[:2]  # seasonal forms need two full seasons


class InsufficientHistory(ValueError):
    """Fewer than 24 consecutive months."""


@dataclass
class Prediction:
    """A model's median and its own 80% band over the horizon."""

    p50: np.ndarray
    lo80: np.ndarray
    hi80: np.ndarray
    spec: str


@dataclass
class UnitForecast:
    """The selected model, its specification, the calibrated quantiles and the cross-validation MAE."""

    model_used: str
    model_spec: str
    short_history: bool
    history_months: int
    sigma: float
    p10: np.ndarray
    p50: np.ndarray
    p90: np.ndarray
    clipped: bool
    cv_mae: dict[str, float] = field(default_factory=dict)


def seasonal_naive(y: np.ndarray, h: int) -> Prediction:
    """Repeat the last season; 80% band from in-sample seasonal differences, widened per completed season."""
    m = 12
    reps = int(np.ceil(h / m))
    point = np.tile(y[-m:], reps)[:h].astype(float)
    resid = y[m:] - y[:-m]
    lo_r, hi_r = np.quantile(resid, [0.10, 0.90])
    scale = np.sqrt(np.ceil(np.arange(1, h + 1) / m))
    return Prediction(point, point + lo_r * scale, point + hi_r * scale, "SNAIVE(12)")


def ets(y: np.ndarray, h: int, *, short: bool = False) -> Prediction:
    """Best additive-error ETS form by AICc, with its 80% prediction interval."""
    best, best_aicc = None, np.inf
    for trend, damped, seasonal in _SHORT_FORMS if short else _FULL_FORMS:
        try:
            model = ETSModel(
                pd.Series(y, index=pd.RangeIndex(len(y))),
                error="add",
                trend=trend,
                damped_trend=damped,
                seasonal=seasonal,
                seasonal_periods=12 if seasonal else None,
            )
            res = model.fit(disp=False, maxiter=200)
        except Exception:  # noqa: BLE001, S112 - a form that fails to fit is simply not a candidate
            continue
        if np.isfinite(res.aicc) and res.aicc < best_aicc:
            best, best_aicc = res, res.aicc
    if best is None:
        raise RuntimeError("no ETS form converged")
    frame = best.get_prediction(start=len(y), end=len(y) + h - 1).summary_frame(alpha=0.2)
    mdl = best.model
    trend_code = ("Ad" if mdl.damped_trend else "A") if mdl.trend else "N"
    spec = f"ETS(A,{trend_code},{'A' if mdl.seasonal else 'N'})"
    return Prediction(frame["mean"].to_numpy(), frame["pi_lower"].to_numpy(), frame["pi_upper"].to_numpy(), spec)


def sigma(y: np.ndarray) -> float:
    """Unit volatility: standard deviation of month-to-month change, floored at 0.5 readiness points."""
    return float(max(np.std(np.diff(y)), 0.5))


def predict(model: str, y: np.ndarray, h: int, *, short: bool) -> Prediction:
    """Fit ``model`` (ETS or seasonal naive) to ``y`` and forecast ``h`` months ahead."""
    if model == "seasonal_naive":
        return seasonal_naive(y, h)
    return ets(y, h, short=short)


def select_model(y: np.ndarray, *, short: bool) -> tuple[str, dict[str, float]]:
    """Rolling-origin CV inside the history (origins T-12 and T-6; short: T-6), 6-step MAE; ties -> seasonal-naive."""
    n = len(y)
    origins = [n - 6] if short else [n - 12, n - 6]
    scores: dict[str, float] = {}
    for model in ("seasonal_naive", "ets"):
        errors = [np.abs(predict(model, y[:o], 6, short=short).p50 - y[o : o + 6]).mean() for o in origins]
        scores[model] = round(float(np.mean(errors)), 4)
    chosen = "seasonal_naive" if scores["seasonal_naive"] <= scores["ets"] else "ets"
    return chosen, scores


def validate_series(values: list[float]) -> np.ndarray:
    """The series as an array after checking length, finiteness and the 0-100 range."""
    y = np.asarray(values, dtype=float)
    if len(y) < MIN_HISTORY:
        raise InsufficientHistory(f"{len(y)} months; at least {MIN_HISTORY} are required")
    if not np.all(np.isfinite(y)) or np.any(y < 0) or np.any(y > 100):
        raise ValueError("series values must be finite readiness percentages between 0 and 100")
    return y


def compute_calibration(series: dict[str, list[float]]) -> tuple[list[dict[str, float]], int, int]:
    """Pooled volatility-scaled residual quantiles per horizon (run once per snapshot).

    For every unit with at least 36 months, the model it would select forecasts 12 steps from origins T-18, T-15
    and T-12; each residual is divided by the unit's sigma and pooled by horizon. Returns (rows, n_residuals, members).
    """
    pooled: dict[int, list[float]] = {h: [] for h in range(1, H + 1)}
    members = 0
    for values in series.values():
        y = np.asarray(values, dtype=float)
        n = len(y)
        if n < FULL_HISTORY:
            continue
        members += 1
        model, _ = select_model(y, short=False)
        s = sigma(y)
        for offset in CALIBRATION_OFFSETS:
            origin = n - offset
            forecast = predict(model, y[:origin], H, short=False).p50
            for k in range(H):
                if origin + k < n:
                    pooled[k + 1].append((y[origin + k] - forecast[k]) / s)
    if members == 0:
        raise InsufficientHistory("calibration needs at least one unit with 36 months")
    rows = [{"h": h, "q10": float(np.quantile(v, 0.10)), "q90": float(np.quantile(v, 0.90))} for h, v in pooled.items()]
    return rows, sum(len(v) for v in pooled.values()), members


def forecast_unit(values: list[float], calibration: list[dict[str, float]], horizon: int = H) -> UnitForecast:
    """What ``POST /v1/forecast`` computes for one unit. Stateless: the calibration comes with the request."""
    y = validate_series(values)
    n = len(y)
    short = n < FULL_HISTORY
    model, scores = select_model(y, short=short)
    pred = predict(model, y, H, short=short)
    s = sigma(y)
    rows = sorted(calibration, key=lambda r: r["h"])
    q10 = np.array([r["q10"] for r in rows], dtype=float)
    q90 = np.array([r["q90"] for r in rows], dtype=float)
    lo = np.minimum(pred.lo80, pred.p50 + s * q10)
    hi = np.maximum(pred.hi80, pred.p50 + s * q90)
    if not (np.all(np.isfinite(lo)) and np.all(np.isfinite(pred.p50)) and np.all(np.isfinite(hi))):
        raise RuntimeError("non-finite forecast")
    raw = np.concatenate([lo, pred.p50, hi])
    clipped = bool(np.any(raw < 0) or np.any(raw > 100))
    p10, p50, p90 = (np.clip(a, 0, 100) for a in (lo, pred.p50, hi))
    p10 = np.minimum(p10, p50)
    p90 = np.maximum(p90, p50)
    k = max(1, min(horizon, H))
    return UnitForecast(
        model_used=model,
        model_spec=pred.spec,
        short_history=short,
        history_months=n,
        sigma=round(s, 4),
        p10=p10[:k],
        p50=p50[:k],
        p90=p90[:k],
        clipped=clipped,
        cv_mae=scores,
    )
