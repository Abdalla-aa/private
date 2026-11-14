// A dependency-free sparkline for the supporting sources. Mirrored in Arabic so time runs right to left.

export interface SparkPoint {
  x: number;
  y: number;
}

export function sparklinePoints(values: (number | null)[], width: number, height: number, pad = 3): SparkPoint[] {
  const present = values.flatMap((v, i) => (v === null ? [] : [{ v, i }]));
  if (present.length < 2) return [];
  const min = Math.min(...present.map((p) => p.v));
  const max = Math.max(...present.map((p) => p.v));
  const span = max - min || 1;
  const step = (width - pad * 2) / Math.max(1, values.length - 1);
  return present.map((p) => ({ x: pad + p.i * step, y: pad + (height - pad * 2) * (1 - (p.v - min) / span) }));
}

export function Sparkline({
  values,
  mirrored,
  label,
}: {
  values: (number | null)[];
  mirrored: boolean;
  label: string;
}) {
  const width = 200;
  const height = 44;
  const points = sparklinePoints(values, width, height);
  const path = points.map((p, k) => `${k === 0 ? "M" : "L"}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");
  return (
    <svg
      className={`sparkline${mirrored ? " mirrored" : ""}`}
      viewBox={`0 0 ${width} ${height}`}
      preserveAspectRatio="none"
      role="img"
      aria-label={label}
    >
      <path
        d={path}
        fill="none"
        stroke="var(--ink-2)"
        strokeWidth="1.5"
        strokeLinejoin="round"
        vectorEffect="non-scaling-stroke"
      />
    </svg>
  );
}
