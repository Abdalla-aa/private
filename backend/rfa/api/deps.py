"""Request dependencies: context, authenticated principal, CSRF check and client address."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header, Request

from rfa.errors import ProblemError
from rfa.logs import actor_ref_var, request_id_var
from rfa.security.tokens import csrf_matches
from rfa.services import auth
from rfa.services.context import AppContext, Principal

SESSION_COOKIE = "rfa_session"
# Paths a user who must change their password may still call.
PASSWORD_CHANGE_ALLOWED = {"/api/v1/auth/me", "/api/v1/auth/logout", "/api/v1/auth/password"}


def get_ctx(request: Request) -> AppContext:
    return request.app.state.ctx  # type: ignore[no-any-return]


def request_id() -> str:
    return request_id_var.get()


def client_ip(request: Request) -> str:
    """The edge proxy sets X-Real-IP; the API is reachable only through it."""
    return request.headers.get("x-real-ip") or (request.client.host if request.client else "unknown")


def current_principal(request: Request, ctx: Annotated[AppContext, Depends(get_ctx)]) -> Principal:
    principal = auth.authenticate(ctx, request.cookies.get(SESSION_COOKIE))
    if principal is None:
        raise ProblemError(401, "unauthenticated", "sign in to continue")
    actor_ref_var.set(principal.actor_ref)
    if principal.must_change_password and request.url.path not in PASSWORD_CHANGE_ALLOWED:
        raise ProblemError(403, "password_change_required", "change your password before continuing")
    return principal


def csrf_principal(
    principal: Annotated[Principal, Depends(current_principal)],
    x_csrf_token: Annotated[str | None, Header()] = None,
) -> Principal:
    """State-changing calls must echo the session's CSRF token (SameSite=Strict is the first defence)."""
    if not csrf_matches(principal.csrf_token, x_csrf_token):
        raise ProblemError(403, "csrf_failed", "missing or wrong X-CSRF-Token header")
    return principal


Ctx = Annotated[AppContext, Depends(get_ctx)]
User = Annotated[Principal, Depends(current_principal)]
Writer = Annotated[Principal, Depends(csrf_principal)]
RequestId = Annotated[str, Depends(request_id)]
