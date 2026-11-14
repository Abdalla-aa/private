// FR-03, FR-04, FR-05: readiness history, the 3/6/12-month forecast with its 80% interval and provenance, the
// threshold flags (computed by the API on every read), and the supporting sources with their data quality.

import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { useForecast, useReadiness, useUnitContext, useUnits } from "../api/hooks";
import type { ForecastOut, Horizon, Me, ReadinessOut, UnitContextOut } from "../api/types";
import { ErrorNote, Loading } from "../components/ErrorNote";
import { ForecastChart } from "../components/ForecastChart";
import { Link } from "../components/Link";
import { Sparkline } from "../components/Sparkline";
import { currentLanguage } from "../i18n";
import { buildChartRows } from "../lib/chartData";
import { formatMonth, formatNumber, formatPct } from "../lib/format";

const HORIZONS: Horizon[] = [3, 6, 12];
const PAST_MONTHS = 24;

function WarningIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
      <path d="M8 1.5 15 14H1z" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round" />
      <path d="M8 6v4M8 11.6v.4" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
    </svg>
  );
}

function FlagLines({ forecast }: { forecast: ForecastOut }) {
  const { t } = useTranslation();
  const lang = currentLanguage();
  const end = forecast.points[forecast.points.length - 1];
  const month = end ? formatMonth(end.month, lang, "long") : "";
  const threshold = formatPct(forecast.threshold, lang, 0);
  const below = forecast.flags.includes("interval_below_threshold")
    ? "interval_below_threshold"
    : forecast.flags.includes("lower_bound_below_threshold")
      ? "lower_bound_below_threshold"
      : null;
  return (
    <div data-testid="flags">
      {below ? (
        <p className="flag-line" role="status">
          <WarningIcon />
          <span>{t(`flags.${below}`, { threshold, month })}</span>
        </p>
      ) : (
        <p className="flag-line clear">{t("flags.none", { threshold, month })}</p>
      )}
      {forecast.flags.includes("large_movement") && (
        <p className="flag-line">
          <WarningIcon />
          <span>{t("flags.large_movement")}</span>
        </p>
      )}
    </div>
  );
}

function ForecastTable({ forecast }: { forecast: ForecastOut }) {
  const { t } = useTranslation();
  const lang = currentLanguage();
  return (
    <table className="data-table" style={{ marginTop: "0.75rem" }}>
      <caption className="sr-only">{t("chart.tableCaption")}</caption>
      <thead>
        <tr>
          <th scope="col">{t("chart.month")}</th>
          <th scope="col" className="num">
            {t("chart.lower")}
          </th>
          <th scope="col" className="num">
            {t("chart.p50")}
          </th>
          <th scope="col" className="num">
            {t("chart.upper")}
          </th>
        </tr>
      </thead>
      <tbody>
        {forecast.points.map((p) => (
          <tr key={p.month}>
            <th scope="row" style={{ fontWeight: 400 }}>
              {formatMonth(p.month, lang, "long")}
            </th>
            <td className="num">{formatPct(p.p10, lang)}</td>
            <td className="num">{formatPct(p.p50, lang)}</td>
            <td className="num">{formatPct(p.p90, lang)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Provenance({ forecast }: { forecast: ForecastOut }) {
  const { t } = useTranslation();
  return (
    <details className="provenance">
      <summary>{t("forecast.provenance")}</summary>
      <dl className="kv">
        <dt>{t("forecast.model")}</dt>
        <dd>{forecast.model_spec}</dd>
        <dt>{t("forecast.policy")}</dt>
        <dd>{forecast.policy}</dd>
        <dt>{t("forecast.band")}</dt>
        <dd>{forecast.band_method}</dd>
        <dt>{t("forecast.history")}</dt>
        <dd>{t("unit.months", { count: forecast.history_months })}</dd>
        <dt>{t("forecast.snapshot")}</dt>
        <dd>{forecast.snapshot_version}</dd>
        <dt>{t("forecast.manifest")}</dt>
        <dd>{forecast.release_manifest_id}</dd>
        <dt>{t("forecast.card")}</dt>
        <dd>
          <code>{forecast.forecast_card_id}</code>
        </dd>
        <dt>{t("forecast.cache")}</dt>
        <dd>{forecast.cache === "hit" ? t("forecast.cacheHit") : t("forecast.cacheMiss")}</dd>
      </dl>
    </details>
  );
}

function ContextPanel({ context }: { context: UnitContextOut }) {
  const { t } = useTranslation();
  const lang = currentLanguage();
  const series = context.series;
  const items = [
    { key: "budget", label: t("context.budget"), values: series.map((p) => p.budget_execution_pct), pct: true },
    { key: "workOrders", label: t("context.workOrders"), values: series.map((p) => p.open_work_orders), pct: false },
    { key: "staffing", label: t("context.staffing"), values: series.map((p) => p.staffing_pct), pct: true },
  ];
  return (
    <section className="panel" aria-labelledby="context-heading">
      <div className="panel-head">
        <h2 id="context-heading" style={{ fontSize: "var(--step-2)" }}>
          {t("context.title")}
        </h2>
      </div>
      <p className="hint" style={{ marginBottom: "1rem" }}>
        {t("context.lede")}
      </p>
      <ul className="context-list">
        {items.map((item) => {
          const latest = [...item.values].reverse().find((v) => v !== null) ?? null;
          const shown = latest === null ? "–" : item.pct ? formatPct(latest, lang) : formatNumber(latest, lang);
          return (
            <li key={item.key} className="context-item">
              <div className="label">{item.label}</div>
              <div className="value">{shown}</div>
              <Sparkline
                values={item.values}
                mirrored={lang === "ar"}
                label={`${item.label}: ${t("context.latest", { value: shown })}`}
              />
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function QualityPanel({ readiness }: { readiness: ReadinessOut }) {
  const { t } = useTranslation();
  const lang = currentLanguage();
  const order = ["readiness", "budget", "maintenance", "personnel"];
  const rows = order.filter((s) => readiness.quality[s]).map((s) => [s, readiness.quality[s]!] as const);
  return (
    <section className="panel" aria-labelledby="quality-heading">
      <h2 id="quality-heading" style={{ fontSize: "var(--step-2)" }}>
        {t("quality.title")}
      </h2>
      <div style={{ overflowX: "auto" }}>
        <table className="data-table">
          <thead>
            <tr>
              <th scope="col">{t("quality.source")}</th>
              <th scope="col" className="num">
                {t("quality.completeness")}
              </th>
              <th scope="col" className="num">
                {t("quality.freshness")}
              </th>
              <th scope="col" className="num">
                {t("quality.quarantined")}
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map(([source, q]) => (
              <tr key={source}>
                <th scope="row" style={{ fontWeight: 500 }}>
                  {t(`source.${source}`)}
                </th>
                <td className="num">{formatPct(q.completeness * 100, lang, 0)}</td>
                <td className="num">{t("quality.days", { count: q.freshness_days })}</td>
                <td className="num">{formatNumber(q.quarantined_rows, lang)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

export function UnitPage({ me, unitId }: { me: Me; unitId: string }) {
  const { t } = useTranslation();
  const lang = currentLanguage();
  const [horizon, setHorizon] = useState<Horizon>(6);
  const [showTable, setShowTable] = useState(false);
  const units = useUnits();
  const readiness = useReadiness(unitId);
  const forecast = useForecast(unitId, horizon, readiness.isSuccess);
  const context = useUnitContext(unitId, readiness.isSuccess);

  const rows = useMemo(
    () => (readiness.data ? buildChartRows(readiness.data.series, forecast.data, PAST_MONTHS) : []),
    [readiness.data, forecast.data],
  );

  if (readiness.isPending) return <Loading />;
  if (readiness.isError) return <ErrorNote error={readiness.error} onRetry={() => void readiness.refetch()} />;

  const data = readiness.data;
  const last = data.series[data.series.length - 1];
  const name = units.data?.find((u) => u.unit_id === unitId)?.name ?? unitId;
  const fc = forecast.data;

  return (
    <div className="page">
      <header className="page-head unit-head">
        <div>
          <h1>{name}</h1>
          {last && (
            <p className="unit-summary">
              {/* Each sentence is isolated so the numbers keep their order in Arabic. */}
              <bdi>
                {t("unit.readinessIn", { month: formatMonth(last.month, lang, "long") })}:{" "}
                <strong>{formatPct(last.readiness_pct, lang)}</strong>.
              </bdi>{" "}
              <bdi>
                {t("unit.assets", {
                  ready: formatNumber(last.ready_assets, lang),
                  assigned: formatNumber(last.assigned_assets, lang),
                })}
                .
              </bdi>
            </p>
          )}
        </div>
        <div className="field">
          <span className="field-label" id="horizon-label">
            {t("unit.horizon")}
          </span>
          <div className="segmented" role="group" aria-labelledby="horizon-label">
            {HORIZONS.map((h) => (
              <button key={h} type="button" aria-pressed={h === horizon} onClick={() => setHorizon(h)}>
                {t("unit.months", { count: h })}
              </button>
            ))}
          </div>
        </div>
      </header>

      {data.stale && (
        <p className="note warn" style={{ marginBottom: "1rem" }}>
          {t("unit.stale")}
        </p>
      )}

      <section className="panel" aria-labelledby="forecast-heading">
        <h2 id="forecast-heading" className="sr-only">
          {t("chart.median")}
        </h2>
        {fc && <FlagLines forecast={fc} />}
        {forecast.isError && <ErrorNote error={forecast.error} onRetry={() => void forecast.refetch()} />}
        {fc?.fallback && (
          <p className="note warn" style={{ marginBottom: "0.75rem" }}>
            {t("forecast.fallback")}
          </p>
        )}
        {fc?.short_history && (
          <p className="note info" style={{ marginBottom: "0.75rem" }}>
            {t("forecast.shortHistory", { months: fc.history_months })}
          </p>
        )}
        <figure className="chart-figure">
          <ForecastChart rows={rows} threshold={fc?.threshold} lang={lang} />
          <figcaption className="sr-only">
            {t("chart.summary", {
              past: Math.min(PAST_MONTHS, data.series.length),
              horizon,
              threshold: fc ? formatPct(fc.threshold, lang, 0) : "–",
            })}
          </figcaption>
        </figure>
        <ul className="chart-legend">
          <li>
            <span className="swatch" aria-hidden="true" />
            {t("chart.actual")}
          </li>
          <li>
            <span className="swatch median" aria-hidden="true" />
            {t("chart.median")}
          </li>
          <li>
            <span className="swatch band" aria-hidden="true" />
            {t("chart.band", { pct: formatPct(80, lang, 0) })}
          </li>
          {fc && (
            <li>
              <span className="swatch threshold" aria-hidden="true" />
              {t("chart.threshold", { value: formatPct(fc.threshold, lang, 0) })}
            </li>
          )}
        </ul>
        {fc?.clipped && (
          <p className="hint" style={{ marginTop: "0.5rem" }}>
            {t("forecast.clipped")}
          </p>
        )}
        {fc && (
          <>
            <div
              style={{ display: "flex", flexWrap: "wrap", gap: "1rem", marginTop: "0.875rem", alignItems: "center" }}
            >
              <button
                type="button"
                className="link-btn"
                aria-expanded={showTable}
                onClick={() => setShowTable((v) => !v)}
              >
                {showTable ? t("chart.hideTable") : t("chart.showTable")}
              </button>
              {me.role === "analyst" && me.assistant_enabled && (
                <Link to={`/assistant?unit=${unitId}`} className="btn secondary">
                  {t("unit.ask")}
                </Link>
              )}
            </div>
            {showTable && <ForecastTable forecast={fc} />}
            <Provenance forecast={fc} />
          </>
        )}
      </section>

      <div className="unit-grid">
        {context.data ? (
          <ContextPanel context={context.data} />
        ) : context.isError ? (
          <ErrorNote error={context.error} />
        ) : (
          <div />
        )}
        <QualityPanel readiness={data} />
      </div>
    </div>
  );
}
