// The administrator's read-only view of the current snapshot (FR-02 quality and distribution report). Everything
// that changes state for an administrator (FR-09 triage, FR-10 accounts and thresholds) runs through `rfa admin`,
// as the architecture's scope decision A.5 records ("admin screens: a CLI over the admin API instead").

import { useTranslation } from "react-i18next";

import { useQualityReport } from "../api/hooks";
import { ErrorNote, Loading } from "../components/ErrorNote";
import { currentLanguage } from "../i18n";
import { formatDateTime, formatMonth, formatNumber, formatPct } from "../lib/format";

const COMMANDS = `rfa admin users
rfa admin create-user --username <name> --role analyst --units U01,U02
rfa admin assign --user-id <id> --units U01,U03
rfa admin set-threshold --unit U01 --value 65
rfa admin feedback
rfa admin triage --feedback-id <id> --status regression_case --note "<sanitised case>"
rfa admin audit`;

const METRIC_SOURCE: Record<string, string> = {
  readiness_pct: "readiness",
  budget_execution_pct: "budget",
  open_work_orders: "maintenance",
  staffing_pct: "personnel",
};

export function OperationsPage() {
  const { t } = useTranslation();
  const lang = currentLanguage();
  const report = useQualityReport();
  if (report.isPending) return <Loading />;
  if (report.isError) return <ErrorNote error={report.error} onRetry={() => void report.refetch()} />;
  const r = report.data;
  const availability = r.availability_7d;
  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>{t("ops.title")}</h1>
          <p className="lede">
            {t("ops.snapshot", {
              version: r.snapshot_version,
              month: formatMonth(r.as_of, lang, "long"),
              time: r.published_at ? formatDateTime(r.published_at, lang) : "–",
            })}
          </p>
        </div>
      </header>

      <section className="panel" aria-labelledby="sources-heading">
        <h2 id="sources-heading" style={{ fontSize: "var(--step-2)" }}>
          {t("ops.sources")}
        </h2>
        <div style={{ overflowX: "auto" }}>
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">{t("quality.source")}</th>
                <th scope="col" className="num">
                  {t("ops.rows")}
                </th>
                <th scope="col" className="num">
                  {t("ops.accepted")}
                </th>
                <th scope="col" className="num">
                  {t("ops.quarantined")}
                </th>
                <th scope="col" className="num">
                  {t("ops.completeness")}
                </th>
              </tr>
            </thead>
            <tbody>
              {r.runs.map((run) => (
                <tr key={run.source}>
                  <th scope="row" style={{ fontWeight: 500 }}>
                    {t(`source.${run.source}`, { defaultValue: run.source })}
                  </th>
                  <td className="num">{formatNumber(run.rows_total, lang)}</td>
                  <td className="num">{formatNumber(run.rows_accepted, lang)}</td>
                  <td className="num">{formatNumber(run.rows_quarantined, lang)}</td>
                  <td className="num">
                    {r.sources[run.source] ? formatPct((r.sources[run.source]?.completeness ?? 0) * 100, lang, 1) : "–"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {r.quarantine_reasons.length > 0 && (
          <>
            <h3 style={{ fontSize: "var(--step-1)", margin: "1.25rem 0 0.5rem" }}>{t("ops.reasons")}</h3>
            <table className="data-table">
              <tbody>
                {r.quarantine_reasons.map((q) => (
                  <tr key={`${q.source}-${q.reason_code}`}>
                    <td>{t(`source.${q.source}`, { defaultValue: q.source })}</td>
                    <td>
                      <code>{q.reason_code}</code>
                    </td>
                    <td className="num">{formatNumber(q.n, lang)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </section>

      <section className="panel" aria-labelledby="dist-heading">
        <h2 id="dist-heading" style={{ fontSize: "var(--step-2)" }}>
          {t("ops.distribution")}
        </h2>
        <div style={{ overflowX: "auto" }}>
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">{t("ops.metric")}</th>
                <th scope="col" className="num">
                  {t("ops.referenceMean")}
                </th>
                <th scope="col" className="num">
                  {t("ops.currentMean")}
                </th>
                <th scope="col" className="num">
                  {t("ops.psi")}
                </th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(r.distribution).map(([metric, d]) => (
                <tr key={metric}>
                  <th scope="row" style={{ fontWeight: 500 }}>
                    {t(`source.${METRIC_SOURCE[metric] ?? "readiness"}`)} <span className="hint">({metric})</span>
                  </th>
                  <td className="num">{formatNumber(d.reference_mean, lang, 2)}</td>
                  <td className="num">{formatNumber(d.current_mean, lang, 2)}</td>
                  <td className="num">{formatNumber(d.psi, lang, 3)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="hint" style={{ marginTop: "0.5rem" }}>
          {t("ops.psiHint")}
        </p>
        <p style={{ marginTop: "1rem", fontSize: "var(--step-0)" }}>
          {availability.probes > 0 && availability.pct !== null
            ? t("ops.availability", {
                pct: formatPct(availability.pct, lang, 2),
                probes: formatNumber(availability.probes, lang),
              })
            : t("ops.noProbes")}
        </p>
      </section>

      <section className="panel">
        <p className="lede" style={{ marginBottom: "0.75rem" }}>
          {t("ops.lede")}
        </p>
        <pre
          dir="ltr"
          style={{
            margin: 0,
            padding: "0.875rem",
            background: "#f2f4f3",
            borderRadius: 6,
            overflowX: "auto",
            fontSize: "0.8125rem",
          }}
        >
          <code>{COMMANDS}</code>
        </pre>
      </section>
    </div>
  );
}
