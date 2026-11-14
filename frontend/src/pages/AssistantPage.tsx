// FR-06: ask in English or Arabic, follow the queued job, cancel it while it waits, read the checked answer with
// its citations, start a brief from it (FR-07) or report a problem (FR-09).

import { type FormEvent, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { useQueryClient } from "@tanstack/react-query";

import {
  keys,
  useCancelJob,
  useCreateBrief,
  useJob,
  useMyJobs,
  useSubmitFeedback,
  useSubmitJob,
  useUnits,
} from "../api/hooks";
import type { FeedbackCategory, Horizon, JobOut, Language, Me } from "../api/types";
import { ErrorNote } from "../components/ErrorNote";
import { EvidenceDrawer, type EvidenceView } from "../components/EvidenceDrawer";
import { Link } from "../components/Link";
import { currentLanguage } from "../i18n";
import { formatDateTime, formatPct, newIdempotencyKey } from "../lib/format";
import { navigate } from "../lib/router";

const HORIZONS: Horizon[] = [3, 6, 12];
const MAX_QUESTION = 1000;
const CATEGORIES: FeedbackCategory[] = ["wrong_fact", "wrong_citation", "wrong_language", "unhelpful", "other"];

// Queue positions come from the submit response; the status endpoint does not repeat them.
const positions = new Map<string, number>();

function useElapsed(since: string | undefined, active: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    const id = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [active]);
  return since ? Math.max(0, Math.round((now - new Date(since).getTime()) / 1000)) : 0;
}

function AskForm({ me, initialUnit }: { me: Me; initialUnit: string | null }) {
  const { t } = useTranslation();
  const units = useUnits();
  const submit = useSubmitJob();
  const firstUnit = initialUnit && me.units.includes(initialUnit) ? initialUnit : (me.units[0] ?? "");
  const [unit, setUnit] = useState(firstUnit);
  const [language, setAnswerLanguage] = useState<Language>(currentLanguage());
  const [horizon, setHorizon] = useState<Horizon>(6);
  const [question, setQuestion] = useState("");
  const keyRef = useRef<{ fingerprint: string; key: string } | null>(null);

  function idempotencyKey(): string {
    // Retrying the same request reuses its key, so a double click or a lost response never creates two jobs.
    const fingerprint = JSON.stringify([unit, language, horizon, question.trim()]);
    if (keyRef.current?.fingerprint !== fingerprint) keyRef.current = { fingerprint, key: newIdempotencyKey() };
    return keyRef.current.key;
  }

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (question.trim().length < 3) return;
    submit.mutate(
      {
        body: { unit_id: unit, language, question: question.trim(), horizon_months: horizon },
        idempotencyKey: idempotencyKey(),
      },
      {
        onSuccess: (accepted) => {
          positions.set(accepted.job_id, accepted.queue_position);
          keyRef.current = null;
          setQuestion("");
          navigate(`/assistant/jobs/${accepted.job_id}`);
        },
      },
    );
  }

  return (
    <form className="panel ask-form" onSubmit={onSubmit} aria-labelledby="ask-heading">
      <h2 id="ask-heading" className="sr-only">
        {t("assistant.title")}
      </h2>
      <div className="ask-options">
        <div className="field">
          <label htmlFor="ask-unit">{t("assistant.unit")}</label>
          <select id="ask-unit" value={unit} onChange={(e) => setUnit(e.target.value)}>
            {me.units.map((id) => (
              <option key={id} value={id}>
                {units.data?.find((u) => u.unit_id === id)?.name ?? id} ({id})
              </option>
            ))}
          </select>
        </div>
        <fieldset className="field">
          <legend>{t("assistant.language")}</legend>
          <div className="segmented">
            {(["en", "ar"] as const).map((l) => (
              <button key={l} type="button" aria-pressed={language === l} onClick={() => setAnswerLanguage(l)} lang={l}>
                {l === "en" ? "English" : "العربية"}
              </button>
            ))}
          </div>
        </fieldset>
        <fieldset className="field">
          <legend>{t("assistant.horizon")}</legend>
          <div className="segmented">
            {HORIZONS.map((h) => (
              <button key={h} type="button" aria-pressed={horizon === h} onClick={() => setHorizon(h)}>
                {t("unit.months", { count: h })}
              </button>
            ))}
          </div>
        </fieldset>
      </div>
      <div className="field">
        <label htmlFor="ask-question">{t("assistant.question")}</label>
        <textarea
          id="ask-question"
          rows={4}
          maxLength={MAX_QUESTION}
          value={question}
          dir={language === "ar" ? "rtl" : "ltr"}
          lang={language}
          placeholder={t("assistant.placeholder")}
          onChange={(e) => setQuestion(e.target.value)}
          aria-describedby="ask-counter"
        />
      </div>
      {submit.isError && <ErrorNote error={submit.error} />}
      <div className="ask-actions">
        <span id="ask-counter" className="hint">
          {t("assistant.counter", { count: question.length })}
        </span>
        <button type="submit" className="btn" disabled={submit.isPending || question.trim().length < 3 || !unit}>
          {submit.isPending ? t("assistant.submitting") : t("assistant.submit")}
        </button>
      </div>
    </form>
  );
}

function FeedbackForm({ jobId, onDone }: { jobId: string; onDone: () => void }) {
  const { t } = useTranslation();
  const feedback = useSubmitFeedback();
  const [category, setCategory] = useState<FeedbackCategory>("wrong_fact");
  const [comment, setComment] = useState("");
  if (feedback.isSuccess) {
    return (
      <p className="note ok" role="status" style={{ marginTop: "1rem" }}>
        {t("feedback.sent")}
        <button type="button" className="link-btn" onClick={onDone}>
          {t("common.close")}
        </button>
      </p>
    );
  }
  return (
    <form
      className="inline-form"
      onSubmit={(e) => {
        e.preventDefault();
        feedback.mutate({ target_type: "job", target_id: jobId, category, comment: comment.trim() });
      }}
    >
      <fieldset className="radio-list">
        <legend>{t("feedback.category")}</legend>
        {CATEGORIES.map((c) => (
          <label key={c}>
            <input type="radio" name="category" value={c} checked={category === c} onChange={() => setCategory(c)} />
            {t(`feedback.${c}`)}
          </label>
        ))}
      </fieldset>
      <div className="field">
        <label htmlFor="feedback-comment">{t("feedback.comment")}</label>
        <textarea
          id="feedback-comment"
          rows={2}
          maxLength={1000}
          value={comment}
          onChange={(e) => setComment(e.target.value)}
        />
        <span className="hint">{t("feedback.commentHint")}</span>
      </div>
      {feedback.isError && <ErrorNote error={feedback.error} />}
      <div className="row">
        <button type="submit" className="btn" disabled={feedback.isPending}>
          {t("feedback.submit")}
        </button>
        <button type="button" className="btn secondary" onClick={onDone}>
          {t("common.cancel")}
        </button>
      </div>
    </form>
  );
}

function BriefFromAnswer({ job, onDone }: { job: JobOut; onDone: () => void }) {
  const { t } = useTranslation();
  const create = useCreateBrief();
  const [title, setTitle] = useState(() => t("answer.briefTitleDefault", { unit: job.unit_id }));
  return (
    <form
      className="inline-form"
      onSubmit={(e) => {
        e.preventDefault();
        create.mutate(
          { unit_id: job.unit_id, title: title.trim(), source_job_id: job.job_id },
          { onSuccess: (brief) => navigate(`/briefs/${brief.brief_id}`) },
        );
      }}
    >
      <div className="field">
        <label htmlFor="brief-title">{t("answer.briefTitle")}</label>
        <input
          id="brief-title"
          type="text"
          minLength={3}
          maxLength={120}
          required
          value={title}
          onChange={(e) => setTitle(e.target.value)}
        />
      </div>
      {create.isError && <ErrorNote error={create.error} />}
      <div className="row">
        <button type="submit" className="btn" disabled={create.isPending || title.trim().length < 3}>
          {t("answer.createBriefSubmit")}
        </button>
        <button type="button" className="btn secondary" onClick={onDone}>
          {t("common.cancel")}
        </button>
      </div>
    </form>
  );
}

function AnswerCard({ job, onCite }: { job: JobOut; onCite: (view: EvidenceView) => void }) {
  const { t } = useTranslation();
  const lang = currentLanguage();
  const [panel, setPanel] = useState<"none" | "brief" | "feedback">("none");
  const result = job.result;
  if (!result) return null;
  const byAlias = new Map(job.evidence.map((e) => [e.alias, e]));
  const answerDir = job.language === "ar" ? "rtl" : "ltr";
  const total = job.timing_ms.total;

  function cite(alias: string) {
    const e = byAlias.get(alias);
    if (e) onCite({ alias, evidenceId: e.evidence_id, source: e.source, month: e.reporting_month, body: e.body });
  }

  return (
    <article className="panel" aria-labelledby="answer-heading" data-testid="answer">
      <p className="answer-question" dir="auto">
        {job.question}
      </p>
      <p className="answer-label" lang={job.language} dir={answerDir}>
        {result.label}
      </p>
      <div lang={job.language} dir={answerDir}>
        <h2 id="answer-heading" className={result.status === "answered" ? "sr-only" : "answer-status"}>
          {result.status === "insufficient_evidence"
            ? t("answer.insufficient")
            : result.status === "clarification_needed"
              ? t("answer.clarification")
              : t("job.status.succeeded")}
        </h2>
        <p className="answer-summary">{result.summary}</p>
        {result.claims.length > 0 && (
          <>
            <h3 className="sr-only">{t("answer.claims")}</h3>
            <ul className="claims">
              {result.claims.map((claim, i) => (
                <li key={i}>
                  {claim.text}
                  {claim.refs.map((alias) => (
                    <button
                      key={alias}
                      type="button"
                      className="cite"
                      onClick={() => cite(alias)}
                      aria-label={t("answer.cite", { alias })}
                    >
                      {alias}
                    </button>
                  ))}
                </li>
              ))}
            </ul>
          </>
        )}
      </div>

      <div className="answer-meta">
        {job.checks && (
          <div className="checks-line">
            <span>{t("answer.checks", { passed: job.checks.passed })}</span>
            {job.checks.failed_check && <span>{t("answer.failedCheck", { check: job.checks.failed_check })}</span>}
          </div>
        )}
        {job.checks?.retrieval_degraded && <span>{t("answer.degraded")}</span>}
        {job.forecast && (
          <span>
            {t("answer.forecast", {
              p50: formatPct(job.forecast.p50, lang),
              p10: formatPct(job.forecast.p10, lang),
              p90: formatPct(job.forecast.p90, lang),
              horizon: t("unit.months", { count: job.forecast.horizon }),
            })}
          </span>
        )}
        <span>
          {t("answer.provenance", {
            model: job.model ?? "–",
            snapshot: job.snapshot_version ?? "–",
            index: job.index_version ?? "–",
          })}
        </span>
        {total !== undefined && <span>{t("answer.time", { seconds: (total / 1000).toFixed(1) })}</span>}
      </div>

      {job.evidence.length > 0 && (
        <details className="provenance">
          <summary>{t("answer.evidence")}</summary>
          <ul className="frozen-list" style={{ marginTop: "0.75rem" }}>
            {job.evidence.map((e) => (
              <li key={e.alias}>
                <button
                  type="button"
                  className="cite"
                  onClick={() => cite(e.alias)}
                  aria-label={t("answer.cite", { alias: e.alias })}
                >
                  {e.alias}
                </button>{" "}
                <span dir="auto">{e.body.length > 160 ? `${e.body.slice(0, 160)}…` : e.body}</span>
              </li>
            ))}
          </ul>
        </details>
      )}

      {panel === "none" && (
        <div className="answer-actions">
          {result.status === "answered" && (
            <button type="button" className="btn" onClick={() => setPanel("brief")}>
              {t("answer.createBrief")}
            </button>
          )}
          <button type="button" className="btn secondary" onClick={() => setPanel("feedback")}>
            {t("answer.report")}
          </button>
        </div>
      )}
      {panel === "brief" && <BriefFromAnswer job={job} onDone={() => setPanel("none")} />}
      {panel === "feedback" && <FeedbackForm jobId={job.job_id} onDone={() => setPanel("none")} />}
    </article>
  );
}

function JobView({ jobId, onCite }: { jobId: string; onCite: (view: EvidenceView) => void }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const job = useJob(jobId);
  const cancel = useCancelJob();
  const status = job.data?.status;
  const active = status === "queued" || status === "running";
  const elapsed = useElapsed(job.data?.created_at, active);

  useEffect(() => {
    if (status) void qc.invalidateQueries({ queryKey: keys.jobs }); // keep the history chips in step
  }, [status, qc]);

  if (job.isPending) return <p role="status">{t("common.loading")}</p>;
  if (job.isError) return <ErrorNote error={job.error} />;
  const data = job.data;
  const position = positions.get(jobId);

  return (
    <div style={{ display: "grid", gap: "1rem" }}>
      {active && (
        <section className="panel job-status" aria-live="polite" data-testid="job-progress">
          <div>
            <p className="answer-question" dir="auto">
              {data.question}
            </p>
            <p className="progress-text">
              <span className="pulse" aria-hidden="true" />
              <span>
                {data.status === "queued"
                  ? position
                    ? t("job.queued", { position })
                    : t("job.queuedNoPosition")
                  : t("job.running")}
              </span>
              <span className="hint">{t("job.elapsed", { seconds: elapsed })}</span>
            </p>
          </div>
          {data.status === "queued" && (
            <button
              type="button"
              className="btn secondary"
              disabled={cancel.isPending}
              onClick={() => cancel.mutate(jobId)}
            >
              {cancel.isPending ? t("job.cancelling") : t("job.cancel")}
            </button>
          )}
        </section>
      )}
      {cancel.isError && <ErrorNote error={cancel.error} />}
      {data.status === "cancelled" && <p className="note">{t("job.cancelled")}</p>}
      {data.status === "failed" && (
        <p className="note error" role="alert">
          {t(`job.failed.${data.error_code ?? "llm_unavailable"}`)}
        </p>
      )}
      {data.status === "succeeded" && <AnswerCard job={data} onCite={onCite} />}
    </div>
  );
}

function History({ currentJobId }: { currentJobId?: string }) {
  const { t } = useTranslation();
  const lang = currentLanguage();
  const jobs = useMyJobs();
  return (
    <aside className="panel" aria-labelledby="history-heading">
      <h2 id="history-heading" style={{ fontSize: "var(--step-1)" }}>
        {t("assistant.history")}
      </h2>
      {jobs.isError && <ErrorNote error={jobs.error} />}
      {jobs.data?.length === 0 && <p className="hint">{t("assistant.historyEmpty")}</p>}
      <ul className="history">
        {jobs.data?.slice(0, 15).map((j) => (
          <li key={j.job_id}>
            <Link to={`/assistant/jobs/${j.job_id}`} current={j.job_id === currentJobId}>
              <span className="history-q" dir="auto">
                {j.question}
              </span>
              <span className="history-meta">
                <span className={`chip ${j.status}`}>{t(`job.status.${j.status}`)}</span>
                <span>{j.unit_id}</span>
                <span>{formatDateTime(j.created_at, lang)}</span>
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </aside>
  );
}

export function AssistantPage({ me, jobId, initialUnit }: { me: Me; jobId?: string; initialUnit: string | null }) {
  const { t } = useTranslation();
  const [evidence, setEvidence] = useState<EvidenceView | null>(null);
  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>{t("assistant.title")}</h1>
          <p className="lede">{t("assistant.lede")}</p>
        </div>
        {jobId && (
          <Link to="/assistant" className="btn secondary">
            {t("assistant.newQuestion")}
          </Link>
        )}
      </header>
      <div className="two-col">
        <div style={{ display: "grid", gap: "1rem" }}>
          {!jobId && <AskForm me={me} initialUnit={initialUnit} />}
          {jobId && <JobView key={jobId} jobId={jobId} onCite={setEvidence} />}
        </div>
        <History currentJobId={jobId} />
      </div>
      {evidence && <EvidenceDrawer item={evidence} lang={currentLanguage()} onClose={() => setEvidence(null)} />}
    </div>
  );
}
