// Server state through TanStack Query. One place for query keys, polling rules and cache invalidation.

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, setCsrfToken } from "./client";
import type {
  BriefOut,
  BriefStatus,
  BriefSummary,
  DeletionRequestOut,
  EvidenceOut,
  FeedbackIn,
  ForecastOut,
  Horizon,
  JobAccepted,
  JobIn,
  JobOut,
  JobSummary,
  LoginOut,
  Me,
  QualityReport,
  ReadinessOut,
  TransitionOut,
  UnitContextOut,
  UnitOut,
} from "./types";

export const keys = {
  me: ["me"] as const,
  units: ["units"] as const,
  readiness: (unit: string) => ["readiness", unit] as const,
  context: (unit: string) => ["context", unit] as const,
  forecast: (unit: string, horizon: Horizon) => ["forecast", unit, horizon] as const,
  jobs: ["jobs"] as const,
  job: (id: string) => ["job", id] as const,
  briefs: (filter: BriefFilter) => ["briefs", filter] as const,
  brief: (id: string) => ["brief", id] as const,
  evidence: (id: string) => ["evidence", id] as const,
  quality: ["quality"] as const,
};

export interface BriefFilter {
  unit?: string;
  status?: BriefStatus;
}

const ACTIVE: ReadonlySet<string> = new Set(["queued", "running"]);
export const JOB_POLL_MS = 1500;

// ------------------------------------------------------------------ session
export function useMe(enabled = true) {
  return useQuery({
    queryKey: keys.me,
    enabled,
    retry: false,
    staleTime: 60_000,
    queryFn: async () => {
      const me = await api.get<Me>("/auth/me");
      setCsrfToken(me.csrf_token); // recovers the CSRF token after a page reload
      return me;
    },
  });
}

export function useLogin() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { username: string; password: string }) => api.post<LoginOut>("/auth/login", body),
    onSuccess: async (out) => {
      setCsrfToken(out.csrf_token);
      // Drop anything cached for a previous account, then hand the session to the observers of `me` in place
      // (removing that query would leave the app subscribed to a dead entry).
      qc.removeQueries({ predicate: (query) => query.queryKey[0] !== "me" });
      const me = await api.get<Me>("/auth/me");
      setCsrfToken(me.csrf_token);
      qc.setQueryData(keys.me, me);
    },
  });
}

export function useLogout() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.post<undefined>("/auth/logout"),
    onSettled: () => {
      setCsrfToken(null);
      qc.clear();
    },
  });
}

export function useChangePassword() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { current_password: string; new_password: string }) =>
      api.post<undefined>("/auth/password", body),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.me }),
  });
}

// ------------------------------------------------------------------ readiness and forecasts
export function useUnits(enabled = true) {
  return useQuery({
    queryKey: keys.units,
    enabled,
    staleTime: 5 * 60_000,
    queryFn: () => api.get<UnitOut[]>("/units"),
  });
}

export function useReadiness(unit: string | undefined) {
  return useQuery({
    queryKey: keys.readiness(unit ?? ""),
    enabled: Boolean(unit),
    staleTime: 60_000,
    queryFn: () => api.get<ReadinessOut>(`/units/${unit}/readiness`),
  });
}

export function useUnitContext(unit: string | undefined, enabled = true) {
  return useQuery({
    queryKey: keys.context(unit ?? ""),
    enabled: Boolean(unit) && enabled,
    staleTime: 60_000,
    queryFn: () => api.get<UnitContextOut>(`/units/${unit}/context`),
  });
}

export function useForecast(unit: string | undefined, horizon: Horizon, enabled = true) {
  return useQuery({
    queryKey: keys.forecast(unit ?? "", horizon),
    enabled: Boolean(unit) && enabled,
    staleTime: 30_000,
    placeholderData: keepPreviousData,
    queryFn: () => api.get<ForecastOut>(`/units/${unit}/forecast?horizon=${horizon}`),
  });
}

// ------------------------------------------------------------------ assistant
export function useMyJobs(enabled = true) {
  return useQuery({ queryKey: keys.jobs, enabled, queryFn: () => api.get<JobSummary[]>("/assistant/jobs") });
}

export function useJob(jobId: string | undefined) {
  return useQuery({
    queryKey: keys.job(jobId ?? ""),
    enabled: Boolean(jobId),
    queryFn: () => api.get<JobOut>(`/assistant/jobs/${jobId}`),
    refetchInterval: (query) => (query.state.data && ACTIVE.has(query.state.data.status) ? JOB_POLL_MS : false),
  });
}

export function useSubmitJob() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ body, idempotencyKey }: { body: JobIn; idempotencyKey: string }) =>
      api.post<JobAccepted>("/assistant/jobs", body, { headers: { "Idempotency-Key": idempotencyKey } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.jobs }),
  });
}

export function useCancelJob() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (jobId: string) => api.post<{ job_id: string; status: "cancelled" }>(`/assistant/jobs/${jobId}/cancel`),
    onSettled: async (_data, _err, jobId) => {
      await qc.invalidateQueries({ queryKey: keys.job(jobId) });
      await qc.invalidateQueries({ queryKey: keys.jobs });
    },
  });
}

// ------------------------------------------------------------------ briefs and evidence
export function useBriefs(filter: BriefFilter, enabled = true) {
  const params = new URLSearchParams();
  if (filter.unit) params.set("unit_id", filter.unit);
  if (filter.status) params.set("status", filter.status);
  const qs = params.toString();
  return useQuery({
    queryKey: keys.briefs(filter),
    enabled,
    queryFn: async () => (await api.get<{ items: BriefSummary[] }>(`/briefs${qs ? `?${qs}` : ""}`)).items,
  });
}

export function useBrief(briefId: string | undefined) {
  return useQuery({
    queryKey: keys.brief(briefId ?? ""),
    enabled: Boolean(briefId),
    queryFn: () => api.get<BriefOut>(`/briefs/${briefId}`),
  });
}

export function useCreateBrief() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { unit_id: string; title: string; source_job_id?: string }) =>
      api.post<BriefOut>("/briefs", body),
    onSuccess: async (brief) => {
      qc.setQueryData(keys.brief(brief.brief_id), brief);
      await qc.invalidateQueries({ queryKey: ["briefs"] });
    },
  });
}

export function useSaveRevision(briefId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ body, expectedRevision }: { body: string; expectedRevision: number }) =>
      api.patch<BriefOut>(
        `/briefs/${briefId}`,
        { body_markdown: body },
        { headers: { "If-Match": String(expectedRevision) } },
      ),
    onSuccess: async (brief) => {
      qc.setQueryData(keys.brief(briefId), brief);
      await qc.invalidateQueries({ queryKey: ["briefs"] });
    },
  });
}

export function useAutosave(briefId: string) {
  return useMutation({
    mutationFn: (body: string) => api.put<undefined>(`/briefs/${briefId}/autosave`, { body_markdown: body }),
  });
}

export function useTransition(briefId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { action: "approve" | "reject"; revision_no: number; reason?: string }) =>
      api.post<TransitionOut>(`/briefs/${briefId}/transitions`, body),
    onSettled: async () => {
      await qc.invalidateQueries({ queryKey: keys.brief(briefId) });
      await qc.invalidateQueries({ queryKey: ["briefs"] });
    },
  });
}

export function useEvidence(evidenceId: string | null) {
  return useQuery({
    queryKey: keys.evidence(evidenceId ?? ""),
    enabled: Boolean(evidenceId),
    staleTime: Infinity,
    retry: false,
    queryFn: () => api.get<EvidenceOut>(`/evidence/${encodeURIComponent(evidenceId ?? "")}`),
  });
}

// ------------------------------------------------------------------ feedback, privacy, operations
export function useSubmitFeedback() {
  return useMutation({
    mutationFn: (body: FeedbackIn) => api.post<{ feedback_id: string; triage_status: "new" }>("/feedback", body),
  });
}

export function useDeleteMyData() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.post<DeletionRequestOut>("/me/deletion-requests", { scope: "my_questions_and_results" }),
    onSuccess: async () => {
      qc.removeQueries({ queryKey: ["job"] });
      await qc.invalidateQueries({ queryKey: keys.jobs });
    },
  });
}

export function useQualityReport(enabled = true) {
  return useQuery({ queryKey: keys.quality, enabled, queryFn: () => api.get<QualityReport>("/admin/quality") });
}
