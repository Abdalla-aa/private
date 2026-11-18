"""I7 create/edit/autosave, I8 transitions, I16 list/read, I14 evidence."""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Header, Query, Response

from rfa import contracts as c
from rfa.api.deps import Ctx, RequestId, User, Writer
from rfa.errors import ProblemError
from rfa.services import briefs

router = APIRouter(tags=["briefs"])


def _brief_id(value: str) -> str:
    try:
        return str(uuid.UUID(value))
    except ValueError:
        raise ProblemError(404, "brief_not_found", "brief not found") from None


@router.get("/briefs", response_model=c.BriefList)
def list_briefs(
    principal: User,
    ctx: Ctx,
    unit_id: str | None = None,
    status: Annotated[Literal["draft", "approved", "rejected"] | None, Query()] = None,
) -> dict[str, object]:
    """Briefs the caller may see, filterable by unit and status; leaders see approved briefs only."""
    return {"items": briefs.list_briefs(ctx, principal, unit_id, status)}


@router.post("/briefs", status_code=201, response_model=c.BriefOut)
def create_brief(body: c.BriefCreate, principal: Writer, ctx: Ctx, rid: RequestId) -> dict[str, object]:
    """Create a draft brief for a unit, optionally from an assistant answer whose evidence it freezes."""
    brief_id = briefs.create(
        ctx,
        principal,
        unit_id=body.unit_id,
        title=body.title,
        source_job_id=str(body.source_job_id) if body.source_job_id else None,
        request_id=rid,
    )
    return briefs.get(ctx, principal, brief_id)


@router.get("/briefs/{brief_id}", response_model=c.BriefOut)
def get_brief(brief_id: str, principal: User, ctx: Ctx) -> dict[str, object]:
    """A brief with its current revision, history and the caller's allowed actions."""
    return briefs.get(ctx, principal, _brief_id(brief_id))


@router.patch("/briefs/{brief_id}", response_model=c.BriefOut)
def edit_brief(
    brief_id: str,
    body: c.BriefPatch,
    principal: Writer,
    ctx: Ctx,
    rid: RequestId,
    if_match: Annotated[str | None, Header()] = None,
) -> dict[str, object]:
    """Save a new revision. Send the current revision number in If-Match; a stale or missing one gets 409."""
    expected = int(if_match.strip('"')) if if_match and if_match.strip('"').isdigit() else None
    briefs.edit(ctx, principal, _brief_id(brief_id), body.body_markdown, expected, rid)
    return briefs.get(ctx, principal, _brief_id(brief_id))


@router.put("/briefs/{brief_id}/autosave", status_code=204)
def autosave(brief_id: str, body: c.BriefAutosave, principal: Writer, ctx: Ctx) -> Response:
    """Store an unsaved draft of the caller's edit without creating a revision."""
    briefs.autosave(ctx, principal, _brief_id(brief_id), body.body_markdown)
    return Response(status_code=204)


@router.post("/briefs/{brief_id}/transitions", response_model=c.TransitionOut)
def transition(brief_id: str, body: c.TransitionIn, principal: Writer, ctx: Ctx, rid: RequestId) -> dict[str, object]:
    """Approve or reject a submitted revision (FR-07).

    Approval of an AI-assisted brief by anyone who wrote a revision since it became AI-assisted is refused by the
    service and, independently, by the database trigger ``rfa_four_eyes`` (RF001).
    """
    return briefs.transition(
        ctx,
        principal,
        _brief_id(brief_id),
        action=body.action,
        revision_no=body.revision_no,
        reason=body.reason,
        request_id=rid,
    )


@router.get("/briefs/{brief_id}/revisions/{revision_no}/evidence", response_model=list[c.FrozenEvidence])
def revision_evidence(brief_id: str, revision_no: int, principal: User, ctx: Ctx) -> list[dict[str, object]]:
    """The evidence frozen into one revision, exactly as it was when the revision was saved."""
    return briefs.revision_evidence(ctx, principal, _brief_id(brief_id), revision_no)


@router.get("/evidence/{evidence_id}", response_model=c.EvidenceOut)
def evidence(evidence_id: str, principal: User, ctx: Ctx) -> dict[str, object]:
    """One evidence item the caller may see, for the citation drawer."""
    return briefs.evidence(ctx, principal, evidence_id)
