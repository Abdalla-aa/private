"""Administration (FR-10), feedback and triage (FR-09) and self-service deletion (FR-11).

Admins manage accounts, assignments and thresholds and read operational metadata. They do not read questions,
answers or brief text; feedback comments are the one exception, because triaging them is their job (A.1).
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg

from rfa.errors import ProblemError, not_found
from rfa.repositories import briefs as brief_repo
from rfa.repositories import data as data_repo
from rfa.repositories import jobs as job_repo
from rfa.repositories import ops
from rfa.repositories import users as user_repo
from rfa.security.passwords import HashingBusy, password_problems
from rfa.services.context import AppContext, Principal
from rfa.services.readiness import require_role, require_unit

log = logging.getLogger(__name__)


def _all_units(ctx: AppContext) -> list[str]:
    with ctx.db.tx() as conn:
        return [r["id"] for r in data_repo.list_units(conn)]


# ------------------------------------------------------------------ users and assignments (I15)
def list_users(ctx: AppContext, principal: Principal) -> list[dict[str, Any]]:
    """All accounts with role, assignments and status (administrator)."""
    require_role(principal, "admin")
    with ctx.db.tx() as conn:
        rows = user_repo.list_all(conn)
    return [
        {
            "user_id": str(r["id"]),
            "username": r["username"],
            "role": r["role"],
            "is_active": r["is_active"],
            "must_change_password": r["must_change_password"],
            "units": list(r["units"]),
        }
        for r in rows
    ]


def create_user(ctx: AppContext, principal: Principal, payload: dict[str, Any], request_id: str) -> dict[str, Any]:
    """Create an account after checking the password policy; the password must be changed at first sign-in."""
    require_role(principal, "admin")
    problems = password_problems(payload["initial_password"], payload["username"], ctx.settings.min_password_length)
    if problems:
        raise ProblemError(422, "weak_password", "initial password needs: " + "; ".join(problems))
    unknown = set(payload.get("units", [])) - set(_all_units(ctx))
    if unknown:
        raise ProblemError(422, "validation_error", f"unknown units: {', '.join(sorted(unknown))}")
    try:
        password_hash = ctx.hasher.hash(payload["initial_password"])
    except HashingBusy as exc:
        raise ProblemError(429, "rate_limited", "busy; try again", retry_after_s=2) from exc
    with ctx.db.tx() as conn:
        try:
            user_id = user_repo.create(
                conn, username=payload["username"], password_hash=password_hash, role=payload["role"], must_change_password=True
            )
        except psycopg.errors.UniqueViolation as exc:
            raise ProblemError(409, "username_taken", "that username already exists") from exc
        user_repo.set_assignments(conn, user_id, payload.get("units", []))
        ops.audit(
            conn,
            actor_ref=principal.actor_ref,
            action="admin.user_create",
            object_type="app_user",
            object_id=str(user_id),
            request_id=request_id,
            details={"role": payload["role"], "units": len(payload.get("units", []))},
        )
    return next(u for u in list_users(ctx, principal) if u["user_id"] == str(user_id))


def update_user(
    ctx: AppContext, principal: Principal, user_id: str, payload: dict[str, Any], request_id: str
) -> dict[str, Any]:
    """Update an account's role or active flag and audit the change."""
    require_role(principal, "admin")
    with ctx.db.tx() as conn:
        if user_repo.get_by_id(conn, user_id) is None:
            raise not_found("not_found", "user")
        user_repo.update(conn, user_id, role=payload.get("role"), is_active=payload.get("is_active"))
        revoked = user_repo.revoke_user_sessions(conn, user_id)
        ops.audit(
            conn,
            actor_ref=principal.actor_ref,
            action="admin.user_update",
            object_type="app_user",
            object_id=user_id,
            request_id=request_id,
            details={k: v for k, v in payload.items() if v is not None} | {"sessions_revoked": revoked},
        )
    return next(u for u in list_users(ctx, principal) if u["user_id"] == user_id)


def set_assignments(
    ctx: AppContext, principal: Principal, user_id: str, unit_ids: list[str], request_id: str
) -> dict[str, Any]:
    """Replace a user's unit assignments; their sessions are revoked so the change applies at once."""
    require_role(principal, "admin")
    unknown = set(unit_ids) - set(_all_units(ctx))
    if unknown:
        raise ProblemError(422, "validation_error", f"unknown units: {', '.join(sorted(unknown))}")
    with ctx.db.tx() as conn:
        if user_repo.get_by_id(conn, user_id) is None:
            raise not_found("not_found", "user")
        user_repo.set_assignments(conn, user_id, unit_ids)
        revoked = user_repo.revoke_user_sessions(conn, user_id)
        ops.audit(
            conn,
            actor_ref=principal.actor_ref,
            action="admin.assignments",
            object_type="app_user",
            object_id=user_id,
            request_id=request_id,
            details={"units": len(unit_ids), "sessions_revoked": revoked},
        )
    return next(u for u in list_users(ctx, principal) if u["user_id"] == user_id)


def audit_log(
    ctx: AppContext, principal: Principal, *, limit: int, object_type: str | None, action: str | None
) -> list[dict[str, Any]]:
    """Audit entries, newest first, filtered by object type and action."""
    require_role(principal, "admin")
    with ctx.db.tx() as conn:
        return [dict(r) for r in ops.list_audit(conn, limit=limit, object_type=object_type, action=action)]


# ------------------------------------------------------------------ thresholds (I17)
def thresholds(ctx: AppContext, principal: Principal) -> list[dict[str, Any]]:
    """The effective threshold for every unit and the default."""
    require_role(principal, "admin")
    with ctx.db.tx(_all_units(ctx)) as conn:
        return [dict(r) for r in data_repo.current_thresholds(conn)]


def set_threshold(ctx: AppContext, principal: Principal, unit_id: str | None, value: float, request_id: str) -> dict[str, Any]:
    """Record a new threshold for one unit or the default; history is kept, the newest applies."""
    require_role(principal, "admin")
    if unit_id is not None and unit_id not in _all_units(ctx):
        raise not_found("unit_not_found", "unit")
    with ctx.db.tx([unit_id] if unit_id else []) as conn:
        row = data_repo.insert_threshold(conn, unit_id, value, principal.user_id)
        ops.audit(
            conn,
            actor_ref=principal.actor_ref,
            action="admin.threshold",
            object_type="threshold_config",
            object_id=unit_id or "default",
            unit_id=unit_id,
            request_id=request_id,
            details={"threshold_pct": value},
        )
    return dict(row)


# ------------------------------------------------------------------ data quality and availability
def quality_report(ctx: AppContext, principal: Principal) -> dict[str, Any]:
    """Per-source rows, quarantine reasons, distribution checks and probe availability for the current snapshot."""
    require_role(principal, "admin")
    with ctx.db.tx() as conn:
        snap = data_repo.current_snapshot(conn)
        if snap is None:
            raise ProblemError(503, "db_unavailable", "no published data snapshot yet")
        runs = conn.execute(
            """SELECT source, file_name, rows_total, rows_accepted, rows_quarantined, status, finished_at
                 FROM ingestion_run WHERE snapshot_version = %s ORDER BY source""",
            (snap["snapshot_version"],),
        ).fetchall()
        reasons = conn.execute(
            """SELECT r.source, q.reason_code, count(*) AS n FROM quarantine_record q
                 JOIN ingestion_run r ON r.id = q.ingestion_run_id
                WHERE r.snapshot_version = %s GROUP BY 1, 2 ORDER BY 1, 2""",
            (snap["snapshot_version"],),
        ).fetchall()
        probes = ops.probe_availability(conn, 24 * 7)
    quality = snap["quality"] or {}
    return {
        "snapshot_version": snap["snapshot_version"],
        "as_of": f"{snap['as_of'].year:04d}-{snap['as_of'].month:02d}",
        "published_at": snap["published_at"],
        "sources": quality.get("sources", {}),
        "distribution": quality.get("distribution", {}),
        "runs": [dict(r) for r in runs],
        "quarantine_reasons": [dict(r) for r in reasons],
        "availability_7d": {
            "probes": probes["probes"],
            "ok": probes["ok"],
            "pct": round(100.0 * probes["ok"] / probes["probes"], 2) if probes["probes"] else None,
            "p95_ms": probes["p95_ms"],
        },
    }


# ------------------------------------------------------------------ feedback (I9, I20)
def submit_feedback(ctx: AppContext, principal: Principal, payload: dict[str, Any], request_id: str) -> dict[str, Any]:
    """Store a problem report about an answer or brief the caller may see."""
    require_role(principal, "analyst", "leader")
    target_id = payload["target_id"]
    with ctx.db.tx(principal.units) as conn:
        if payload["target_type"] == "job":
            try:
                job = job_repo.get_job(conn, target_id)
            except psycopg.errors.InvalidTextRepresentation:
                job = None
            if job is None or str(job["user_id"]) != principal.user_id:
                raise not_found("not_found", "feedback target")
            unit_id = job["unit_id"]
        else:
            brief_id, _, revision = target_id.partition("#")
            try:
                brief = brief_repo.get_brief(conn, brief_id)
            except psycopg.errors.InvalidTextRepresentation:
                brief = None
            if brief is None or not revision.isdigit():
                raise not_found("not_found", "feedback target")
            unit_id = brief["unit_id"]
        feedback_id = ops.insert_feedback(
            conn,
            unit_id=unit_id,
            user_id=principal.user_id,
            target_type=payload["target_type"],
            target_id=target_id,
            category=payload["category"],
            comment=payload.get("comment", ""),
        )
        ops.audit(
            conn,
            actor_ref=principal.actor_ref,
            action="feedback.submit",
            object_type="feedback",
            object_id=str(feedback_id),
            unit_id=unit_id,
            request_id=request_id,
            details={"category": payload["category"]},
        )
    return {"feedback_id": str(feedback_id), "triage_status": "new"}


def list_feedback(ctx: AppContext, principal: Principal, status: str | None) -> list[dict[str, Any]]:
    """Problem reports across all units, optionally filtered by triage status."""
    require_role(principal, "admin")
    with ctx.db.tx(_all_units(ctx)) as conn:
        rows = ops.list_feedback(conn, status)
    return [{"feedback_id": str(r["id"]), **{k: r[k] for k in r if k != "id"}} for r in rows]


def triage_feedback(
    ctx: AppContext, principal: Principal, feedback_id: str, status: str, note: str | None, request_id: str
) -> dict[str, Any]:
    """Set a report's triage status and note, and audit the decision."""
    require_role(principal, "admin")
    with ctx.db.tx(_all_units(ctx)) as conn:
        try:
            row = ops.triage_feedback(conn, feedback_id, status, note)
        except psycopg.errors.InvalidTextRepresentation:
            row = None
        if row is None:
            raise not_found("not_found", "feedback")
        ops.audit(
            conn,
            actor_ref=principal.actor_ref,
            action="feedback.triage",
            object_type="feedback",
            object_id=feedback_id,
            unit_id=row["unit_id"],
            request_id=request_id,
            details={"status": status},
        )
    return {"feedback_id": str(row["id"]), **{k: row[k] for k in row if k != "id"}}


# ------------------------------------------------------------------ deletion requests (I19, FR-11)
def append_deletion_log(path: Path, entry: dict[str, Any]) -> None:
    """The deletion log lives outside the database (on the backup disk), so a restore can re-apply it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, default=str) + "\n")


def delete_my_data(ctx: AppContext, principal: Principal, request_id: str) -> dict[str, Any]:
    """Delete the caller's jobs and results, log the deletion outside the database, and report the counts."""
    require_role(principal, "analyst", "leader")
    with ctx.db.tx(principal.units) as conn:
        try:
            counts = ops.delete_user_jobs(conn, principal.user_id)
        except psycopg.Error as exc:
            if getattr(exc, "sqlstate", None) == "RF002":
                raise ProblemError(409, "job_running", "wait until your running question has finished") from exc
            raise
        row = ops.insert_deletion_request(conn, principal.actor_ref, counts)
        ops.audit(
            conn,
            actor_ref=principal.actor_ref,
            action="privacy.deletion",
            object_type="deletion_request",
            object_id=str(row["id"]),
            request_id=request_id,
            details=counts,
        )
    append_deletion_log(
        ctx.settings.deletion_log,
        {
            "request_id": str(row["id"]),
            "user_id": principal.user_id,
            "scope": "my_questions_and_results",
            "applied_at": datetime.now(UTC).isoformat(),
        },
    )
    return {"request_id": str(row["id"]), "status": "done", "deleted": counts, "at": row["applied_at"]}


def my_deletion_requests(ctx: AppContext, principal: Principal) -> list[dict[str, Any]]:
    """The caller's deletion log entries."""
    with ctx.db.tx() as conn:
        rows = ops.list_deletion_requests(conn, principal.actor_ref)
    return [{"request_id": str(r["id"]), "status": "done", "deleted": r["counts"], "at": r["applied_at"]} for r in rows]


def require_any_unit(principal: Principal, unit_id: str) -> None:
    """Raise 404 unless the principal may see the unit."""
    require_unit(principal, unit_id)
