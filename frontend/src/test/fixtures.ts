import type { BriefOut, ForecastOut, JobOut, Me, ReadinessOut, UnitContextOut } from "../api/types";
import { addMonths } from "../lib/format";

export const analyst: Me = {
  user_id: "00000000-0000-0000-0000-000000000001",
  username: "analyst.a",
  role: "analyst",
  units: ["U01", "U02"],
  csrf_token: "csrf-123",
  must_change_password: false,
  session_expires_at: "2026-11-14T20:00:00Z",
  idle_timeout_s: 1800,
  llm_mode: "mock",
  assistant_enabled: true,
};

export const leader: Me = { ...analyst, username: "leader", role: "leader" };
export const admin: Me = { ...analyst, username: "admin", role: "admin", units: [] };

export function readiness(unit = "U01", months = 60): ReadinessOut {
  return {
    unit_id: unit,
    snapshot_version: "synth-v1",
    stale: false,
    as_of: "2026-10",
    series: Array.from({ length: months }, (_, i) => {
      const ready = 120 + ((i * 7) % 15);
      return {
        month: addMonths("2021-11", i),
        ready_assets: ready,
        assigned_assets: 157,
        readiness_pct: (100 * ready) / 157,
      };
    }),
    quality: {
      readiness: { completeness: 1, freshness_days: 13, quarantined_rows: 2 },
      budget: { completeness: 1, freshness_days: 13, quarantined_rows: 1 },
    },
  };
}

export function forecast(overrides: Partial<ForecastOut> = {}): ForecastOut {
  const horizon = overrides.horizon ?? 6;
  return {
    unit_id: "U01",
    as_of: "2026-10",
    horizon,
    points: Array.from({ length: horizon }, (_, k) => ({
      month: addMonths("2026-10", k + 1),
      p10: 66 - k,
      p50: 75,
      p90: 84 + k,
    })),
    last_actual: 76.4,
    threshold: 65,
    flags: [],
    model_used: "ets",
    model_spec: "ETS(A,N,N)",
    policy: "auto-cv-v2",
    band_method: "calibrated_residual_quantiles",
    history_months: 60,
    short_history: false,
    fallback: false,
    clipped: false,
    snapshot_version: "synth-v1",
    release_manifest_id: "rm-dev",
    forecast_card_id: "FC-U01-2026-10@abcdef12",
    cache: "hit",
    ...overrides,
  };
}

export const context: UnitContextOut = {
  unit_id: "U01",
  snapshot_version: "synth-v1",
  series: Array.from({ length: 24 }, (_, i) => ({
    month: addMonths("2024-11", i),
    budget_execution_pct: 90 + (i % 5),
    open_work_orders: 20 + (i % 4),
    staffing_pct: 92,
  })),
};

export function job(overrides: Partial<JobOut> = {}): JobOut {
  return {
    job_id: "11111111-1111-1111-1111-111111111111",
    unit_id: "U01",
    language: "en",
    status: "succeeded",
    question: "What is the readiness forecast?",
    created_at: "2026-11-14T17:00:00Z",
    error_code: null,
    result: {
      schema_version: "rfa.answer.v3",
      language: "en",
      label: "Template answer from the mock model (no AI) - review required",
      status: "answered",
      summary: "The 6-month median forecast is 75.0.",
      claims: [
        {
          text: "The 6-month median forecast is 75.0, with an 80% range of 61.0 to 89.0.",
          evidence_ids: ["FC-U01-2026-10@abcdef12"],
          refs: ["FC"],
          forecast_values: [],
        },
        {
          text: "Readiness 2026-10: 120 of 157 assets ready.",
          evidence_ids: ["EV-RDY-U01-2026-10@v1"],
          refs: ["E1"],
          forecast_values: [],
        },
      ],
    },
    forecast: {
      horizon: 6,
      p10: 61,
      p50: 75,
      p90: 89,
      threshold: 65,
      flags: ["lower_bound_below_threshold"],
      fallback: false,
      policy: "auto-cv-v2",
      forecast_card_id: "FC-U01-2026-10@abcdef12",
    },
    evidence: [
      {
        evidence_id: "FC-U01-2026-10@abcdef12",
        alias: "FC",
        source: "forecast",
        reporting_month: "2026-10",
        body: "Forecast card text",
      },
      {
        evidence_id: "EV-RDY-U01-2026-10@v1",
        alias: "E1",
        source: "readiness",
        reporting_month: "2026-10",
        body: "Readiness card text",
      },
    ],
    checks: { passed: 8, failed_check: null, retrieval_degraded: false },
    model: "mock-deterministic",
    snapshot_version: "synth-v1",
    index_version: "idx-12345678",
    release_manifest_id: "rm-dev",
    timing_ms: { queue: 10, total: 1200 },
    ...overrides,
  };
}

export function brief(overrides: Partial<BriefOut> = {}): BriefOut {
  return {
    brief_id: "22222222-2222-2222-2222-222222222222",
    unit_id: "U01",
    title: "U01 readiness outlook",
    status: "draft",
    ai_sourced: true,
    revision_no: 1,
    current_revision_no: 1,
    body_markdown: "Summary.\n\n- Median 75.0. [FC]\n- Readiness 120 of 157. [E1]",
    autosave_body: null,
    source_job_id: "11111111-1111-1111-1111-111111111111",
    created_by: "analyst.a",
    frozen_evidence: [
      {
        evidence_id: "FC-U01-2026-10@abcdef12",
        alias: "FC",
        body_en: "Forecast card EN",
        body_ar: "بطاقة التوقع",
        snapshot_version: "synth-v1",
        frozen_at: "2026-11-14T17:00:00Z",
      },
      {
        evidence_id: "EV-RDY-U01-2026-10@v1",
        alias: "E1",
        body_en: "Readiness card EN",
        body_ar: "بطاقة الجاهزية",
        snapshot_version: "synth-v1",
        frozen_at: "2026-11-14T17:00:00Z",
      },
    ],
    revisions: [
      {
        revision_no: 1,
        created_by: "analyst.a",
        created_at: "2026-11-14T17:00:00Z",
        ai_sourced: true,
        decision: null,
        decided_by: null,
        reason: null,
      },
    ],
    can_approve: false,
    approval_blocked_reason: "You edited this AI-assisted brief, so a second analyst must approve it.",
    ...overrides,
  };
}
