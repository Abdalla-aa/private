// The unit page's hero: two years of actual readiness, the forecast cone (80% interval) and the threshold rule.
// In Arabic the time axis runs right to left and the value axis moves to the right edge.

import { useTranslation } from "react-i18next";
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
  type TooltipContentProps,
} from "recharts";

import type { Language } from "../api/types";
import { type ChartRow, yDomain } from "../lib/chartData";
import { formatMonth, formatMonthTick, formatPct } from "../lib/format";

const INK = "#1d2b3a";
const FORECAST = "#2f6f8f";
const THRESHOLD = "#b07800";
const GRID = "#e7ebee";
const TICK = "#566475";

type TipProps = Partial<TooltipContentProps> & { lang: Language };

function ChartTip({ active, payload, lang }: TipProps) {
  const { t } = useTranslation();
  const row = payload?.[0]?.payload as ChartRow | undefined;
  if (!active || !row) return null;
  const lines: [string, number][] = [];
  if (row.actual !== undefined) lines.push([t("chart.actual"), row.actual]);
  if (row.p50 !== undefined && row.p10 !== undefined && row.p90 !== undefined) {
    lines.push([t("chart.upper"), row.p90], [t("chart.p50"), row.p50], [t("chart.lower"), row.p10]);
  }
  return (
    <div className="chart-tooltip" dir={lang === "ar" ? "rtl" : "ltr"}>
      <div className="tt-month">{formatMonth(row.month, lang, "long")}</div>
      {lines.map(([name, value]) => (
        <div className="tt-row" key={name}>
          <span>{name}</span>
          <span>{formatPct(value, lang)}</span>
        </div>
      ))}
    </div>
  );
}

/** The threshold's name at the start side of the plot, with the text direction of the interface language. */
function ThresholdLabel({
  viewBox,
  text,
  rtl,
}: {
  viewBox?: { x?: number; y?: number; width?: number };
  text: string;
  rtl: boolean;
}) {
  const x = viewBox?.x ?? 0;
  const y = viewBox?.y ?? 0;
  const width = viewBox?.width ?? 0;
  return (
    <text
      x={rtl ? x + width - 6 : x + 6}
      y={y - 6}
      fill="#7a5300"
      fontSize={12}
      textAnchor="start"
      direction={rtl ? "rtl" : "ltr"}
    >
      {text}
    </text>
  );
}

interface Props {
  rows: ChartRow[];
  threshold: number | undefined;
  lang: Language;
}

export function ForecastChart({ rows, threshold, lang }: Props) {
  const { t } = useTranslation();
  const rtl = lang === "ar";
  const domain = yDomain(rows, threshold);
  const firstForecast = rows.find((r) => r.p10 !== undefined)?.month;

  return (
    // The SVG is laid out left-to-right in both languages; mirroring is done with `reversed` and the axis side, so
    // label anchors and clipping behave the same way in Arabic.
    <div className="chart-box" data-testid="forecast-chart" dir="ltr">
      <ResponsiveContainer width="100%" height="100%">
        <ComposedChart data={rows} margin={{ top: 12, right: rtl ? 4 : 18, bottom: 4, left: rtl ? 18 : 4 }}>
          <CartesianGrid vertical={false} stroke={GRID} />
          <XAxis
            dataKey="month"
            reversed={rtl}
            tickFormatter={(m: string) => formatMonthTick(m, lang)}
            interval="preserveStartEnd"
            minTickGap={28}
            tick={{ fill: TICK, fontSize: 12 }}
            tickLine={false}
            axisLine={{ stroke: "#c3cbd2" }}
          />
          <YAxis
            domain={domain}
            orientation={rtl ? "right" : "left"}
            tickFormatter={(v: number) => formatPct(v, lang, 0)}
            tick={{ fill: TICK, fontSize: 12 }}
            tickLine={false}
            axisLine={false}
            width={52}
          />
          {firstForecast && (
            <ReferenceLine x={firstForecast} stroke="#c3cbd2" strokeDasharray="2 4" ifOverflow="extendDomain" />
          )}
          <Area
            type="linear"
            dataKey="band"
            stroke="none"
            fill={FORECAST}
            fillOpacity={0.2}
            isAnimationActive={false}
            name={t("chart.band", { pct: formatPct(80, lang, 0) })}
          />
          <Line
            type="linear"
            dataKey="actual"
            stroke={INK}
            strokeWidth={2}
            dot={false}
            isAnimationActive={false}
            name={t("chart.actual")}
          />
          <Line
            type="linear"
            dataKey="p50"
            stroke={FORECAST}
            strokeWidth={2}
            strokeDasharray="6 4"
            dot={false}
            isAnimationActive={false}
            name={t("chart.median")}
          />
          {threshold !== undefined && (
            <ReferenceLine
              y={threshold}
              stroke={THRESHOLD}
              strokeWidth={1.5}
              ifOverflow="extendDomain"
              label={<ThresholdLabel text={t("chart.threshold", { value: formatPct(threshold, lang, 0) })} rtl={rtl} />}
            />
          )}
          <Tooltip content={<ChartTip lang={lang} />} cursor={{ stroke: "#c3cbd2" }} />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}
