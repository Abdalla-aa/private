"""Sign-in, sessions and password changes (FR-01, ADR-07, NFR-03)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime

from rfa.errors import ProblemError
from rfa.repositories import ops
from rfa.repositories import users as user_repo
from rfa.security.passwords import HashingBusy, password_problems
from rfa.security.tokens import new_csrf_token, new_session_token, token_digest
from rfa.services.context import AppContext, Principal

log = logging.getLogger(__name__)


@dataclass
class LoginResult:
    """A new session: its token, CSRF token and whether the password must be changed first."""

    token: str
    csrf_token: str
    must_change_password: bool
    absolute_expiry: datetime


def _verify(ctx: AppContext, password_hash: str | None, password: str) -> bool:
    try:
        return ctx.hasher.verify(password_hash, password)
    except HashingBusy as exc:
        raise ProblemError(429, "rate_limited", "sign-in is busy; try again in a few seconds", retry_after_s=2) from exc


def login(ctx: AppContext, *, username: str, password: str, client_ip: str, request_id: str) -> LoginResult:
    """Check credentials with per-username+IP throttling; one generic error for every failure."""
    username = username.strip().lower()
    with ctx.db.tx() as conn:
        throttle = user_repo.get_throttle(conn, username, client_ip)
        if throttle and throttle["blocked"]:
            raise ProblemError(429, "login_throttled", "too many failed sign-ins; wait and try again", retry_after_s=30)
        user = user_repo.get_by_username(conn, username)
    ok = _verify(ctx, user["password_hash"] if user else None, password)
    if not ok or user is None or not user["is_active"]:
        # Record the failure in its own committed transaction, then refuse (raising inside it would roll it back).
        with ctx.db.tx() as conn:
            user_repo.record_failure(conn, username, client_ip, ctx.settings.login_free_failures)
            ops.audit(
                conn,
                actor_ref=ctx.actor(str(user["id"])) if user else "anonymous",
                action="auth.login_failed",
                object_type="session",
                object_id="-",
                request_id=request_id,
            )
        raise ProblemError(401, "invalid_credentials", "username or password is wrong")
    with ctx.db.tx() as conn:
        user_repo.reset_throttle(conn, username, client_ip)
        token, digest = new_session_token()
        csrf = new_csrf_token()
        expiry = user_repo.insert_session(
            conn, token_sha256=digest, user_id=user["id"], csrf_token=csrf, absolute_h=ctx.settings.session_absolute_h
        )
        ops.audit(
            conn,
            actor_ref=ctx.actor(str(user["id"])),
            action="auth.login",
            object_type="session",
            object_id=digest.hex()[:12],
            request_id=request_id,
        )
    return LoginResult(
        token=token, csrf_token=csrf, must_change_password=bool(user["must_change_password"]), absolute_expiry=expiry
    )


def authenticate(ctx: AppContext, token: str | None) -> Principal | None:
    """Resolve the session cookie to a principal; the unit list is re-read on every request."""
    if not token:
        return None
    digest = token_digest(token)
    with ctx.db.tx() as conn:
        row = user_repo.get_live_session(conn, digest, ctx.settings.session_idle_min)
        if row is None:
            return None
        user_repo.touch_session(conn, digest)
        units = user_repo.units_for(conn, row["user_id"])
    user_id = str(row["user_id"])
    return Principal(
        user_id=user_id,
        username=row["username"],
        role=row["role"],
        units=units,
        csrf_token=row["csrf_token"],
        must_change_password=bool(row["must_change_password"]),
        token_sha256=digest,
        absolute_expiry=row["absolute_expiry"],
        actor_ref=ctx.actor(user_id),
    )


def logout(ctx: AppContext, principal: Principal, request_id: str) -> None:
    """Revoke the caller's session and audit the sign-out."""
    with ctx.db.tx() as conn:
        user_repo.revoke_session(conn, principal.token_sha256)
        ops.audit(
            conn,
            actor_ref=principal.actor_ref,
            action="auth.logout",
            object_type="session",
            object_id=principal.token_sha256.hex()[:12],
            request_id=request_id,
        )


def change_password(ctx: AppContext, principal: Principal, *, current: str, new: str, request_id: str) -> None:
    """I18: verify the current password, apply the policy, revoke the user's other sessions."""
    with ctx.db.tx() as conn:
        user = user_repo.get_by_id(conn, principal.user_id)
    assert user is not None
    if not _verify(ctx, user["password_hash"], current):
        raise ProblemError(401, "invalid_credentials", "current password is wrong")
    problems = password_problems(new, principal.username, ctx.settings.min_password_length)
    if new == current:
        problems.append("must differ from the current password")
    if problems:
        raise ProblemError(422, "weak_password", "new password needs: " + "; ".join(problems))
    try:
        new_hash = ctx.hasher.hash(new)
    except HashingBusy as exc:
        raise ProblemError(429, "rate_limited", "busy; try again in a few seconds", retry_after_s=2) from exc
    with ctx.db.tx() as conn:
        user_repo.set_password(conn, principal.user_id, new_hash, must_change=False)
        revoked = user_repo.revoke_user_sessions(conn, principal.user_id, keep=principal.token_sha256)
        ops.audit(
            conn,
            actor_ref=principal.actor_ref,
            action="auth.password_changed",
            object_type="app_user",
            object_id=principal.user_id,
            request_id=request_id,
            details={"other_sessions_revoked": revoked},
        )
