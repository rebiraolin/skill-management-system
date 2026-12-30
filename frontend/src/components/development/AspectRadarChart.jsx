import {
  PolarAngleAxis,
  PolarGrid,
  PolarRadiusAxis,
  Radar,
  RadarChart,
  ResponsiveContainer,
} from "recharts";

/* Axis tick that wraps long aspect names onto up to 3 short lines so labels
   never overflow the chart or get clipped at the edges. */
function RadarTick({ x, y, payload, textAnchor }) {
  const words = String(payload?.value || "").split(/\s+/);
  const lines = [];
  let line = "";
  words.forEach((word) => {
    const next = line ? `${line} ${word}` : word;
    if (next.length > 12 && line) {
      lines.push(line);
      line = word;
    } else {
      line = next;
    }
  });
  if (line) lines.push(line);
  const shown = lines.slice(0, 3);
  return (
    <text
      x={x}
      y={y}
      textAnchor={textAnchor}
      fontSize={10}
      fontWeight={600}
      fill="var(--foreground)"
    >
      {shown.map((part, i) => (
        <tspan key={i} x={x} dy={i === 0 ? -((shown.length - 1) * 5) : 10}>
          {part}
        </tspan>
      ))}
    </text>
  );
}

/* Radar of one parent skill's aspects: each spoke is an aspect's effective
   level (0..5) in that parent's context. Derived parents show their
   weighted average in the title; shared aspects get a footnote. */
export default function AspectRadarChart({
  breakdown = [],
  derivedLevel = null,
  height = 280,
}) {
  if (!breakdown.length) return null;
  const data = breakdown.map((row) => ({
    aspect: row.label || row.aspect,
    level: Math.max(0, Math.min(5, Number(row.level) || 0)),
    weight: row.weight,
  }));
  return (
    <div>
      <div className="mb-1 flex items-baseline justify-between gap-2">
        <span className="text-xs font-semibold text-muted-foreground">
          Aspect profile
        </span>
        {derivedLevel !== null && (
          <span className="text-xs font-bold tabular-nums">
            Derived{" "}
            {Number.isInteger(Number(derivedLevel))
              ? `L${derivedLevel}`
              : `L${Number(derivedLevel).toFixed(1)}`}
          </span>
        )}
      </div>
      <div style={{ height }}>
        <ResponsiveContainer width="100%" height="100%">
          <RadarChart
            data={data}
            outerRadius="68%"
            margin={{ top: 8, right: 28, bottom: 8, left: 28 }}
          >
            <PolarGrid stroke="var(--muted-foreground)" strokeOpacity={0.35} />
            {/* Pinned 0-5 scale: without this, recharts fits the domain to
                the data, so a maxed-out 5 stops short of the outer ring and
                looks weaker than it is. Explicit ticks draw all five level
                rings (0-5). */}
            <PolarRadiusAxis
              domain={[0, 5]}
              ticks={[0, 1, 2, 3, 4, 5]}
              tick={false}
              axisLine={false}
            />
            <PolarAngleAxis
              dataKey="aspect"
              tick={<RadarTick />}
              interval={0}
            />
            <Radar
              dataKey="level"
              stroke="var(--radar)"
              strokeWidth={2.5}
              fill="var(--radar)"
              fillOpacity={0.45}
              dot={{ r: 3, fill: "var(--radar)" }}
              animationDuration={400}
              animationEasing="ease-out"
            />
          </RadarChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
