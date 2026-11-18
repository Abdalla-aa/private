"""Briefs, append-only revisions, frozen evidence and approval transitions (row-level security applies)."""

from __future__ import annotations

import hashlib
from typing import Any
from uuid import UUID

from rfa.db import Conn

Row = dict[str, Any]


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def create_brief(
    conn: Conn, *, unit_id: str, title: str, created_by: UUID | str, body: str, source_job_id: UUID | str | None
) -> UUID:
    """Insert a draft brief and return its id."""
    row = conn.execute(
        "INSERT INTO brief (unit_id, title, created_by) VALUES (%s, %s, %s) RETURNING id",
        (unit_id, title, created_by),
    ).fetchone()
    assert row is not None
    brief_id = UUID(str(row["id"]))
    insert_revision(
        conn, brief_id=brief_id, revision_no=1, unit_id=unit_id, body=body, created_by=created_by, source_job_id=source_job_id
    )
    return brief_id


def insert_revision(
    conn: Conn,
    *,
    brief_id: UUID | str,
    revision_no: int,
    unit_id: str,
    body: str,
    created_by: UUID | str,
    source_job_id: UUID | str | None = None,
) -> None:
    """Append a revision; revisions are never updated (the API role has no UPDATE on them)."""
    conn.execute(
        """INSERT INTO brief_revision (brief_id, revision_no, unit_id, body_markdown, source_job_id, content_sha256,
                                       created_by)
           VALUES (%s, %s, %s, %s, %s, %s, %s)""",
        (brief_id, revision_no, unit_id, body, source_job_id, _sha(body), created_by),
    )


def freeze_evidence(
    conn: Conn, *, brief_id: UUID | str, revision_no: int, unit_id: str, snapshot_version: str, items: list[Row]
) -> None:
    """Copy the bodies of the cited evidence into the revision, so later purges never break an approved brief."""
    for item in items:
        conn.execute(
            """INSERT INTO brief_revision_evidence (brief_id, revision_no, evidence_id, unit_id, alias, body_en,
                                                    body_ar, snapshot_version)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING""",
            (
                brief_id,
                revision_no,
                item["evidence_id"],
                unit_id,
                item["alias"],
                item["body_en"],
                item["body_ar"],
                snapshot_version,
            ),
        )


def get_brief(conn: Conn, brief_id: UUID | str, *, for_update: bool = False) -> Row | None:
    """The brief row, locked for update when ``for_update`` is set."""
    sql = "SELECT * FROM brief WHERE id = %s" + (" FOR UPDATE" if for_update else "")
    return conn.execute(sql, (brief_id,)).fetchone()


def get_revision(conn: Conn, brief_id: UUID | str, revision_no: int) -> Row | None:
    """One revision of a brief."""
    return conn.execute(
        "SELECT * FROM brief_revision WHERE brief_id = %s AND revision_no = %s", (brief_id, revision_no)
    ).fetchone()


def revisions(conn: Conn, brief_id: UUID | str) -> list[Row]:
    """All revisions of a brief, oldest first."""
    return conn.execute(
        """SELECT r.revision_no, r.created_by, r.created_at, r.source_job_id IS NOT NULL AS ai_sourced,
                  t.action AS decision, t.approver_id AS decided_by, t.reason
             FROM brief_revision r
             LEFT JOIN brief_transition t ON t.brief_id = r.brief_id AND t.revision_no = r.revision_no
            WHERE r.brief_id = %s ORDER BY r.revision_no""",
        (brief_id,),
    ).fetchall()


def frozen_evidence(conn: Conn, brief_id: UUID | str, revision_no: int) -> list[Row]:
    """Evidence frozen for this revision or, for edited revisions, carried from the AI draft that cited it."""
    return conn.execute(
        """SELECT DISTINCT ON (evidence_id) evidence_id, alias, body_en, body_ar, snapshot_version, frozen_at
             FROM brief_revision_evidence WHERE brief_id = %s AND revision_no <= %s
            ORDER BY evidence_id, revision_no DESC""",
        (brief_id, revision_no),
    ).fetchall()


def last_approved_revision(conn: Conn, brief_id: UUID | str) -> int | None:
    """The number of the newest approved revision, or None."""
    row = conn.execute(
        "SELECT max(revision_no) AS n FROM brief_transition WHERE brief_id = %s AND action = 'approve'", (brief_id,)
    ).fetchone()
    return int(row["n"]) if row and row["n"] is not None else None


def authors_since_first_ai(conn: Conn, brief_id: UUID | str, upto_revision: int) -> set[str]:
    """Everyone who wrote a revision from the first AI-assisted one up to ``upto_revision``: they may not approve it."""
    rows = conn.execute(
        """SELECT DISTINCT created_by FROM brief_revision
            WHERE brief_id = %(b)s AND revision_no <= %(r)s
              AND revision_no >= coalesce((SELECT min(revision_no) FROM brief_revision
                                            WHERE brief_id = %(b)s AND source_job_id IS NOT NULL), 1)""",
        {"b": brief_id, "r": upto_revision},
    ).fetchall()
    return {str(r["created_by"]) for r in rows}


def list_briefs(conn: Conn, *, unit_ids: list[str], status: str | None, approved_only: bool) -> list[Row]:
    """Briefs in the given units, filtered by status; ``approved_only`` restricts to briefs with an approved revision."""
    return conn.execute(
        """SELECT b.id, b.unit_id, b.title, b.status, b.ai_sourced, b.current_revision_no, b.updated_at,
                  (SELECT max(t.revision_no) FROM brief_transition t
                    WHERE t.brief_id = b.id AND t.action = 'approve') AS last_approved_revision_no
             FROM brief b
            WHERE b.unit_id = ANY(%(units)s)
              AND (%(status)s::text IS NULL OR b.status = %(status)s)
              AND (NOT %(approved_only)s OR EXISTS (SELECT 1 FROM brief_transition t
                                                     WHERE t.brief_id = b.id AND t.action = 'approve'))
            ORDER BY b.updated_at DESC LIMIT 200""",
        {"units": unit_ids, "status": status, "approved_only": approved_only},
    ).fetchall()


def set_current_revision(conn: Conn, brief_id: UUID | str, revision_no: int, status: str) -> None:
    """Point the brief at a revision and set its status."""
    conn.execute(
        """UPDATE brief SET current_revision_no = %s, status = %s, autosave_body = NULL, autosaved_at = NULL,
                  updated_at = now() WHERE id = %s""",
        (revision_no, status, brief_id),
    )


def autosave(conn: Conn, brief_id: UUID | str, body: str) -> None:
    """Store an unsaved draft body on the brief."""
    conn.execute("UPDATE brief SET autosave_body = %s, autosaved_at = now() WHERE id = %s", (body, brief_id))


def insert_transition(
    conn: Conn,
    *,
    brief_id: UUID | str,
    revision_no: int,
    unit_id: str,
    action: str,
    reason: str | None,
    approver_id: UUID | str,
) -> Row:
    """Record an approve or reject decision; the four-eyes trigger checks approvals here."""
    row = conn.execute(
        """INSERT INTO brief_transition (brief_id, revision_no, unit_id, action, reason, approver_id)
           VALUES (%s, %s, %s, %s, %s, %s) RETURNING at""",
        (brief_id, revision_no, unit_id, action, reason, approver_id),
    ).fetchone()
    assert row is not None
    return row


def set_status(conn: Conn, brief_id: UUID | str, status: str) -> None:
    """Set the brief's status."""
    conn.execute("UPDATE brief SET status = %s, updated_at = now() WHERE id = %s", (status, brief_id))
