"""I5 submit, I6 status/result, I21 cancel."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Header, Response

from rfa import contracts as c
from rfa.api.deps import Ctx, RequestId, User, Writer
from rfa.errors import ProblemError
from rfa.metrics import JOBS_SUBMITTED
from rfa.services import assistant

router = APIRouter(prefix="/assistant", tags=["assistant"])


@router.post("/jobs", status_code=202, response_model=c.JobAccepted)
def submit(
    body: c.JobIn,
    principal: Writer,
    ctx: Ctx,
    rid: RequestId,
    response: Response,
    idempotency_key: Annotated[str | None, Header(max_length=80)] = None,
) -> dict[str, object]:
    """Ask a question about a permitted unit (FR-06). Returns 202 with the queued job, or 429/503 with Retry-After.

    An Idempotency-Key makes the request safe to repeat: the same body replays the original response, a different body
    is refused. Analysts only.
    """
    try:
        accepted, replayed = assistant.submit(
            ctx, principal, body.model_dump(), idempotency_key=idempotency_key, request_id=rid
        )
    except ProblemError as exc:
        JOBS_SUBMITTED.labels(exc.code).inc()
        raise
    JOBS_SUBMITTED.labels("replayed" if replayed else "admitted").inc()
    response.headers["Location"] = f"/api/v1/assistant/jobs/{accepted['job_id']}"
    return accepted


@router.get("/jobs", response_model=list[c.JobSummary])
def my_jobs(principal: User, ctx: Ctx) -> list[dict[str, object]]:
    """The caller's recent questions, newest first, with their status."""
    return assistant.list_jobs(ctx, principal)


@router.get("/jobs/{job_id}", response_model=c.JobOut)
def get_job(job_id: str, principal: User, ctx: Ctx) -> dict[str, object]:
    """One of the caller's jobs; once succeeded, the labelled answer, its evidence and the check results."""
    return assistant.get_job(ctx, principal, _uuid_or_404(job_id))


@router.post("/jobs/{job_id}/cancel")
def cancel(job_id: str, principal: Writer, ctx: Ctx, rid: RequestId) -> dict[str, object]:
    """Cancel one of the caller's queued jobs; a running job finishes within its deadline instead (409)."""
    return assistant.cancel(ctx, principal, _uuid_or_404(job_id), rid)


def _uuid_or_404(value: str) -> str:
    import uuid

    try:
        return str(uuid.UUID(value))
    except ValueError:
        raise ProblemError(404, "job_not_found", "job not found") from None
