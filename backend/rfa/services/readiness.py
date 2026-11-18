"""Unit scope checks and readiness views (FR-03), plus the forecast view for the browser (I3)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from rfa.errors import ProblemError, forbidden, not_found
from rfa.repositories import data as data_repo
from rfa.services.context import AppContext, Principal


def _ym(d: Any) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def require_unit(principal: Principal, unit_id: str) -> None:
    """A unit outside the caller's assignments answers 404, exactly like a unit that does not exist."""
    if unit_id not in principal.units:
        raise not_found("unit_not_found", "unit")


def require_role(principal: Principal, *roles: str) -> None:
    """Raise 403 unless the principal has one of ``roles``."""
    if principal.role not in roles:
        raise forbidden()


def list_units(ctx: AppContext, principal: Principal) -> list[dict[str, str]]:
    """The units the principal is assigned to."""
    with ctx.db.tx() as conn:
        rows = data_repo.list_units(conn, principal.units)
    return [{"unit_id": r["id"], "name": r["name"]} for r in rows]


def readiness(ctx: AppContext, principal: Principal, unit_id: str, months: int = 60) -> dict[str, Any]:
    """Up to ``months`` of readiness history and the current snapshot's quality for a permitted unit."""
    require_unit(principal, unit_id)
    with ctx.db.tx(principal.units) as conn:
        snap = data_repo.current_snapshot(conn)
        if snap is None:
            raise ProblemError(503, "db_unavailable", "no published data snapshot yet")
        series = data_repo.readiness_series(conn, unit_id, snap["snapshot_version"])
    if not series:
        raise not_found("unit_not_found", "unit")
    quality = (snap["quality"] or {}).get("sources", {})
    published = snap["published_at"]
    stale = published is None or (datetime.now(UTC) - published).total_seconds() > 26 * 3600
    return {
        "unit_id": unit_id,
        "snapshot_version": snap["snapshot_version"],
        "stale": stale,
        "as_of": _ym(snap["as_of"]),
        "series": [
            {
                "month": _ym(r["reporting_month"]),
                "ready_assets": r["ready_assets"],
                "assigned_assets": r["assigned_assets"],
                "readiness_pct": round(r["readiness_pct"], 2),
            }
            for r in series[-months:]
        ],
        "quality": {
            source: {
                "completeness": q["completeness"],
                "freshness_days": q["freshness_days"],
                "quarantined_rows": q["quarantined_rows"],
            }
            for source, q in quality.items()
        },
    }


def unit_context(ctx: AppContext, principal: Principal, unit_id: str) -> dict[str, Any]:
    """The supporting-source series for a permitted unit."""
    require_unit(principal, unit_id)
    with ctx.db.tx(principal.units) as conn:
        snap = data_repo.current_snapshot(conn)
        if snap is None:
            raise ProblemError(503, "db_unavailable", "no published data snapshot yet")
        rows = data_repo.context_series(conn, unit_id, snap["snapshot_version"])
    return {
        "unit_id": unit_id,
        "snapshot_version": snap["snapshot_version"],
        "series": [
            {
                "month": _ym(r["reporting_month"]),
                "budget_execution_pct": r["budget_execution_pct"],
                "open_work_orders": r["open_work_orders"],
                "staffing_pct": r["staffing_pct"],
            }
            for r in reversed(rows)
        ],
    }


def forecast_view(ctx: AppContext, principal: Principal, unit_id: str, horizon: int) -> dict[str, Any]:
    """I3: the cached or freshly computed forecast, with flags from the current threshold."""
    require_unit(principal, unit_id)
    result = ctx.forecasting.get(ctx.db, principal.units, unit_id)
    return {
        "unit_id": unit_id,
        "as_of": result.as_of,
        "horizon": horizon,
        "points": result.points(horizon),
        "last_actual": round(result.last_actual, 2),
        "threshold": result.threshold,
        "flags": result.flags(horizon, ctx.settings.large_movement_points),
        "model_used": result.model_used,
        "model_spec": result.model_spec,
        "policy": result.policy,
        "band_method": result.band_method,
        "history_months": result.history_months,
        "short_history": result.short_history,
        "fallback": result.fallback,
        "clipped": result.clipped,
        "snapshot_version": result.snapshot_version,
        "release_manifest_id": result.manifest_id,
        "forecast_card_id": result.card_id,
        "cache": result.cache,
    }
