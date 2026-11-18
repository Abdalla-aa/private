"""Assistant jobs and results (row-level security applies to every table here)."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from uuid import UUID

from rfa.db import Conn

Row = dict[str, Any]


def queue_state(conn: Conn, user_id: UUID | str) -> Row:
    """Counts across all units plus the generation-time tail, through the SECURITY DEFINER function."""
    row = conn.execute("SELECT * FROM rfa_queue_state(%s)", (user_id,)).fetchone()
    assert row is not None
    return row


def insert_job(
    conn: Conn,
    *,
    user_id: UUID | str,
    unit_id: str,
    kind: str,
    language: str,
    question: str,
    horizon_months: int,
    deadline_at: datetime,
    queue_position: int,
    manifest_id: str,
) -> Row:
    """Queue a job; a unique index allows one active job per user."""
    row = conn.execute(
        """INSERT INTO assistant_job (user_id, unit_id, kind, language, question, horizon_months, deadline_at,
                                      queue_position, manifest_id)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id, deadline_at, queue_position""",
        (user_id, unit_id, kind, language, question, horizon_months, deadline_at, queue_position, manifest_id),
    ).fetchone()
    assert row is not None
    return row


def get_job(conn: Conn, job_id: UUID | str) -> Row | None:
    """A job by id (row-level security limits it to the session's units)."""
    return conn.execute("SELECT * FROM assistant_job WHERE id = %s", (job_id,)).fetchone()


def get_result(conn: Conn, job_id: UUID | str) -> Row | None:
    """The stored result of a job, if it succeeded."""
    return conn.execute("SELECT * FROM assistant_result WHERE job_id = %s", (job_id,)).fetchone()


def list_jobs_for_user(conn: Conn, user_id: UUID | str, limit: int = 20) -> list[Row]:
    """A user's latest ``limit`` jobs, newest first."""
    return conn.execute(
        """SELECT id, unit_id, language, status, question, created_at FROM assistant_job
            WHERE user_id = %s ORDER BY created_at DESC LIMIT %s""",
        (user_id, limit),
    ).fetchall()


def cancel_job(conn: Conn, job_id: UUID | str, user_id: UUID | str) -> str | None:
    """Cancel a queued job of this user. Returns the job's status after the call, or None if not visible."""
    row = conn.execute(
        """UPDATE assistant_job SET status = 'cancelled', finished_at = clock_timestamp()
            WHERE id = %s AND user_id = %s AND status = 'queued' RETURNING status""",
        (job_id, user_id),
    ).fetchone()
    if row:
        return "cancelled"
    current = conn.execute("SELECT status FROM assistant_job WHERE id = %s AND user_id = %s", (job_id, user_id)).fetchone()
    return current["status"] if current else None


# ------------------------------------------------------------------ worker side
def claim(conn: Conn, worker_id: str) -> Row | None:
    """Claim the oldest queued job for this worker via the definer function (FOR UPDATE SKIP LOCKED)."""
    return conn.execute("SELECT * FROM rfa_claim_job(%s)", (worker_id,)).fetchone()


def heartbeat(conn: Conn, job_id: UUID | str) -> None:
    """Show that the worker is still on this job, so the reaper leaves it alone."""
    conn.execute("UPDATE assistant_job SET heartbeat_at = clock_timestamp() WHERE id = %s AND status = 'running'", (job_id,))


def finish_job(
    conn: Conn,
    job_id: UUID | str,
    *,
    status: str,
    error_code: str | None,
    generation_ms: int | None,
    snapshot_version: str | None,
    index_version: str | None,
) -> bool:
    """Close a running job; returns False when the job was no longer running (e.g. reaped)."""
    cur = conn.execute(
        """UPDATE assistant_job SET status = %s, error_code = %s, generation_ms = %s, snapshot_version = %s,
                  index_version = %s, finished_at = clock_timestamp()
            WHERE id = %s AND status = 'running'""",
        (status, error_code, generation_ms, snapshot_version, index_version, job_id),
    )
    return cur.rowcount == 1


def insert_result(
    conn: Conn,
    *,
    job_id: UUID | str,
    unit_id: str,
    output: dict[str, Any],
    alias_map: dict[str, str],
    evidence_ids: list[str],
    checks: dict[str, Any],
    timing: dict[str, int],
    forecast: dict[str, Any] | None,
    model: str,
    retrieval_degraded: bool,
) -> None:
    """Store the checked answer, its evidence, checks, timings and forecast summary."""
    conn.execute(
        """INSERT INTO assistant_result (job_id, unit_id, output, alias_map, evidence_ids, checks, timing, forecast,
                                         model, retrieval_degraded)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (
            job_id,
            unit_id,
            json.dumps(output, ensure_ascii=False),
            json.dumps(alias_map),
            evidence_ids,
            json.dumps(checks),
            json.dumps(timing),
            json.dumps(forecast) if forecast else None,
            model,
            retrieval_degraded,
        ),
    )


def insert_raw(conn: Conn, *, job_id: UUID | str, unit_id: str, raw_text: str, failure_code: str) -> None:
    """Keep a rejected or withheld raw model output for diagnosis (purged after 7 days)."""
    conn.execute(
        "INSERT INTO assistant_result_raw (job_id, unit_id, raw_text, failure_code) VALUES (%s, %s, %s, %s)",
        (job_id, unit_id, raw_text[:20000], failure_code),
    )


def insert_generation_sample(conn: Conn, generation_ms: int) -> None:
    """Record a generation time for the admission rule's p95 and maximum."""
    conn.execute("INSERT INTO generation_sample (generation_ms) VALUES (%s)", (generation_ms,))
