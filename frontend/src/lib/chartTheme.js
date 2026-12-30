/* ============================================================
   chartTheme, single source of truth for chart + graph colors.

   Every color derives from the theme's semantic CSS variables
   (:root in index.css / graph.css), so the theme palette, any
   future dark mode, and the d3 skill graph all share one source.
   Nothing in here hardcodes a palette hex.

   Two access patterns:
   - CSS_VAR.*: "var(--…)" strings passed straight to SVG
     attributes / recharts `fill`/`stroke` props.
   - resolve*(): reads the computed values once (mount time,
     cached by the caller) and normalizes them to hex via a
     canvas pixel readback, so oklch()/color-mix() strings can be
     used with the JS color math below.
   ============================================================ */

export const CSS_VAR = {
  background: "var(--background)",
  foreground: "var(--foreground)",
  card: "var(--card)",
  cardForeground: "var(--card-foreground)",
  muted: "var(--muted)",
  mutedForeground: "var(--muted-foreground)",
  border: "var(--border)",
  primary: "var(--primary)",
  primaryForeground: "var(--primary-foreground)",
  destructive: "var(--destructive)",
  chart1: "var(--chart-1)",
  chart2: "var(--chart-2)",
  chart3: "var(--chart-3)",
  chart4: "var(--chart-4)",
  chart5: "var(--chart-5)",
};

const SEMANTIC_VARS = [
  "--background",
  "--foreground",
  "--card",
  "--card-foreground",
  "--muted",
  "--muted-foreground",
  "--border",
  "--primary",
  "--primary-foreground",
  "--destructive",
  "--chart-1",
  "--chart-2",
  "--chart-3",
  "--chart-4",
  "--chart-5",
];

/* Read :root custom properties and normalize to hex. Raw strings
   (oklch(…), color-mix(…)) are resolved by drawing them into an
   offscreen canvas, the browser does the color math. */
let colorCanvas = null;

function cssColorToHex(colorString) {
  if (!colorString) return null;
  if (!colorCanvas) {
    colorCanvas = document.createElement("canvas");
    colorCanvas.width = 1;
    colorCanvas.height = 1;
  }
  const ctx = colorCanvas.getContext("2d", { willReadFrequently: true });
  ctx.clearRect(0, 0, 1, 1);
  ctx.fillStyle = "#000";
  ctx.fillStyle = colorString;
  ctx.fillRect(0, 0, 1, 1);
  const [r, g, b, a] = ctx.getImageData(0, 0, 1, 1).data;
  if (a === 0) return null;
  const toHex = (v) => v.toString(16).padStart(2, "0");
  return `#${toHex(r)}${toHex(g)}${toHex(b)}`;
}

const readRootVar = (name) =>
  getComputedStyle(document.documentElement).getPropertyValue(name).trim();

export function resolveSemantics() {
  const out = {};
  SEMANTIC_VARS.forEach((name) => {
    out[name.slice(2)] = cssColorToHex(readRootVar(name));
  });
  return out;
}

/* Mirrors the --graph-* ramps declared in styles/graph.css. */
export function resolveGraphRamps() {
  const level = [];
  const demand = [];
  for (let i = 0; i <= 5; i++) {
    level.push(cssColorToHex(readRootVar(`--graph-level-${i}`)));
  }
  for (let i = 1; i <= 5; i++) {
    demand.push(cssColorToHex(readRootVar(`--graph-demand-${i}`)));
  }
  return { level, demand };
}

/* ---- Color math (hex in, hex out) ---- */

const hexToRgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
const rgbToHex = (rgb) =>
  `#${rgb
    .map((v) => Math.round(Math.min(255, Math.max(0, v))).toString(16).padStart(2, "0"))
    .join("")}`;

const luminance = (hex) => {
  const [r, g, b] = hexToRgb(hex);
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};

/* Dark text on light fills, white text on dark fills. */
export const contrastText = (hex) => (luminance(hex) >= 120 ? "#131313" : "#ffffff");

/* t < 0 darkens toward black, t > 0 lightens toward white. */
export const shade = (hex, t) => {
  const target = t < 0 ? [0, 0, 0] : [255, 255, 255];
  const rgb = hexToRgb(hex).map((v, i) =>
    Math.round(v + (target[i] - v) * Math.abs(t)),
  );
  return rgbToHex(rgb);
};

export const mixHex = (a, b, t) => {
  const ca = hexToRgb(a);
  const cb = hexToRgb(b);
  return rgbToHex(ca.map((v, i) => v + (cb[i] - v) * t));
};

/* Stroke color paired with a ramp fill (darker mix of the same hue). */
export const rampStroke = (fillHex) => shade(fillHex, -0.25);

/* ---- Interpolated ramp for "relative score" coloring ---- */

export const rampAt = (stops, t) => {
  const x = Math.min(1, Math.max(0, t)) * (stops.length - 1);
  const i = Math.min(stops.length - 2, Math.floor(x));
  return mixHex(stops[i], stops[i + 1], x - i);
};

/* Named ramps for the L&D dashboard, anchored on semantic tokens.
   `sem` comes from resolveSemantics(). */
export function buildLndRamps(sem) {
  const c = sem.card || "#ffffff";
  const p = sem.primary || "#334155";
  const d = sem.destructive || "#dc2626";
  const o = sem["chart-4"] || "#d97706";
  const s = sem["muted-foreground"] || "#64748b";
  const g = sem["chart-2"] || "#16a34a";
  return {
    /* unlock / ripple: primary ramp */
    coral: [mixHex(p, c, 0.84), p, shade(p, -0.35)],
    /* urgency / shortfall: destructive ramp */
    red: [mixHex(d, c, 0.86), mixHex(d, c, 0.45), d, shade(d, -0.35)],
    /* gap magnitude: chart-4 (warning) ramp */
    oxide: [mixHex(o, c, 0.86), mixHex(o, c, 0.5), o, shade(o, -0.35)],
    /* depth / intensity: muted-foreground ramp */
    steel: [mixHex(s, c, 0.82), mixHex(s, c, 0.5), s, shade(s, -0.3)],
    /* demand / coverage: chart-2 (success) ramp */
    green: [mixHex(g, c, 0.88), mixHex(g, c, 0.45), shade(g, -0.25)],
    /* coverage diverging: destructive -> neutral -> success */
    cov: [d, mixHex(d, c, 0.4), mixHex(s, c, 0.75), mixHex(g, c, 0.45), shade(g, -0.25)],
  };
}

/* Categorical palette for multi-series charts and graph previews.
   Slot order is fixed and anchored on the theme's chart ramp,
   assign by slot, never cycle. Only the first three slots are
   all-pairs validated against the surface; series beyond that rely
   on position/labels too (fold >8 into "Other"). */
export function categoricalPalette(sem) {
  const slots = [
    sem.primary,
    sem["chart-1"],
    sem["chart-2"],
    sem["chart-3"],
    sem["chart-4"],
    sem["chart-5"],
  ].filter(Boolean);
  const extras = [
    sem["chart-1"] && shade(sem["chart-1"], 0.25),
    sem["chart-3"] && shade(sem["chart-3"], -0.2),
    sem["chart-5"] && shade(sem["chart-5"], 0.3),
  ].filter(Boolean);
  return [...slots, ...extras];
}

/* Greyscale intensity ramp (matrix demand cells 1-5). */
export function greyRamp(sem) {
  const c = sem.card || "#ffffff";
  const f = sem.foreground || "#0f172a";
  return [mixHex(f, c, 0.95), mixHex(f, c, 0.85), mixHex(f, c, 0.72), mixHex(f, c, 0.45), f];
}
