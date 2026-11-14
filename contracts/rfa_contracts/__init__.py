"""Contracts shared by the RFA backend and the forecast service.

Both sides import these models, and both test suites validate their payloads against them, so a change to the
internal forecast interface (I4) breaks the build on whichever side was not updated.
"""

from rfa_contracts.forecast import (
    CalibrationRequest,
    CalibrationResponse,
    CalibrationRow,
    ForecastRequest,
    ForecastResponse,
    SeriesPoint,
    UnitSeries,
)

__all__ = [
    "CalibrationRequest",
    "CalibrationResponse",
    "CalibrationRow",
    "ForecastRequest",
    "ForecastResponse",
    "SeriesPoint",
    "UnitSeries",
]
