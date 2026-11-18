"""I1 sign-in, sign-out and session info; I18 password change."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response

from rfa import contracts as c
from rfa.api.deps import SESSION_COOKIE, Ctx, RequestId, User, Writer, client_ip
from rfa.metrics import LOGINS
from rfa.services import auth

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=c.LoginOut)
def login(body: c.LoginIn, request: Request, response: Response, ctx: Ctx, rid: RequestId) -> dict[str, object]:
    """Sign in. Sets the session cookie and returns the CSRF token for later state-changing requests.

    A wrong password and an unknown user get the same 401; when all password-hashing slots are busy the answer is 429.
    """
    try:
        result = auth.login(ctx, username=body.username, password=body.password, client_ip=client_ip(request), request_id=rid)
    except Exception:
        LOGINS.labels("failed").inc()
        raise
    LOGINS.labels("ok").inc()
    response.set_cookie(
        SESSION_COOKIE,
        result.token,
        httponly=True,
        secure=ctx.settings.cookie_secure,
        samesite="strict",
        path="/",
        max_age=ctx.settings.session_absolute_h * 3600,
    )
    return {"ok": True, "csrf_token": result.csrf_token, "must_change_password": result.must_change_password}


@router.post("/logout", status_code=204)
def logout(principal: Writer, response: Response, ctx: Ctx, rid: RequestId) -> Response:
    """Sign out: revokes the session at once and clears the cookie."""
    auth.logout(ctx, principal, rid)
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.status_code = 204
    return response


@router.get("/me", response_model=c.Me)
def me(principal: User, ctx: Ctx) -> dict[str, object]:
    """The signed-in user: role, permitted units, whether the assistant is enabled and which model mode runs."""
    return {
        "user_id": principal.user_id,
        "username": principal.username,
        "role": principal.role,
        "units": principal.units,
        "csrf_token": principal.csrf_token,
        "must_change_password": principal.must_change_password,
        "session_expires_at": principal.absolute_expiry,
        "idle_timeout_s": ctx.settings.session_idle_min * 60,
        "llm_mode": ctx.settings.llm_mode,
        "assistant_enabled": ctx.settings.assistant_enabled,
    }


@router.post("/password", status_code=204)
def change_password(body: c.PasswordChangeIn, principal: Writer, ctx: Ctx, rid: RequestId) -> Response:
    """Change the caller's password; required at first sign-in for administrator-set passwords."""
    auth.change_password(ctx, principal, current=body.current_password, new=body.new_password, request_id=rid)
    return Response(status_code=204)
