"""Domain errors and their RFC 9457 problem representation (L.1).

Services raise ``ProblemError`` with a stable error code; the API layer renders it as ``application/problem+json``.
"""

from __future__ import annotations

from typing import Literal

ErrorCode = Literal[
    "invalid_credentials",
    "login_throttled",
    "unauthenticated",
    "csrf_failed",
    "role_forbidden",
    "password_change_required",
    "weak_password",
    "unit_not_found",
    "job_not_found",
    "brief_not_found",
    "evidence_not_found",
    "insufficient_history",
    "input_too_long",
    "validation_error",
    "idempotency_key_reused",
    "assistant_unavailable",
    "assistant_disabled",
    "user_job_limit",
    "assistant_busy",
    "job_running",
    "job_finished",
    "revision_conflict",
    "already_decided",
    "reason_required",
    "self_approval_forbidden",
    "username_taken",
    "db_unavailable",
    "not_found",
    "rate_limited",
    "internal_error",
]

PROBLEM_BASE = "https://rfa.local/problems/"


class ProblemError(Exception):
    """An expected failure with an HTTP status and a stable code."""

    def __init__(self, status: int, code: ErrorCode, detail: str, *, retry_after_s: int | None = None) -> None:
        super().__init__(f"{code}: {detail}")
        self.status = status
        self.code = code
        self.detail = detail
        self.retry_after_s = retry_after_s

    def to_problem(self) -> dict[str, object]:
        """The RFC 9457 problem document for this error."""
        body: dict[str, object] = {
            "type": PROBLEM_BASE + self.code,
            "title": self.code,
            "status": self.status,
            "detail": self.detail,
        }
        if self.retry_after_s is not None:
            body["retry_after_s"] = self.retry_after_s
        return body


def not_found(code: ErrorCode, what: str) -> ProblemError:
    """404 for objects that do not exist *or* are outside the caller's scope (no existence oracle)."""
    return ProblemError(404, code, f"{what} not found")


def forbidden(detail: str = "your role cannot do this") -> ProblemError:
    """A 403 problem for an action the caller's role may not take."""
    return ProblemError(403, "role_forbidden", detail)
