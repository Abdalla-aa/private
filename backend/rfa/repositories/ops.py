"""Audit trail, idempotency records, circuit breaker state, feedback, deletion requests and probe results."""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID

from rfa.db import Conn

Row = dict[str, Any]


# ------------------------------------------------------------------ audit (append-only; no free text in details)
def audit(
    conn: Conn,
    *,
    actor_ref: str,
    action: str,
    object_type: str,
    object_id: str,
    request_id: str,
    unit_id: str | None = None,
    manifest_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    """Append an audit entry: pseudonymous actor, action and object, never free text."""
    conn.execute(
        """INSERT INTO audit_event (actor_ref, action, object_type, object_id, unit_id, request_id, manifest_id, details)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
        (actor_ref, action, object_type, object_id, unit_id, request_id, manifest_id, json.dumps(details or {})),
    )


def list_audit(conn: Conn, *, limit: int = 100, object_type: str | None = None, action: str | None = None) -> list[Row]:
    """Audit entries, newest first, filtered by object type and action."""
    return conn.execute(
        """SELECT at, actor_ref, action, object_type, object_id, unit_id, request_id, manifest_id
             FROM audit_event
            WHERE (%s::text IS NULL OR object_type = %s) AND (%s::text IS NULL OR action = %s)
            ORDER BY id DESC LIMIT %s""",
        (object_type, object_type, action, action, limit),
    ).fetchall()


# ------------------------------------------------------------------ idempotency
def get_idempotency(conn: Conn, user_id: UUID | str, key: str) -> Row | None:
    """The stored request fingerprint and response for a user's Idempotency-Key."""
    return conn.execute(
        "SELECT request_sha256, status_code, response FROM idempotency_record "
        "WHERE user_id = %s AND key = %s AND expires_at > now()",
        (user_id, key),
    ).fetchone()


def put_idempotency(conn: Conn, user_id: UUID | str, key: str, fingerprint: str, status: int, response: Any) -> None:
    """Store the response for a user's Idempotency-Key."""
    conn.execute(
        """INSERT INTO idempotency_record (user_id, key, request_sha256, status_code, response)
           VALUES (%s, %s, %s, %s, %s)
           ON CONFLICT (user_id, key) DO UPDATE SET request_sha256 = EXCLUDED.request_sha256,
               status_code = EXCLUDED.status_code, response = EXCLUDED.response, expires_at = now() + interval '24 hours'""",
        (user_id, key, fingerprint, status, json.dumps(response, default=str)),
    )


# ------------------------------------------------------------------ circuit breaker (worker writes, api reads)
def breaker_open(conn: Conn, name: str = "llm") -> bool:
    """Whether the named circuit breaker is open now."""
    row = conn.execute("SELECT open_until > now() AS open FROM circuit_state WHERE name = %s", (name,)).fetchone()
    return bool(row and row["open"])


def breaker_record(conn: Conn, *, success: bool, failures_to_open: int, open_s: int, name: str = "llm") -> bool:
    """Record one LLM call outcome; returns True when this failure opened the breaker."""
    if success:
        conn.execute("UPDATE circuit_state SET consecutive_failures = 0, open_until = NULL WHERE name = %s", (name,))
        return False
    row = conn.execute(
        """UPDATE circuit_state SET consecutive_failures = consecutive_failures + 1,
                  open_until = CASE WHEN consecutive_failures + 1 >= %s THEN now() + make_interval(secs => %s)
                                    ELSE open_until END
            WHERE name = %s RETURNING consecutive_failures""",
        (failures_to_open, open_s, name),
    ).fetchone()
    return bool(row and int(row["consecutive_failures"]) == failures_to_open)


# ------------------------------------------------------------------ feedback (RLS)
def insert_feedback(
    conn: Conn, *, unit_id: str, user_id: UUID | str, target_type: str, target_id: str, category: str, comment: str
) -> UUID:
    """Store a problem report and return its id."""
    row = conn.execute(
        """INSERT INTO feedback (unit_id, user_id, target_type, target_id, category, comment)
           VALUES (%s, %s, %s, %s, %s, %s) RETURNING id""",
        (unit_id, user_id, target_type, target_id, category, comment),
    ).fetchone()
    assert row is not None
    return UUID(str(row["id"]))


def list_feedback(conn: Conn, status: str | None) -> list[Row]:
    """Problem reports, newest first, optionally by triage status."""
    return conn.execute(
        """SELECT id, unit_id, target_type, target_id, category, comment, created_at, triage_status, triage_note
             FROM feedback WHERE (%s::text IS NULL OR triage_status = %s) ORDER BY created_at DESC LIMIT 200""",
        (status, status),
    ).fetchall()


def triage_feedback(conn: Conn, feedback_id: UUID | str, status: str, note: str | None) -> Row | None:
    """Set a report's triage status and note; None if it does not exist."""
    return conn.execute(
        """UPDATE feedback SET triage_status = %s, triage_note = %s, triaged_at = now() WHERE id = %s
           RETURNING id, unit_id, target_type, target_id, category, comment, created_at, triage_status, triage_note""",
        (status, note, feedback_id),
    ).fetchone()


# ------------------------------------------------------------------ deletion requests (FR-11)
def delete_user_jobs(conn: Conn, user_id: UUID | str) -> dict[str, int]:
    """Delete a user's jobs and results via the definer function; returns the counts removed."""
    row = conn.execute("SELECT * FROM rfa_delete_user_jobs(%s)", (user_id,)).fetchone()
    assert row is not None
    return {"jobs": int(row["jobs"]), "results": int(row["results"]), "raw_outputs": int(row["raw_outputs"])}


def insert_deletion_request(conn: Conn, user_ref: str, counts: dict[str, int]) -> Row:
    """Record a completed deletion for the user's pseudonym."""
    row = conn.execute(
        """INSERT INTO deletion_request (user_ref, scope, applied_at, counts)
           VALUES (%s, 'my_questions_and_results', now(), %s) RETURNING id, applied_at""",
        (user_ref, json.dumps(counts)),
    ).fetchone()
    assert row is not None
    return row


def list_deletion_requests(conn: Conn, user_ref: str) -> list[Row]:
    """A user's deletion records, newest first."""
    return conn.execute(
        "SELECT id, requested_at, applied_at, counts FROM deletion_request WHERE user_ref = %s ORDER BY requested_at DESC",
        (user_ref,),
    ).fetchall()


# ------------------------------------------------------------------ availability probe
def insert_probe(conn: Conn, *, success: bool, latency_ms: int, step_failed: str | None, detail: str | None) -> None:
    """Store one availability-probe result."""
    conn.execute(
        "INSERT INTO probe_result (success, latency_ms, step_failed, detail) VALUES (%s, %s, %s, %s)",
        (success, latency_ms, step_failed, (detail or "")[:500]),
    )


def probe_availability(conn: Conn, hours: int = 24) -> Row:
    """Probe success rate and latency over the last ``hours``."""
    row = conn.execute(
        """SELECT count(*) AS probes, count(*) FILTER (WHERE success) AS ok,
                  percentile_disc(0.95) WITHIN GROUP (ORDER BY latency_ms) AS p95_ms
             FROM probe_result WHERE at > now() - make_interval(hours => %s)""",
        (hours,),
    ).fetchone()
    assert row is not None
    return row
