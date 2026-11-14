// Pure data shaping for the readiness chart, kept apart from Recharts so it can be unit-tested.

import type { ForecastOut, ReadinessPoint } from "../api/types";

export interface ChartRow {
  month: string;
  actual?: number;
  p10?: number;
  p50?: number;
  p90?: number;
  band?: [number, number];
}

/**
 * The last `pastMonths` actual values, then the forecast. The forecast series starts at the last actual point so
 * the median line and the interval grow out of the observed value instead of floating beside it.
 */
export function buildChartRows(
  series: ReadinessPoint[],
  forecast: ForecastOut | undefined,
  pastMonths = 24,
): ChartRow[] {
  const past: ChartRow[] = series.slice(-pastMonths).map((p) => ({ month: p.month, actual: round(p.readiness_pct) }));
  if (!forecast || past.length === 0) return past;
  const anchor = past[past.length - 1];
  if (anchor && anchor.month === forecast.as_of && anchor.actual !== undefined) {
    anchor.p50 = anchor.actual;
    anchor.band = [anchor.actual, anchor.actual];
  }
  const future: ChartRow[] = forecast.points.map((p) => ({
    month: p.month,
    p10: round(p.p10),
    p50: round(p.p50),
    p90: round(p.p90),
    band: [round(p.p10), round(p.p90)],
  }));
  return [...past, ...future];
}

/** A y-range that always shows the threshold and the whole interval, padded and clamped to 0-100. */
export function yDomain(rows: ChartRow[], threshold: number | undefined): [number, number] {
  const values: number[] = [];
  for (const r of rows) {
    if (r.actual !== undefined) values.push(r.actual);
    if (r.band) values.push(r.band[0], r.band[1]);
  }
  if (threshold !== undefined) values.push(threshold);
  if (values.length === 0) return [0, 100];
  const low = Math.max(0, Math.floor((Math.min(...values) - 4) / 5) * 5);
  const high = Math.min(100, Math.ceil((Math.max(...values) + 4) / 5) * 5);
  return [low, high === low ? Math.min(100, low + 10) : high];
}

function round(value: number): number {
  return Math.round(value * 10) / 10;
}
