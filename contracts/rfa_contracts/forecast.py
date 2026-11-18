"""Internal forecast interface I4 (``POST /v1/forecast``) and the calibration call (``POST /v1/calibration``)."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

UnitId = Annotated[str, StringConstraints(pattern=r"^U\d{2}$")]
YearMonth = Annotated[str, StringConstraints(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]
Policy = Literal["auto-cv-v2"]
ModelName = Literal["ets", "seasonal_naive"]


class Strict(BaseModel):
    """Every contract model rejects unknown fields."""

    model_config = ConfigDict(extra="forbid")


class SeriesPoint(Strict):
    """One month of readiness in percent."""

    month: YearMonth
    value: Annotated[float, Field(ge=0, le=100)]


class CalibrationRow(Strict):
    """Pooled, volatility-scaled residual quantiles for one horizon (stored per snapshot)."""

    h: Annotated[int, Field(ge=1, le=12)]
    q10: float
    q90: float


class ForecastRequest(Strict):
    """A forecast request (interface I4): the unit's series, the snapshot's calibration and the policy."""

    request_id: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    unit_id: UnitId
    as_of: YearMonth
    horizon: Annotated[int, Field(ge=1, le=12)] = 12
    policy: Policy = "auto-cv-v2"
    snapshot_version: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    series: Annotated[list[SeriesPoint], Field(min_length=24, max_length=240)]
    calibration: Annotated[list[CalibrationRow], Field(min_length=12, max_length=12)]


class Quantiles(Strict):
    """The 10th, 50th and 90th percentiles for each month ahead."""

    p10: list[float]
    p50: list[float]
    p90: list[float]


class ForecastResponse(Strict):
    """The forecast with the selected model, band method, flags about the history, and the validation MAE."""

    model_used: ModelName
    model_spec: str
    policy: Policy
    history_months: int
    short_history: bool
    band_method: str
    quantiles: Quantiles
    clipped: bool
    cv_mae: dict[str, float]
    service_version: str
    duration_ms: int


class UnitSeries(Strict):
    """One unit's series for calibration."""

    unit_id: UnitId
    series: Annotated[list[SeriesPoint], Field(min_length=24, max_length=240)]


class CalibrationRequest(Strict):
    """A calibration request: every unit's series in a snapshot."""

    request_id: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    snapshot_version: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    policy: Policy = "auto-cv-v2"
    units: Annotated[list[UnitSeries], Field(min_length=1, max_length=200)]


class CalibrationResponse(Strict):
    """Per-horizon calibration quantiles for the snapshot."""

    policy: Policy
    rows: Annotated[list[CalibrationRow], Field(min_length=12, max_length=12)]
    n_residuals: int
    members: int
    duration_ms: int
