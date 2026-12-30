/* ============================================================
   L&D chart primitives, rebuilt on recharts via the shadcn chart
   wrappers (AreaLine / Donut / Scatter) with two documented HTML
   exceptions: the inline mini/stacked composition bars and the
   ranked DotPlot bars, where a recharts instance per row costs
   more than it buys. All colors derive from the theme's semantic
   variables (see src/lib/chartTheme.js).

   Mark specs: 2px series lines, thin bars with 4px rounded data
   ends, 2px surface gaps between stacked segments, single-hue
   sequential fills, tooltips everywhere.
   ============================================================ */

import { useMemo } from "react";
import {
  BarChart,
  Bar,
  PieChart,
  Pie,
  Cell,
  ReferenceArea,
  ScatterChart as RechartsScatter,
  Scatter,
  XAxis,
  YAxis,
  ZAxis,
  CartesianGrid,
} from "recharts";
import {
  ChartContainer,
  ChartTooltip,
  ChartTooltipContent,
} from "@/components/ui/chart";
import { CSS_VAR, contrastText, resolveSemantics } from "@/lib/chartTheme";

/* Fixed categorical slot order, assign by slot, never cycle. */
const CATEGORY_SLOTS = [
  "var(--primary)",
  "var(--chart-1)",
  "var(--chart-2)",
  "var(--chart-3)",
  "var(--chart-4)",
  "var(--chart-5)",
];

/* Readiness/status tones shared by the pipeline + mobility rows. */
const READINESS_TONES = {
  ready: "var(--chart-2)",
  close: "var(--chart-4)",
  gap: "color-mix(in oklab, var(--chart-1) 70%, var(--card))",
  far: "var(--muted-foreground)",
};

function safeMax(values) {
  return Math.max(...values, 1);
}

/* Axis/tick values recharts derives from a float domain (e.g. max * 1.05)
   carry binary dust like 0.6930000000000001. Format every numeric label at
   the display boundary so no computed tick ever shows raw floats. Trailing
   zeros are stripped, so ints still render as "5" and 1dp data as "69.2". */
function fmtTick(value) {
  const n = Number(value);
  if (!Number.isFinite(n)) return value;
  return String(Number(n.toFixed(2)));
}

/* ---- Donut (expertise depth) ---------------------------------- */

export function DonutChart({ segments, centerLabel, centerValue }) {
  /* Ordinal data (novice -> expert): a single-hue light->dark ramp,
     not categorical hues. */
  const ordinalTones = [
    "color-mix(in oklab, var(--primary) 35%, var(--card))",
    "color-mix(in oklab, var(--primary) 65%, var(--card))",
    "var(--primary)",
  ];
  const data = segments.filter((segment) => segment.value > 0);
  const config = Object.fromEntries(
    segments.map((segment, index) => [
      segment.label,
      { label: segment.label, color: ordinalTones[index] },
    ]),
  );

  return (
    <div
      className="grid items-center gap-3"
      style={{ gridTemplateColumns: "minmax(108px,132px) 1fr", maxWidth: 620 }}
    >
      <div className="relative">
        <ChartContainer
          config={config}
          className="aspect-square max-h-[150px] w-full"
        >
          <PieChart>
            <ChartTooltip
              content={<ChartTooltipContent nameKey="label" hideLabel />}
            />
            <Pie
              data={data}
              dataKey="value"
              nameKey="label"
              innerRadius="62%"
              outerRadius="92%"
              strokeWidth={2}
              stroke="var(--card)"
            >
              {data.map((segment) => (
                <Cell
                  key={segment.label}
                  fill={ordinalTones[segments.indexOf(segment)]}
                />
              ))}
            </Pie>
          </PieChart>
        </ChartContainer>
        <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
          <span className="text-xl font-bold tabular-nums">{centerValue}</span>
          <span className="text-[9px] font-medium uppercase tracking-wider text-muted-foreground">
            {centerLabel}
          </span>
        </div>
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-1.5">
        {segments.map((segment, index) => (
          <span
            key={segment.label}
            className="inline-flex items-center gap-1.5 text-xs text-muted-foreground"
          >
            <i
              className="inline-block size-2.5 rounded-[2px]"
              style={{ background: ordinalTones[index] }}
            />
            {segment.label}
            <strong className="font-semibold text-foreground">
              {segment.value}
            </strong>
          </span>
        ))}
      </div>
    </div>
  );
}

/* ---- Area line (composition, level histogram) ------------------ */

export function AreaLineChart({ points, height = 210, xLabel }) {
  const config = {
    value: { label: xLabel || "Count", color: CSS_VAR.primary },
  };

  return (
    <ChartContainer
      config={config}
      className="aspect-auto w-full"
      style={{ height }}
    >
      <BarChart
        data={points}
        margin={{ top: 12, right: 16, bottom: 4, left: 0 }}
      >
        <CartesianGrid
          vertical={false}
          strokeDasharray="0"
          stroke="var(--border)"
        />
        <XAxis
          dataKey="label"
          tickLine={false}
          axisLine={false}
          tickMargin={8}
          minTickGap={24}
        />
        <YAxis
          tickLine={false}
          axisLine={false}
          width={36}
          allowDecimals={false}
        />
        <ChartTooltip content={<ChartTooltipContent hideLabel={false} />} />
        <Bar dataKey="value" fill={CSS_VAR.primary} radius={[4, 4, 0, 0]} />
      </BarChart>
    </ChartContainer>
  );
}

/* ---- Scatter (category coverage, leverage, strengths) ---------- */

function ScatterTooltipContent({ active, payload, xLabel, yLabel }) {
  if (!active || !payload?.length) return null;
  const d = payload[0]?.payload || {};
  return (
    <div className="grid min-w-[8rem] gap-1 rounded-lg border bg-popover px-2.5 py-1.5 text-xs shadow-xl">
      <div className="font-medium text-foreground">{d.label}</div>
      <div className="grid gap-0.5 text-muted-foreground">
        <span>
          {xLabel}: {fmtTick(d.x)}
        </span>
        <span>
          {yLabel}: {fmtTick(d.y)}
        </span>
      </div>
    </div>
  );
}

export function ScatterChart({
  points,
  xLabel,
  yLabel,
  xMax,
  yMax,
  numbered = false,
  numberColor = null,
  highlight = null, // "top-right" | "top-left" | "bottom-right" | "bottom-left"
}) {
  const data = points.map((point, index) => ({ ...point, index }));

  // Explicit numeric axis tops (mirrors what recharts' "auto" domain would
  // pick for non-negative data). Having exact tops lets the highlight
  // rectangle use real coordinates — recharts' "dataMax" string is not
  // reliably parsed inside ReferenceArea.
  const maxX = Math.max(0, ...points.map((point) => Number(point.x) || 0));
  const maxY = Math.max(0, ...points.map((point) => Number(point.y) || 0));
  // Ceil to 2dp: max * 1.05 itself carries binary dust (0.66 * 1.05 =
  // 0.6930000000000001), and recharts derives tick labels from the domain.
  // Ceil (never round down) so no dot is clipped; tickFormatter below is
  // the backstop for any tick recharts still invents.
  const ceil2 = (v) => Math.ceil(Number(v) * 100 - 1e-9) / 100;
  const xTop =
    Number.isFinite(xMax) && xMax > 0 ? ceil2(xMax * 1.05) : ceil2(maxX * 1.05) || 1;
  const yTop =
    Number.isFinite(yMax) && yMax > 0 ? ceil2(yMax * 1.05) : ceil2(maxY * 1.05) || 1;

  // Desirable-corner shading: tint the quadrant where high x AND high y
  // both mean "good" (e.g. deep + widely held) — from mid-domain to the top.
  const HIGHLIGHTS = {
    "top-right": { x1: xTop / 2, x2: xTop, y1: yTop / 2, y2: yTop },
    "top-left": { x1: 0, x2: xTop / 2, y1: yTop / 2, y2: yTop },
    "bottom-right": { x1: xTop / 2, x2: xTop, y1: 0, y2: yTop / 2 },
    "bottom-left": { x1: 0, x2: xTop / 2, y1: 0, y2: yTop / 2 },
  };

  // Custom shape that draws the dot and, when numbered, the index number inside.
  // numberColor: explicit color wins; otherwise the label auto-contrasts
  // against the dot fill (readable on both the light and dark theme).
  // Resolved once per chart render, not per dot (getComputedStyle is slow).
  const resolvedNumberColor = useMemo(
    () => numberColor || contrastText(resolveSemantics().primary || "#334155"),
    [numberColor],
  );
  const renderDot = (props) => {
    const { cx, cy, payload } = props;
    if (cx == null || cy == null) return null;

    const maxSize = Math.max(1, ...points.map((point) => point.size || 0));
    const r = 6 + 8 * Math.sqrt(Math.max(0, payload.size || 0) / maxSize);

    return (
      <g key={payload.index}>
        <circle
          cx={cx}
          cy={cy}
          r={r}
          fill="color-mix(in oklab, var(--primary) 88%, transparent)"
          stroke="none"
        />
        {numbered && (
          <text
            x={cx}
            y={cy + 3}
            textAnchor="middle"
            fill={resolvedNumberColor}
            fontSize="8.5"
            fontWeight="800"
            pointerEvents="none"
          >
            {payload.index + 1}
          </text>
        )}
      </g>
    );
  };

  return (
    <ChartContainer
      config={{}}
      className="aspect-auto w-full"
      style={{ height: 260 }}
    >
      <RechartsScatter margin={{ top: 24, right: 24, bottom: 26, left: 28 }}>
        {highlight && HIGHLIGHTS[highlight] && (
          <ReferenceArea
            {...HIGHLIGHTS[highlight]}
            fill="color-mix(in oklab, var(--chart-2) 36%, transparent)"
            stroke="none"
          />
        )}
        <CartesianGrid vertical={false} stroke="var(--border)" />
        <XAxis
          type="number"
          dataKey="x"
          name={xLabel}
          label={{
            value: xLabel,
            position: "insideBottom",
            offset: -18,
            fontSize: 11,
          }}
          domain={[0, xTop]}
          tickFormatter={fmtTick}
          tickLine={false}
          axisLine={false}
          tickMargin={8}
        />
        <YAxis
          type="number"
          dataKey="y"
          name={yLabel}
          label={{
            value: yLabel,
            angle: -90,
            position: "insideLeft",
            offset: -20,
            fontSize: 11,
          }}
          domain={[0, yTop]}
          tickFormatter={fmtTick}
          tickLine={false}
          axisLine={false}
          width={36}
          allowDecimals={false}
        />
        <ZAxis type="number" dataKey="size" range={[36, 220]} />
        <ChartTooltip
          content={<ScatterTooltipContent xLabel={xLabel} yLabel={yLabel} />}
          cursor={{ strokeDasharray: "3 3", stroke: "var(--border)" }}
        />
        <Scatter
          data={data}
          shape={renderDot} // <-- use custom shape
          isAnimationActive={false}
        />
      </RechartsScatter>
    </ChartContainer>
  );
}

/* ---- Composition bars (HTML: single-row, 2px surface gaps) ----- */

export function StackedBar({ segments, colors = CATEGORY_SLOTS }) {
  const total = safeMax([
    segments.reduce((sum, segment) => sum + segment.value, 0),
    1,
  ]);

  return (
    <div>
      <div className="mb-2 flex h-3 overflow-hidden rounded-[4px] border bg-muted">
        {segments.map((segment, index) => (
          <span
            key={segment.label}
            title={`${segment.label}: ${segment.value}`}
            style={{
              width: `${(segment.value / total) * 100}%`,
              background: colors[index % colors.length],
              borderRight:
                index < segments.length - 1 ? "2px solid var(--card)" : "none",
            }}
          />
        ))}
      </div>
      <div className="flex flex-wrap gap-x-3 gap-y-1">
        {segments.map((segment, index) => (
          <span
            key={segment.label}
            className="inline-flex items-center gap-1.5 text-xs text-muted-foreground"
          >
            <i
              className="inline-block size-2.5 rounded-[2px]"
              style={{ background: colors[index % colors.length] }}
            />
            {segment.label}
            <strong className="font-semibold text-foreground">
              {segment.value}
            </strong>
          </span>
        ))}
      </div>
    </div>
  );
}

export function MiniStackedBar({ segments, colors }) {
  const tones =
    colors ||
    segments.map((segment) => {
      const key = segment.label.toLowerCase();
      if (key.startsWith("ready")) return READINESS_TONES.ready;
      if (key.startsWith("1-2") || key === "close")
        return READINESS_TONES.close;
      if (key.startsWith("3-5") || key === "gap") return READINESS_TONES.gap;
      return READINESS_TONES.far;
    });
  const total = safeMax([
    segments.reduce((sum, segment) => sum + segment.value, 0),
    1,
  ]);

  return (
    <div className="flex h-2 overflow-hidden rounded-[3px] border bg-muted">
      {segments.map((segment, index) => (
        <span
          key={segment.label}
          title={`${segment.label}: ${segment.value}`}
          style={{
            width: `${(segment.value / total) * 100}%`,
            background: tones[index % tones.length],
            borderRight:
              index < segments.length - 1 ? "2px solid var(--card)" : "none",
          }}
        />
      ))}
    </div>
  );
}

/* ---- Dot plot -> ranked horizontal bars (HTML) ----------------- */

export function DotPlot({ items, valueLabel, max, suffix = "" }) {
  const limit = max || safeMax(items.map((item) => item.value));
  return (
    <div className="grid gap-1.5">
      {items.map((item) => (
        <div
          className="grid items-center gap-2.5"
          style={{ gridTemplateColumns: "minmax(150px, 240px) 1fr 76px" }}
          key={item.label}
          title={`${item.label}: ${valueLabel(item)}`}
        >
          <span className="truncate text-xs font-medium">{item.label}</span>
          <span
            className="h-2.5 rounded-r-[4px] bg-primary/85"
            style={{ width: `${Math.max(2, (item.value / limit) * 100)}%` }}
          />
          <span className="text-right font-mono text-xs font-semibold tabular-nums">
            {valueLabel(item)}
            {suffix}
          </span>
        </div>
      ))}
    </div>
  );
}

/* ---- Small multiples (axis-less SVG sparklines) ---------------- */

export function SmallMultiplesLine({ items, xLabels }) {
  const width = 220;
  const height = 100;
  const padding = 14;
  const max = safeMax(items.flatMap((item) => item.values));

  return (
    <div
      className="grid gap-3"
      style={{ gridTemplateColumns: "repeat(auto-fill, minmax(190px, 1fr))" }}
    >
      {items.map((item) => (
        <div key={item.label}>
          <svg
            viewBox={`0 0 ${width} ${height}`}
            role="img"
            aria-label={`${item.label} level distribution`}
            className="w-full border-b"
          >
            {[1, 0.5].map((ratio) => {
              const y = height - padding - ratio * (height - padding * 2);
              return (
                <g key={ratio}>
                  <line
                    x1={padding}
                    x2={width - padding}
                    y1={y}
                    y2={y}
                    stroke="var(--border)"
                    strokeDasharray="2,3"
                  />
                  <text
                    x={width - padding}
                    y={y - 2}
                    textAnchor="end"
                    fill="var(--muted-foreground)"
                    fontSize="9"
                    fontWeight="700"
                  >
                    {Math.round(max * ratio)}
                  </text>
                </g>
              );
            })}
            <line
              x1={padding}
              x2={width - padding}
              y1={height - padding}
              y2={height - padding}
              stroke="var(--border)"
            />
            {item.values.map((value, index) => {
              const x =
                padding +
                (index / (item.values.length - 1 || 1)) * (width - padding * 2);
              const y =
                height - padding - (value / max) * (height - padding * 2);
              return (
                <rect
                  key={index}
                  x={x - 6}
                  y={y}
                  width={12}
                  height={height - padding - y}
                  rx={2}
                  fill="var(--primary)"
                >
                  <title>{`L${index}: ${value} employees`}</title>
                </rect>
              );
            })}
          </svg>
          <strong
            className="mt-1.5 block truncate text-xs font-semibold"
            title={item.label}
          >
            {item.label}
          </strong>
          <span className="text-[9px] font-semibold text-muted-foreground">
            {xLabels.join(" · ")}
          </span>
        </div>
      ))}
    </div>
  );
}
