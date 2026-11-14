// Browser-facing contracts, mirrored from backend/rfa/contracts.py (interfaces I1-I21).
// Keep the two in step: the E2E suite exercises every shape used here against the real API.

export type Language = "en" | "ar";
export type Role = "analyst" | "leader" | "admin" | "probe";
export type Horizon = 3 | 6 | 12;
export type Flag = "lower_bound_below_threshold" | "interval_below_threshold" | "large_movement";
export type JobStatus = "queued" | "running" | "succeeded" | "failed" | "cancelled";
export type JobErrorCode =
  | "forbidden"
  | "deadline_exceeded"
  | "llm_unavailable"
  | "invalid_output"
  | "worker_interrupted";
export type BriefStatus = "draft" | "approved" | "rejected";

export interface Problem {
  type: string;
  title: string;
  status: number;
  detail: string;
  retry_after_s?: number | null;
}

export interface LoginOut {
  ok: true;
  csrf_token: string;
  must_change_password: boolean;
}

export interface Me {
  user_id: string;
  username: string;
  role: Role;
  units: string[];
  csrf_token: string;
  must_change_password: boolean;
  session_expires_at: string;
  idle_timeout_s: number;
  llm_mode: "ollama" | "mock";
  assistant_enabled: boolean;
}

export interface UnitOut {
  unit_id: string;
  name: string;
}

export interface SourceQuality {
  completeness: number;
  freshness_days: number;
  quarantined_rows: number;
}

export interface ReadinessPoint {
  month: string;
  ready_assets: number;
  assigned_assets: number;
  readiness_pct: number;
}

export interface ReadinessOut {
  unit_id: string;
  snapshot_version: string;
  stale: boolean;
  as_of: string;
  series: ReadinessPoint[];
  quality: Record<string, SourceQuality>;
}

export interface ContextPoint {
  month: string;
  budget_execution_pct: number | null;
  open_work_orders: number | null;
  staffing_pct: number | null;
}

export interface UnitContextOut {
  unit_id: string;
  snapshot_version: string;
  series: ContextPoint[];
}

export interface ForecastPoint {
  month: string;
  p10: number;
  p50: number;
  p90: number;
}

export interface ForecastOut {
  unit_id: string;
  as_of: string;
  horizon: Horizon;
  points: ForecastPoint[];
  last_actual: number;
  threshold: number;
  flags: Flag[];
  model_used: "ets" | "seasonal_naive";
  model_spec: string;
  policy: string;
  band_method: string;
  history_months: number;
  short_history: boolean;
  fallback: boolean;
  clipped: boolean;
  snapshot_version: string;
  release_manifest_id: string;
  forecast_card_id: string;
  cache: "hit" | "miss";
}

export interface JobIn {
  unit_id: string;
  language: Language;
  question: string;
  horizon_months: Horizon;
}

export interface JobAccepted {
  job_id: string;
  status: "queued";
  queue_position: number;
  deadline_at: string;
  replayed: boolean;
}

export interface ForecastValue {
  name: string;
  value: number;
}

export interface ClaimOut {
  text: string;
  evidence_ids: string[];
  refs: string[];
  forecast_values: ForecastValue[];
}

export interface AnswerOut {
  schema_version: "rfa.answer.v3";
  language: Language;
  label: string;
  status: "answered" | "insufficient_evidence" | "clarification_needed";
  summary: string;
  claims: ClaimOut[];
}

export interface ForecastSummary {
  horizon: Horizon;
  p10: number;
  p50: number;
  p90: number;
  threshold: number;
  flags: Flag[];
  fallback: boolean;
  policy: string;
  forecast_card_id: string;
}

export interface EvidenceRef {
  evidence_id: string;
  alias: string;
  source: string;
  reporting_month: string | null;
  body: string;
}

export interface Checks {
  passed: number;
  failed_check: string | null;
  retrieval_degraded: boolean;
}

export interface JobOut {
  job_id: string;
  unit_id: string;
  language: Language;
  status: JobStatus;
  question: string;
  created_at: string;
  error_code: JobErrorCode | null;
  result: AnswerOut | null;
  forecast: ForecastSummary | null;
  evidence: EvidenceRef[];
  checks: Checks | null;
  model: string | null;
  snapshot_version: string | null;
  index_version: string | null;
  release_manifest_id: string | null;
  timing_ms: Record<string, number>;
}

export interface JobSummary {
  job_id: string;
  unit_id: string;
  language: Language;
  status: JobStatus;
  question: string;
  created_at: string;
}

export interface FrozenEvidence {
  evidence_id: string;
  alias: string;
  body_en: string;
  body_ar: string;
  snapshot_version: string;
  frozen_at: string;
}

export interface RevisionInfo {
  revision_no: number;
  created_by: string;
  created_at: string;
  ai_sourced: boolean;
  decision: "approve" | "reject" | null;
  decided_by: string | null;
  reason: string | null;
}

export interface BriefOut {
  brief_id: string;
  unit_id: string;
  title: string;
  status: BriefStatus;
  ai_sourced: boolean;
  revision_no: number;
  current_revision_no: number;
  body_markdown: string;
  autosave_body: string | null;
  source_job_id: string | null;
  created_by: string;
  frozen_evidence: FrozenEvidence[];
  revisions: RevisionInfo[];
  can_approve: boolean;
  approval_blocked_reason: string | null;
}

export interface BriefSummary {
  brief_id: string;
  unit_id: string;
  title: string;
  status: BriefStatus;
  ai_sourced: boolean;
  current_revision_no: number;
  last_approved_revision_no: number | null;
  updated_at: string;
}

export interface TransitionOut {
  brief_id: string;
  revision_no: number;
  action: "approve" | "reject";
  approver: string;
  at: string;
}

export interface EvidenceOut {
  evidence_id: string;
  unit_id: string | null;
  source: string;
  reporting_month: string | null;
  body_en: string;
  body_ar: string;
}

export type FeedbackCategory = "wrong_fact" | "wrong_citation" | "wrong_language" | "unhelpful" | "other";

export interface FeedbackIn {
  target_type: "job" | "brief_revision";
  target_id: string;
  category: FeedbackCategory;
  comment: string;
}

export interface DeletionRequestOut {
  request_id: string;
  status: "done";
  deleted: Record<string, number>;
  at: string;
}

export interface SourceQualityRow {
  completeness: number;
  freshness_days: number;
  quarantined_rows: number;
  total_rows: number;
}

export interface DistributionRow {
  reference_window: string;
  current_window: string;
  reference_mean: number;
  current_mean: number;
  psi: number;
}

export interface QualityReport {
  snapshot_version: string;
  as_of: string;
  published_at: string | null;
  sources: Record<string, SourceQualityRow>;
  distribution: Record<string, DistributionRow>;
  runs: {
    source: string;
    file_name: string;
    rows_total: number;
    rows_accepted: number;
    rows_quarantined: number;
    status: string;
  }[];
  quarantine_reasons: { source: string; reason_code: string; n: number }[];
  availability_7d: { probes: number; ok: number; pct: number | null; p95_ms: number | null };
}
