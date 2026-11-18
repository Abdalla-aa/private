"""I15 users and audit, I17 thresholds, I20 feedback triage, data quality; I9 feedback; I19 deletion requests."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Query

from rfa import contracts as c
from rfa.api.deps import Ctx, RequestId, User, Writer
from rfa.services import admin

router = APIRouter(tags=["admin"])


@router.get("/admin/users", response_model=list[c.UserOut])
def list_users(principal: User, ctx: Ctx) -> list[dict[str, object]]:
    """List all accounts with their roles, unit assignments and status. Administrator only."""
    return admin.list_users(ctx, principal)


@router.post("/admin/users", status_code=201, response_model=c.UserOut)
def create_user(body: c.UserIn, principal: Writer, ctx: Ctx, rid: RequestId) -> dict[str, object]:
    """Create an account with an initial password that must be changed at first sign-in. Administrator only."""
    return admin.create_user(ctx, principal, body.model_dump(), rid)


@router.patch("/admin/users/{user_id}", response_model=c.UserOut)
def update_user(user_id: str, body: c.UserPatch, principal: Writer, ctx: Ctx, rid: RequestId) -> dict[str, object]:
    """Change an account's role or active flag. Administrator only."""
    return admin.update_user(ctx, principal, user_id, body.model_dump(), rid)


@router.put("/admin/users/{user_id}/assignments", response_model=c.UserOut)
def set_assignments(user_id: str, body: c.AssignmentIn, principal: Writer, ctx: Ctx, rid: RequestId) -> dict[str, object]:
    """Replace the units an account may see; takes effect on its next request. Administrator only."""
    return admin.set_assignments(ctx, principal, user_id, body.unit_ids, rid)


@router.get("/admin/audit", response_model=list[c.AuditOut])
def audit(
    principal: User,
    ctx: Ctx,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    object_type: str | None = None,
    action: str | None = None,
) -> list[dict[str, object]]:
    """Audit metadata (actor pseudonym, action, object, time), filterable; never question text. Administrator only."""
    return admin.audit_log(ctx, principal, limit=limit, object_type=object_type, action=action)


@router.get("/admin/thresholds", response_model=list[c.ThresholdOut])
def thresholds(principal: User, ctx: Ctx) -> list[dict[str, object]]:
    """The readiness threshold in force for every unit, with the default. Administrator only."""
    return admin.thresholds(ctx, principal)


@router.put("/admin/thresholds", response_model=c.ThresholdOut)
def set_threshold(body: c.ThresholdIn, principal: Writer, ctx: Ctx, rid: RequestId) -> dict[str, object]:
    """Set one unit's threshold, or the default when no unit is given; flags follow at the next read. Administrator only."""
    return admin.set_threshold(ctx, principal, body.unit_id, body.threshold_pct, rid)


@router.get("/admin/quality")
def quality(principal: User, ctx: Ctx) -> dict[str, object]:
    """Data-quality and distribution report for the current snapshot, per source. Administrator only."""
    return admin.quality_report(ctx, principal)


@router.get("/admin/feedback", response_model=list[c.FeedbackItem])
def list_feedback(
    principal: User, ctx: Ctx, status: Literal["new", "triaged", "regression_case", "dismissed"] | None = None
) -> list[dict[str, object]]:
    """Reported problems with answers, optionally filtered by triage status. Administrator only."""
    return admin.list_feedback(ctx, principal, status)


@router.patch("/admin/feedback/{feedback_id}", response_model=c.FeedbackItem)
def triage(feedback_id: str, body: c.FeedbackTriage, principal: Writer, ctx: Ctx, rid: RequestId) -> dict[str, object]:
    """Triage a report: mark it triaged or dismissed, or make it a sanitised regression case. Administrator only."""
    return admin.triage_feedback(ctx, principal, feedback_id, body.triage_status, body.note, rid)


@router.post("/feedback", status_code=201, response_model=c.FeedbackOut)
def submit_feedback(body: c.FeedbackIn, principal: Writer, ctx: Ctx, rid: RequestId) -> dict[str, object]:
    """Report a problem with an answer or a brief (FR-09). Analysts and leaders."""
    return admin.submit_feedback(ctx, principal, body.model_dump(), rid)


@router.post("/me/deletion-requests", status_code=201, response_model=c.DeletionRequestOut)
def delete_my_data(body: c.DeletionRequestIn, principal: Writer, ctx: Ctx, rid: RequestId) -> dict[str, object]:
    """Delete the caller's questions and results now (FR-11); refused while one of their jobs runs."""
    return admin.delete_my_data(ctx, principal, rid)


@router.get("/me/deletion-requests", response_model=list[c.DeletionRequestOut])
def my_deletion_requests(principal: User, ctx: Ctx) -> list[dict[str, object]]:
    """The caller's past deletion requests and what each removed."""
    return admin.my_deletion_requests(ctx, principal)
