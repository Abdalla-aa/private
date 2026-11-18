"""Browser-facing request and response models (interfaces I1-I21, Section L of the architecture).

Every model rejects unknown fields, so a client sending a misspelt key gets a 422 instead of silent data loss.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

UnitId = Annotated[str, StringConstraints(pattern=r"^U\d{2}$")]
YearMonth = Annotated[str, StringConstraints(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]
EvidenceId = Annotated[
    str,
    StringConstraints(
        pattern=r"^(EV-[A-Z]{3}-U\d{2}-\d{4}-\d{2}@v\d+|FC-U\d{2}-\d{4}-\d{2}@[0-9a-f]{8}|DOC-[A-Z]{3}-\d{3}#c\d+@v\d+)$"
    ),
]
Language = Literal["en", "ar"]
Role = Literal["analyst", "leader", "admin", "probe"]
Flag = Literal["lower_bound_below_threshold", "interval_below_threshold", "large_movement"]
FcName = Literal["p10_h3", "p50_h3", "p90_h3", "p10_h6", "p50_h6", "p90_h6", "p10_h12", "p50_h12", "p90_h12"]
Horizon = Literal[3, 6, 12]
JobStatus = Literal["queued", "running", "succeeded", "failed", "cancelled"]
JobErrorCode = Literal["forbidden", "deadline_exceeded", "llm_unavailable", "invalid_output", "worker_interrupted"]
BriefStatus = Literal["draft", "approved", "rejected"]
Password = Annotated[str, StringConstraints(min_length=1, max_length=256)]


class Strict(BaseModel):
    """Base for every API model: unknown fields are rejected."""

    model_config = ConfigDict(extra="forbid")


class Problem(Strict):
    """RFC 9457 problem document returned for every error, with a stable ``code``."""

    type: str
    title: str
    status: int
    detail: str
    retry_after_s: int | None = None


# ------------------------------------------------------------------ I1 auth, I18 password change
class LoginIn(Strict):
    """Sign-in request."""

    username: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    password: Password


class LoginOut(Strict):
    """Sign-in response: the CSRF token for later state-changing requests, and whether the password must change."""

    ok: Literal[True] = True
    csrf_token: str
    must_change_password: bool


class Me(Strict):
    """The signed-in user, their units, and the assistant's availability and model mode."""

    user_id: UUID
    username: str
    role: Role
    units: list[UnitId]
    csrf_token: str
    must_change_password: bool
    session_expires_at: datetime
    idle_timeout_s: int
    llm_mode: Literal["ollama", "mock"]
    assistant_enabled: bool


class PasswordChangeIn(Strict):
    """Password change: the current password and a new one that meets the policy (at least 12 characters)."""

    current_password: Password
    new_password: Annotated[str, StringConstraints(min_length=12, max_length=256)]


# ------------------------------------------------------------------ units and I2 readiness
class UnitOut(Strict):
    """A unit the caller may see."""

    unit_id: UnitId
    name: str


class SourceQuality(Strict):
    """Quality of one source in the current snapshot: completeness, freshness and quarantined rows."""

    completeness: Annotated[float, Field(ge=0, le=1)]
    freshness_days: int
    quarantined_rows: int


class ReadinessPoint(Strict):
    """One month of readiness: ready and assigned assets."""

    month: YearMonth
    ready_assets: int
    assigned_assets: Annotated[int, Field(gt=0)]
    readiness_pct: Annotated[float, Field(ge=0, le=100)]


class ReadinessOut(Strict):
    """A unit's readiness history with the snapshot it comes from and per-source quality."""

    unit_id: UnitId
    snapshot_version: str
    stale: bool
    as_of: YearMonth
    series: list[ReadinessPoint]
    quality: dict[str, SourceQuality]


class ContextPoint(Strict):
    """One month of supporting figures: budget execution, maintenance backlog and staffing."""

    month: YearMonth
    budget_execution_pct: float | None = None
    open_work_orders: int | None = None
    staffing_pct: float | None = None


class UnitContextOut(Strict):
    """Latest values from the three supporting sources (budget, maintenance, personnel)."""

    unit_id: UnitId
    snapshot_version: str
    series: list[ContextPoint]


# ------------------------------------------------------------------ I3 forecast
class ForecastPoint(Strict):
    """One forecast month: the 10th, 50th and 90th percentiles."""

    month: YearMonth
    p10: float
    p50: float
    p90: float


class ForecastOut(Strict):
    """A forecast view for one horizon with its interval, threshold flags and provenance."""

    unit_id: UnitId
    as_of: YearMonth
    horizon: Horizon
    points: list[ForecastPoint]
    last_actual: float
    threshold: float
    flags: list[Flag]
    model_used: Literal["ets", "seasonal_naive"]
    model_spec: str
    policy: str
    band_method: str
    history_months: int
    short_history: bool
    fallback: bool
    clipped: bool
    snapshot_version: str
    release_manifest_id: str
    forecast_card_id: EvidenceId
    cache: Literal["hit", "miss"]


# ------------------------------------------------------------------ I5 / I6 / I21 assistant jobs
class JobIn(Strict):
    """A question to the assistant about one unit, in English or Arabic (at most 1,000 characters)."""

    unit_id: UnitId
    kind: Literal["answer", "brief"] = "answer"
    language: Language
    question: Annotated[str, StringConstraints(min_length=3, max_length=1000)]
    horizon_months: Horizon = 6


class JobAccepted(Strict):
    """A queued job: its id, place in the queue and deadline."""

    job_id: UUID
    status: Literal["queued"] = "queued"
    queue_position: Annotated[int, Field(ge=1, le=4)]
    deadline_at: datetime
    replayed: bool = False


class ForecastValue(Strict):
    """A forecast value quoted in an answer."""

    name: FcName
    value: float


class ClaimOut(Strict):
    """One statement of an answer with the full ids of the evidence that supports it."""

    text: str
    evidence_ids: Annotated[list[EvidenceId], Field(min_length=1, max_length=3)]
    refs: list[str]
    forecast_values: list[ForecastValue] = []


class AnswerOut(Strict):
    """A checked answer with its label (the mock is labelled 'no AI'), status, summary and claims."""

    schema_version: Literal["rfa.answer.v3"]
    language: Language
    label: str
    status: Literal["answered", "insufficient_evidence", "clarification_needed"]
    summary: str
    claims: list[ClaimOut] = []


class ForecastSummary(Strict):
    """The forecast facts an answer was given, at the job's horizon."""

    horizon: Horizon
    p10: float
    p50: float
    p90: float
    threshold: float
    flags: list[Flag]
    fallback: bool
    policy: str
    forecast_card_id: EvidenceId


class EvidenceRef(Strict):
    """One piece of evidence shown to the model, under its alias."""

    evidence_id: EvidenceId
    alias: str
    source: str
    reporting_month: YearMonth | None = None
    body: str


class Checks(Strict):
    """How many of the eight output checks passed, the first failing one, and whether retrieval was degraded."""

    passed: Annotated[int, Field(ge=0, le=8)]
    failed_check: str | None = None
    retrieval_degraded: bool


class JobOut(Strict):
    """A job and, once it succeeded, its answer, evidence, checks, model and timings."""

    job_id: UUID
    unit_id: UnitId
    language: Language
    status: JobStatus
    question: str
    created_at: datetime
    error_code: JobErrorCode | None = None
    result: AnswerOut | None = None
    forecast: ForecastSummary | None = None
    evidence: list[EvidenceRef] = []
    checks: Checks | None = None
    model: str | None = None
    snapshot_version: str | None = None
    index_version: str | None = None
    release_manifest_id: str | None = None
    timing_ms: dict[str, int] = {}


class JobSummary(Strict):
    """One line of the caller's question history."""

    job_id: UUID
    unit_id: UnitId
    language: Language
    status: JobStatus
    question: str
    created_at: datetime


# ------------------------------------------------------------------ I7 / I8 / I16 briefs, I14 evidence
class BriefCreate(Strict):
    """A new draft brief, optionally from an assistant job whose evidence it freezes."""

    unit_id: UnitId
    title: Annotated[str, StringConstraints(min_length=3, max_length=120)]
    source_job_id: UUID | None = None


class BriefPatch(Strict):
    """A new revision's Markdown body."""

    body_markdown: Annotated[str, StringConstraints(min_length=1, max_length=20000)]


class BriefAutosave(Strict):
    """An unsaved draft body."""

    body_markdown: Annotated[str, StringConstraints(max_length=20000)]


class FrozenEvidence(Strict):
    """Evidence frozen into a revision, in both languages."""

    evidence_id: str
    alias: str
    body_en: str
    body_ar: str
    snapshot_version: str
    frozen_at: datetime


class RevisionInfo(Strict):
    """One revision in a brief's history: author, time and review decision."""

    revision_no: int
    created_by: str
    created_at: datetime
    ai_sourced: bool
    decision: Literal["approve", "reject"] | None = None
    decided_by: str | None = None
    reason: str | None = None


class BriefOut(Strict):
    """A brief with its current revision, history and the caller's allowed actions."""

    brief_id: UUID
    unit_id: UnitId
    title: str
    status: BriefStatus
    ai_sourced: bool
    revision_no: int
    current_revision_no: int
    body_markdown: str
    autosave_body: str | None = None
    source_job_id: UUID | None = None
    created_by: str
    frozen_evidence: list[FrozenEvidence] = []
    revisions: list[RevisionInfo] = []
    can_approve: bool = False
    approval_blocked_reason: str | None = None


class BriefSummary(Strict):
    """One line of the brief list."""

    brief_id: UUID
    unit_id: UnitId
    title: str
    status: BriefStatus
    ai_sourced: bool
    current_revision_no: int
    last_approved_revision_no: int | None = None
    updated_at: datetime


class BriefList(Strict):
    """Briefs the caller may see."""

    items: list[BriefSummary]


class TransitionIn(Strict):
    """A review decision on one revision: approve or reject, with an optional reason."""

    action: Literal["approve", "reject"]
    revision_no: Annotated[int, Field(ge=1)]
    reason: Annotated[str, StringConstraints(max_length=1000)] | None = None


class TransitionOut(Strict):
    """The recorded review decision."""

    brief_id: UUID
    revision_no: int
    action: Literal["approve", "reject"]
    approver: str
    at: datetime


class EvidenceOut(Strict):
    """One evidence item for the citation drawer."""

    evidence_id: str
    unit_id: UnitId | None = None
    source: str
    reporting_month: YearMonth | None = None
    body_en: str
    body_ar: str


# ------------------------------------------------------------------ I9 / I20 feedback
class FeedbackIn(Strict):
    """A problem report about a job or a brief revision."""

    target_type: Literal["job", "brief_revision"]
    target_id: Annotated[str, StringConstraints(min_length=1, max_length=80)]
    category: Literal["wrong_fact", "wrong_citation", "wrong_language", "unhelpful", "other"]
    comment: Annotated[str, StringConstraints(max_length=1000)] = ""


class FeedbackOut(Strict):
    """A stored problem report."""

    feedback_id: UUID
    triage_status: Literal["new"] = "new"


class FeedbackItem(Strict):
    """A problem report as the administrator sees it."""

    feedback_id: UUID
    unit_id: UnitId
    target_type: str
    target_id: str
    category: str
    comment: str
    created_at: datetime
    triage_status: Literal["new", "triaged", "regression_case", "dismissed"]
    triage_note: str | None = None


class FeedbackTriage(Strict):
    """A triage decision on a report."""

    triage_status: Literal["triaged", "regression_case", "dismissed"]
    note: Annotated[str, StringConstraints(max_length=500)] | None = None


# ------------------------------------------------------------------ I15 / I17 / I19 admin, thresholds, deletion
class UserIn(Strict):
    """A new account: username, role, initial password and units."""

    username: Annotated[str, StringConstraints(pattern=r"^[a-z0-9_.-]{3,64}$")]
    role: Literal["analyst", "leader", "admin"]
    initial_password: Annotated[str, StringConstraints(min_length=12, max_length=256)]
    units: Annotated[list[UnitId], Field(max_length=60)] = []


class UserPatch(Strict):
    """A change to an account's role or active flag."""

    role: Literal["analyst", "leader", "admin"] | None = None
    is_active: bool | None = None


class UserOut(Strict):
    """An account as the administrator sees it."""

    user_id: UUID
    username: str
    role: Role
    is_active: bool
    must_change_password: bool
    units: list[UnitId]


class AssignmentIn(Strict):
    """The complete set of units an account may see."""

    unit_ids: Annotated[list[UnitId], Field(max_length=60)]


class AuditOut(Strict):
    """One audit entry: time, pseudonymous actor, action and object."""

    at: datetime
    actor_ref: str
    action: str
    object_type: str
    object_id: str
    unit_id: UnitId | None = None
    request_id: str
    manifest_id: str | None = None


class ThresholdIn(Strict):
    """A new threshold for one unit, or the default when ``unit_id`` is absent."""

    unit_id: UnitId | None = None
    threshold_pct: Annotated[float, Field(ge=0, le=100)]


class ThresholdOut(Strict):
    """A threshold in force and when it took effect."""

    unit_id: UnitId | None = None
    threshold_pct: float
    valid_from: datetime


class DeletionRequestIn(Strict):
    """A request to delete the caller's questions and results."""

    scope: Literal["my_questions_and_results"] = "my_questions_and_results"


class DeletionRequestOut(Strict):
    """A completed deletion and what it removed."""

    request_id: UUID
    status: Literal["done"] = "done"
    deleted: dict[str, int]
    at: datetime


class QualityReport(Strict):
    """The data-quality and distribution report of the current snapshot, with probe availability."""

    snapshot_version: str
    as_of: YearMonth
    published_at: datetime | None
    sources: dict[str, dict[str, float | int | str]]
    distribution: dict[str, dict[str, float | int | str]]


class Health(Strict):
    """Readiness of the API and its dependencies (I13)."""

    status: Literal["ok", "degraded", "down"]
    checks: dict[str, Literal["ok", "degraded", "fail"]]
    version: str
    manifest_id: str
