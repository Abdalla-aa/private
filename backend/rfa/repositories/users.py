"""Users, unit assignments, sessions and login throttling (tables without row-level security)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from rfa.db import Conn

Row = dict[str, Any]


# ------------------------------------------------------------------ users
def get_by_username(conn: Conn, username: str) -> Row | None:
    """The account with this username, or None."""
    return conn.execute("SELECT * FROM app_user WHERE username = %s", (username,)).fetchone()


def get_by_id(conn: Conn, user_id: UUID | str) -> Row | None:
    """The account with this id, or None."""
    return conn.execute("SELECT * FROM app_user WHERE id = %s", (user_id,)).fetchone()


def create(conn: Conn, *, username: str, password_hash: str, role: str, must_change_password: bool = True) -> UUID:
    """Create an account and return its id."""
    row = conn.execute(
        """INSERT INTO app_user (username, password_hash, role, must_change_password)
           VALUES (%s, %s, %s, %s) RETURNING id""",
        (username, password_hash, role, must_change_password),
    ).fetchone()
    assert row is not None
    return UUID(str(row["id"]))


def set_password(conn: Conn, user_id: UUID | str, password_hash: str, *, must_change: bool) -> None:
    """Store a new password hash and whether it must be changed at next sign-in."""
    conn.execute(
        """UPDATE app_user SET password_hash = %s, must_change_password = %s, password_changed_at = now()
           WHERE id = %s""",
        (password_hash, must_change, user_id),
    )


def update(conn: Conn, user_id: UUID | str, *, role: str | None, is_active: bool | None) -> None:
    """Change an account's role and/or active flag."""
    conn.execute(
        """UPDATE app_user SET role = coalesce(%s, role), is_active = coalesce(%s, is_active) WHERE id = %s""",
        (role, is_active, user_id),
    )


def list_all(conn: Conn) -> list[Row]:
    """All accounts with their unit assignments."""
    return conn.execute(
        """SELECT u.id, u.username, u.role, u.is_active, u.must_change_password,
                  coalesce(array_agg(a.unit_id ORDER BY a.unit_id) FILTER (WHERE a.unit_id IS NOT NULL), '{}') AS units
             FROM app_user u LEFT JOIN user_unit_assignment a ON a.user_id = u.id
            GROUP BY u.id ORDER BY u.username"""
    ).fetchall()


def units_for(conn: Conn, user_id: UUID | str) -> list[str]:
    """The units an account is assigned to."""
    rows = conn.execute(
        """SELECT a.unit_id FROM user_unit_assignment a JOIN unit u ON u.id = a.unit_id
            WHERE a.user_id = %s AND u.is_active ORDER BY a.unit_id""",
        (user_id,),
    ).fetchall()
    return [r["unit_id"] for r in rows]


def set_assignments(conn: Conn, user_id: UUID | str, unit_ids: list[str]) -> None:
    """Replace an account's unit assignments."""
    conn.execute("DELETE FROM user_unit_assignment WHERE user_id = %s", (user_id,))
    for unit_id in sorted(set(unit_ids)):
        conn.execute("INSERT INTO user_unit_assignment (user_id, unit_id) VALUES (%s, %s)", (user_id, unit_id))


def display_names(conn: Conn, ids: list[UUID | str]) -> dict[str, str]:
    """Usernames by account id, for showing who wrote or approved a revision."""
    if not ids:
        return {}
    rows = conn.execute("SELECT id, username FROM app_user WHERE id = ANY(%s)", ([str(i) for i in ids],)).fetchall()
    return {str(r["id"]): r["username"] for r in rows}


# ------------------------------------------------------------------ sessions
def insert_session(conn: Conn, *, token_sha256: bytes, user_id: UUID | str, csrf_token: str, absolute_h: int) -> datetime:
    """Store a new session by token digest and return its absolute expiry."""
    row = conn.execute(
        """INSERT INTO session (token_sha256, user_id, csrf_token, absolute_expiry)
           VALUES (%s, %s, %s, now() + make_interval(hours => %s)) RETURNING absolute_expiry""",
        (token_sha256, user_id, csrf_token, absolute_h),
    ).fetchone()
    assert row is not None
    return row["absolute_expiry"]  # type: ignore[no-any-return]


def get_live_session(conn: Conn, token_sha256: bytes, idle_min: int) -> Row | None:
    """The session with its user, if not revoked, not past its absolute expiry and not idle too long."""
    return conn.execute(
        """SELECT s.token_sha256, s.csrf_token, s.absolute_expiry, s.last_seen_at,
                  u.id AS user_id, u.username, u.role, u.is_active, u.must_change_password
             FROM session s JOIN app_user u ON u.id = s.user_id
            WHERE s.token_sha256 = %s AND s.revoked_at IS NULL
              AND s.absolute_expiry > now()
              AND s.last_seen_at > now() - make_interval(mins => %s)
              AND u.is_active""",
        (token_sha256, idle_min),
    ).fetchone()


def touch_session(conn: Conn, token_sha256: bytes) -> None:
    """Refresh the session's idle timer, at most every 15 seconds."""
    conn.execute(
        "UPDATE session SET last_seen_at = now() WHERE token_sha256 = %s AND last_seen_at < now() - interval '15 seconds'",
        (token_sha256,),
    )


def revoke_session(conn: Conn, token_sha256: bytes) -> None:
    """Revoke one session."""
    conn.execute("UPDATE session SET revoked_at = now() WHERE token_sha256 = %s AND revoked_at IS NULL", (token_sha256,))


def revoke_user_sessions(conn: Conn, user_id: UUID | str, *, keep: bytes | None = None) -> int:
    """Revoke all of a user's sessions except ``keep``; returns how many."""
    cur = conn.execute(
        """UPDATE session SET revoked_at = now()
            WHERE user_id = %s AND revoked_at IS NULL AND (%s::bytea IS NULL OR token_sha256 <> %s::bytea)""",
        (user_id, keep, keep),
    )
    return cur.rowcount


# ------------------------------------------------------------------ login throttling
def get_throttle(conn: Conn, username: str, client_ip: str) -> Row | None:
    """The sign-in throttle state for a username and client address."""
    return conn.execute(
        "SELECT failures, next_allowed_at, next_allowed_at > now() AS blocked FROM login_throttle "
        "WHERE username = %s AND client_ip = %s",
        (username, client_ip),
    ).fetchone()


def record_failure(conn: Conn, username: str, client_ip: str, free_failures: int) -> int:
    """Count a failed login; after ``free_failures`` failures each new one doubles the wait (1 s, 2 s, 4 s ... 300 s)."""
    row = conn.execute(
        """INSERT INTO login_throttle (username, client_ip, failures, updated_at) VALUES (%s, %s, 1, now())
           ON CONFLICT (username, client_ip) DO UPDATE SET failures = login_throttle.failures + 1, updated_at = now()
           RETURNING failures""",
        (username, client_ip),
    ).fetchone()
    assert row is not None
    failures = int(row["failures"])
    if failures > free_failures:
        delay = min(300, 2 ** (failures - free_failures - 1))
        conn.execute(
            "UPDATE login_throttle SET next_allowed_at = now() + make_interval(secs => %s) "
            "WHERE username = %s AND client_ip = %s",
            (delay, username, client_ip),
        )
    return failures


def reset_throttle(conn: Conn, username: str, client_ip: str) -> None:
    """Clear the sign-in throttle after a successful sign-in."""
    conn.execute(
        "UPDATE login_throttle SET failures = 0, next_allowed_at = NULL, updated_at = now() "
        "WHERE username = %s AND client_ip = %s",
        (username, client_ip),
    )
