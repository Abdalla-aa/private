"""Units, readiness (I2), supporting context and forecasts (I3)."""

from __future__ import annotations

import time
from typing import Annotated

from fastapi import APIRouter, Query

from rfa import contracts as c
from rfa.api.deps import Ctx, User
from rfa.errors import ProblemError
from rfa.metrics import FORECAST_LATENCY
from rfa.services import readiness

router = APIRouter(prefix="/units", tags=["units"])


@router.get("", response_model=list[c.UnitOut])
def list_units(principal: User, ctx: Ctx) -> list[dict[str, str]]:
    return readiness.list_units(ctx, principal)


@router.get("/{unit_id}/readiness", response_model=c.ReadinessOut)
def unit_readiness(unit_id: str, principal: User, ctx: Ctx,
                   months: Annotated[int, Query(ge=1, le=240)] = 60) -> dict[str, object]:
    return readiness.readiness(ctx, principal, unit_id, months)


@router.get("/{unit_id}/context", response_model=c.UnitContextOut)
def unit_context(unit_id: str, principal: User, ctx: Ctx) -> dict[str, object]:
    readiness.require_role(principal, "analyst", "leader")
    return readiness.unit_context(ctx, principal, unit_id)


@router.get("/{unit_id}/forecast", response_model=c.ForecastOut)
def unit_forecast(unit_id: str, principal: User, ctx: Ctx,
                  horizon: Annotated[int, Query(description="3, 6 or 12 months")] = 6) -> dict[str, object]:
    readiness.require_role(principal, "analyst", "leader")
    if horizon not in (3, 6, 12):
        raise ProblemError(422, "validation_error", "horizon must be 3, 6 or 12")
    start = time.perf_counter()
    view = readiness.forecast_view(ctx, principal, unit_id, horizon)
    FORECAST_LATENCY.labels(view["cache"]).observe(time.perf_counter() - start)
    return view
