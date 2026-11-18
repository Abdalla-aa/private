"""Opaque session tokens, CSRF tokens and audit pseudonyms (ADR-07, E.5)."""

from __future__ import annotations

import hashlib
import hmac
import secrets


def new_session_token() -> tuple[str, bytes]:
    """Return a 256-bit URL-safe token for the cookie and the SHA-256 digest that is stored instead of it."""
    token = secrets.token_urlsafe(32)
    return token, token_digest(token)


def token_digest(token: str) -> bytes:
    """SHA-256 of a session token; only the digest is stored."""
    return hashlib.sha256(token.encode("utf-8")).digest()


def new_csrf_token() -> str:
    """A new random CSRF token."""
    return secrets.token_urlsafe(32)


def csrf_matches(expected: str, supplied: str | None) -> bool:
    """Constant-time comparison of the supplied CSRF token with the session's."""
    return bool(supplied) and hmac.compare_digest(expected, supplied or "")


def actor_ref(pepper: str, user_id: str) -> str:
    """HMAC-SHA256 pseudonym of a user id, used in logs and audit rows instead of names (stable across rebuilds)."""
    digest = hmac.new(pepper.encode("utf-8"), user_id.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"u_{digest[:16]}"


def request_fingerprint(payload: bytes) -> str:
    """SHA-256 of a request body, stored with an idempotency key to detect key reuse with a different body."""
    return hashlib.sha256(payload).hexdigest()
