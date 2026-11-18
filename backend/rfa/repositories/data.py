"""Units, snapshots, monthly source data, thresholds, forecasts and calibration.

Monthly tables and ``forecast_run`` are under row-level security: callers open the transaction with the unit scope.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from rfa.db import Conn

Row = dict[str, Any]


def list_units(conn: Conn, unit_ids: list[str] | None = None) -> list[Row]:
    """Active units, optionally limited to ``unit_ids``."""
    if unit_ids is None:
        return conn.execute("SELECT id, name FROM unit WHERE is_active ORDER BY id").fetchall()
    return conn.execute("SELECT id, name FROM unit WHERE is_active AND id = ANY(%s) ORDER BY id", (unit_ids,)).fetchall()


def unit_exists(conn: Conn, unit_id: str) -> bool:
    """Whether an active unit with this id exists."""
    return conn.execute("SELECT 1 FROM unit WHERE id = %s AND is_active", (unit_id,)).fetchone() is not None


# ------------------------------------------------------------------ snapshots
def current_snapshot(conn: Conn) -> Row | None:
    """The published snapshot that is current, or None before the first ingestion."""
    return conn.execute("SELECT * FROM data_snapshot WHERE is_current").fetchone()


def get_snapshot(conn: Conn, version: str) -> Row | None:
    """A snapshot by version label."""
    return conn.execute("SELECT * FROM data_snapshot WHERE snapshot_version = %s", (version,)).fetchone()


# ------------------------------------------------------------------ monthly data (RLS)
def readiness_series(conn: Conn, unit_id: str, snapshot: str) -> list[Row]:
    """A unit's monthly readiness in a snapshot, oldest first."""
    return conn.execute(
        """SELECT reporting_month, ready_assets, assigned_assets, readiness_pct::float8 AS readiness_pct
             FROM readiness_monthly WHERE unit_id = %s AND snapshot_version = %s ORDER BY reporting_month""",
        (unit_id, snapshot),
    ).fetchall()


def context_series(conn: Conn, unit_id: str, snapshot: str, months: int = 24) -> list[Row]:
    """A unit's last ``months`` of budget, maintenance and personnel figures in a snapshot."""
    return conn.execute(
        """SELECT r.reporting_month,
                  CASE WHEN b.planned_aed > 0 THEN round(100 * b.actual_aed / b.planned_aed, 1)::float8 END
                      AS budget_execution_pct,
                  m.open_work_orders,
                  round(100.0 * p.assigned / p.authorised, 1)::float8 AS staffing_pct
             FROM readiness_monthly r
             LEFT JOIN budget_monthly b USING (unit_id, reporting_month, snapshot_version)
             LEFT JOIN maintenance_monthly m USING (unit_id, reporting_month, snapshot_version)
             LEFT JOIN personnel_monthly p USING (unit_id, reporting_month, snapshot_version)
            WHERE r.unit_id = %s AND r.snapshot_version = %s
            ORDER BY r.reporting_month DESC LIMIT %s""",
        (unit_id, snapshot, months),
    ).fetchall()


# ------------------------------------------------------------------ thresholds (RLS: defaults visible to all)
def effective_threshold(conn: Conn, unit_id: str, default: float) -> float:
    """The threshold in force for a unit: its own newest value, else the newest default, else ``default``."""
    row = conn.execute(
        """SELECT threshold_pct::float8 AS t FROM threshold_config
            WHERE unit_id = %s OR unit_id IS NULL
            ORDER BY (unit_id IS NULL), valid_from DESC LIMIT 1""",
        (unit_id,),
    ).fetchone()
    return float(row["t"]) if row else default


def insert_threshold(conn: Conn, unit_id: str | None, threshold_pct: float, set_by: str) -> Row:
    """Record a threshold for a unit (or the default when ``unit_id`` is None); history is kept."""
    row = conn.execute(
        """INSERT INTO threshold_config (unit_id, threshold_pct, set_by) VALUES (%s, %s, %s)
           RETURNING unit_id, threshold_pct::float8 AS threshold_pct, valid_from""",
        (unit_id, threshold_pct, set_by),
    ).fetchone()
    assert row is not None
    return row


def current_thresholds(conn: Conn) -> list[Row]:
    """The newest threshold per unit and the default."""
    return conn.execute(
        """SELECT DISTINCT ON (unit_id) unit_id, threshold_pct::float8 AS threshold_pct, valid_from
             FROM threshold_config ORDER BY unit_id NULLS FIRST, valid_from DESC"""
    ).fetchall()


# ------------------------------------------------------------------ forecasts (RLS) and calibration
def calibration_rows(conn: Conn, snapshot: str, policy: str) -> list[Row]:
    """The 12 per-horizon calibration quantiles of a snapshot and policy."""
    return conn.execute(
        """SELECT h, q10, q90 FROM forecast_calibration WHERE snapshot_version = %s AND policy_version = %s ORDER BY h""",
        (snapshot, policy),
    ).fetchall()


def cached_forecast(conn: Conn, unit_id: str, as_of: date, snapshot: str, policy: str, manifest_id: str) -> Row | None:
    """A cached forecast for this unit, as-of month, snapshot, policy and release, if not expired."""
    return conn.execute(
        """SELECT * FROM forecast_run
            WHERE unit_id = %s AND as_of = %s AND snapshot_version = %s AND policy_version = %s AND manifest_id = %s
              AND expires_at > now()""",
        (unit_id, as_of, snapshot, policy, manifest_id),
    ).fetchone()


def store_forecast(conn: Conn, row: Row, ttl_h: int) -> str:
    """Insert or refresh one cache entry (all 12 months); returns its id."""
    stored = conn.execute(
        """INSERT INTO forecast_run (unit_id, as_of, snapshot_version, policy_version, manifest_id, model_used,
                                     model_spec, band_method, quantiles, history_months, short_history, fallback,
                                     clipped, cv_mae, duration_ms, expires_at)
           VALUES (%(unit_id)s, %(as_of)s, %(snapshot_version)s, %(policy_version)s, %(manifest_id)s, %(model_used)s,
                   %(model_spec)s, %(band_method)s, %(quantiles)s, %(history_months)s, %(short_history)s, %(fallback)s,
                   %(clipped)s, %(cv_mae)s, %(duration_ms)s, now() + make_interval(hours => %(ttl)s))
           ON CONFLICT (unit_id, as_of, snapshot_version, policy_version, manifest_id) DO UPDATE
              SET model_used = EXCLUDED.model_used, model_spec = EXCLUDED.model_spec,
                  band_method = EXCLUDED.band_method, quantiles = EXCLUDED.quantiles,
                  history_months = EXCLUDED.history_months, short_history = EXCLUDED.short_history,
                  fallback = EXCLUDED.fallback, clipped = EXCLUDED.clipped, cv_mae = EXCLUDED.cv_mae,
                  duration_ms = EXCLUDED.duration_ms, created_at = now(), expires_at = EXCLUDED.expires_at
           RETURNING id""",
        {**row, "quantiles": json.dumps(row["quantiles"]), "cv_mae": json.dumps(row.get("cv_mae", {})), "ttl": ttl_h},
    ).fetchone()
    assert stored is not None
    return str(stored["id"])
