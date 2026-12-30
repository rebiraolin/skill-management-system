import { useEffect, useMemo, useState } from "react";

/* Module-level so the render body stays pure: the "cached x min ago" label
   reads the clock only when formatting a timestamp, never during render. */
function formatCachedAt(ts) {
  if (!ts) return "";
  const d = new Date(ts);
  const diff = Date.now() - ts;
  const mins = Math.round(diff / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min ago`;
  const hrs = Math.round(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  return d.toLocaleString();
}

/* Module-level cache reader (used in the lazy state initializer, before
   hooks that depend on the session have run). */
function readCache(userId) {
  try {
    const raw = localStorage.getItem(`lnd_report_cache_${userId || "anon"}`);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!parsed?.data) return null;
    return parsed;
  } catch {
    return null;
  }
}
import { useParams, useNavigate } from "react-router-dom";
import usePageTitle from "../../lib/usePageTitle";
import { downloadCsv } from "../../lib/csv";
import { lndReportRows } from "../../lib/lndCsv";
import { apiGet } from "../../api/client";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  Table,
  TableHeader,
  TableBody,
  TableRow,
  TableHead,
  TableCell,
} from "@/components/ui/table";
import EmptyState from "../common/EmptyState";
import Icon from "../common/Icon";
import Notice from "../common/Notice";
import { pushToast, useToastMessages } from "../common/toast";
import PagedList from "../common/PagedList";
import StatCard from "../common/StatCard";
import SectionHeader from "../common/SectionHeader";
import NotFoundPage from "../../pages/NotFoundPage";
import LoadingState, { PageLoading } from "../common/LoadingState";
import {
  buildLndRamps,
  contrastText,
  greyRamp,
  rampAt,
  resolveSemantics,
} from "@/lib/chartTheme";
import {
  AreaLineChart,
  DonutChart,
  DotPlot,
  MiniStackedBar,
  ScatterChart,
  SmallMultiplesLine,
  StackedBar,
} from "./LndCharts";

/* ------------------------------------------------------------------ *
 * Graph visualization specs
 *
 * Every stat section owns ONE "View in skill graph" button. Clicking it
 * hands a spec to the full-screen graph overlay:
 *   { title, colors: {skillId: hex}, gradient: [[hex, label], ...],
 *     values, dimOthers, gap: Set, highlight: Set }
 * Quantitative specs color nodes CONTINUOUSLY, GraphView applies the
 * interpolated hex inline, so the graph reads as a scale, not buckets.
 * Categorical specs (e.g. risk) still ship discrete classes.
 * ------------------------------------------------------------------ */

/** Map each item to an interpolated color by its relative score (0..1 of max). */
function rampColors(items, valueFn, stops) {
  const max = Math.max(...items.map(valueFn), 1);
  const colors = {};
  items.forEach((item) => {
    colors[item.skill] = rampAt(stops, valueFn(item) / max);
  });
  return colors;
}

/**
 * Spec for one role's requirement tree (readiness / mobility rows). Each
 * demanded skill is colored by how many people meet its requirement and
 * carries a value line "5/12 at L3", so the graph mirrors the numbers on
 * the dashboard row (coverage shares sum up to the ready/close counts).
 */
function coverageSpec(prefix, row, total, ramps) {
  const colors = {};
  const values = {};
  Object.entries(row.skill_levels || {}).forEach(([skill, req]) => {
    const cov = row.covered?.[skill] ?? 0;
    const ratio = total ? cov / total : 0;
    colors[skill] = rampAt(ramps.cov, ratio);
    values[skill] = `${cov}/${total} at L${req}`;
  });
  return {
    title: `${prefix}${row.name}`,
    subtitle: "Node fill = share of people meeting each requirement",
    colors,
    values,
    gradient: [
      [ramps.cov[0], "Nobody meets it"],
      [ramps.cov[2], "About half"],
      [ramps.cov[4], "Fully met"],
    ],
    dimOthers: true,
    gap: new Set(row.short_skills || []),
    highlight: new Set(Object.keys(colors)),
  };
}

const LABEL_CLASS = "text-xs font-medium text-muted-foreground";
const NAME_CLASS = "min-w-0 truncate text-xs font-semibold";

function DepthDonut({ depth }) {
  return (
    <DonutChart
      centerLabel="Levels"
      centerValue={depth.total}
      segments={[
        { label: "Novice (L1-2)", value: depth.novice },
        { label: "Independent (L3)", value: depth.independent },
        { label: "Advanced / Expert (L4-5)", value: depth.expert },
      ]}
    />
  );
}

function CompositionChart({ rows }) {
  return (
    <AreaLineChart
      xLabel="Skills held"
      points={rows.map((row) => ({ label: row.label, value: row.count }))}
    />
  );
}

function DemandMatrix({ rows }) {
  const roleNames = [];
  rows.forEach((row) => {
    row.requirements.forEach((req) => {
      if (!roleNames.some(([id]) => id === req.role_id)) {
        roleNames.push([req.role_id, req.role_name]);
      }
    });
  });

  /* Greyscale intensity ramp resolved from the theme (1-5). */
  const levelFills = useMemo(() => greyRamp(resolveSemantics()), []);

  return (
    <div className="overflow-x-auto">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead className="text-left">Skill</TableHead>
            {roleNames.map(([, name]) => (
              <TableHead key={name} className="text-center">
                {name}
              </TableHead>
            ))}
            <TableHead className="text-center">Roles</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map((row, rowIndex) => {
            const byRole = Object.fromEntries(
              row.requirements.map((req) => [req.role_id, req.required_level]),
            );
            return (
              <TableRow key={row.skill}>
                <TableCell
                  className="max-w-[220px] truncate text-left text-sm font-semibold"
                  title={row.label}
                >
                  {row.label}
                </TableCell>
                {roleNames.map(([roleId]) => {
                  const level = byRole[roleId];
                  return (
                    <TableCell key={roleId} className="text-center">
                      {level ? (
                        <span
                          className="inline-block min-w-[30px] rounded-[4px] px-1.5 py-0.5 font-mono text-[10px] font-bold"
                          style={{
                            background: levelFills[level - 1],
                            color: contrastText(levelFills[level - 1]),
                            animationDelay: `${rowIndex * 0.05}s`,
                          }}
                        >
                          L{level}
                        </span>
                      ) : (
                        <span className="font-mono text-xs text-muted-foreground">
                          -
                        </span>
                      )}
                    </TableCell>
                  );
                })}
                <TableCell className="text-center font-mono text-xs font-bold">
                  {row.demand}
                </TableCell>
              </TableRow>
            );
          })}
        </TableBody>
      </Table>
    </div>
  );
}

function MobilityRow({ item, onOpenGraph, ramps }) {
  const other = Math.max(item.count - item.ready - item.close, 0);
  return (
    <div className="rounded-lg bg-muted p-2.5">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-x-2.5 gap-y-1">
        <span className={NAME_CLASS} title={item.name}>
          {item.name}
        </span>
        <span className={LABEL_CLASS}>
          {item.count} aiming · {item.ready} ready · {item.close} close · avg{" "}
          {item.avg_missing} skill{item.avg_missing === 1 ? "" : "s"} away
        </span>
        <Button
          variant="outline"
          size="sm"
          onClick={() =>
            onOpenGraph(
              coverageSpec("Internal mobility: ", item, item.count, ramps),
            )
          }
        >
          View in skill graph
        </Button>
      </div>
      <MiniStackedBar
        segments={[
          { label: "Ready", value: item.ready },
          { label: "Close", value: item.close },
          { label: "Further away", value: other },
        ]}
      />
    </div>
  );
}

/* Dashboard sections: one visible at a time instead of one endless page.
   Groups give the sidebar hierarchy; counts are filled in per render. */
const SECTIONS = [
  ["overview", "Overview", "overview"],
  ["readiness", "Role readiness", "gauge"],
  ["mobility", "Internal mobility", "mobility"],
  ["categories", "Categories", "category"],
  ["demand", "Demand", "demand"],
  ["leverage", "Leverage", "leverage"],
  ["priority", "Priority", "priority"],
  ["risk", "Risk", "risk"],
  ["distribution", "Distribution", "distribution"],
  ["strengths", "Strengths", "strength"],
];

const SECTION_GROUPS = [
  {
    label: "Workforce",
    items: [
      ["overview", "Overview", "overview", "Company-wide totals"],
      ["readiness", "Role readiness", "gauge", "Who is ready per role"],
      ["mobility", "Internal mobility", "mobility", "Who targets each role"],
    ],
  },
  {
    label: "Skills & gaps",
    items: [
      ["categories", "Categories", "category", "Coverage per skill category"],
      ["demand", "Demand", "demand", "Role-demanded skills"],
      ["leverage", "Leverage", "leverage", "Skills unlocking the most"],
      ["priority", "Priority", "priority", "What to train first"],
    ],
  },
  {
    label: "Depth & risk",
    items: [
      ["risk", "Risk", "risk", "Single-holder skills"],
      [
        "distribution",
        "Distribution",
        "distribution",
        "Levels across the company",
      ],
      ["strengths", "Strengths", "strength", "Most-held skills"],
    ],
  },
];

/* Preset dot-number colors for the numbered scatter charts: null means
   auto-contrast against the theme's primary color. */

export default function LndDashboard({ session, onOpenGraph }) {
  // Cached report is restored in the same lazy pass that declares the state
  // (reading localStorage synchronously at first render) instead of a
  // setState-in-effect dance: one render with cached data, no flicker.
  const [initial] = useState(() => {
    const cached = readCache(session?.user?.id);
    return {
      data: cached?.data || null,
      ts: cached?.ts || null,
    };
  });
  const [data, setData] = useState(initial.data);
  const [error, setError] = useState("");
  // Inline error for a failed refresh when cached data is on screen. The
  // toast shows it, so the state itself is unused, but clearing it keeps
  // the refresh flow's bookkeeping honest.
  const [, setRecomputeError] = useState("");
  useToastMessages([["error", error]]);
  const [loading, setLoading] = useState(!initial.data);
  const [isFromCache, setIsFromCache] = useState(Boolean(initial.data));
  const [cachedAt, setCachedAt] = useState(initial.ts);
  const [recomputing, setRecomputing] = useState(false);
  // Dot-number color on the numbered scatter charts. Persisted per browser:
  // null = auto-contrast (recommended), any hex = user override.
  const [numberColor] = useState(() => {
    try {
      return localStorage.getItem("lnd_scatter_number_color") || null;
    } catch {
      return null;
    }
  });
  const { section: sectionParam } = useParams();
  const navigate = useNavigate();
  const VALID_SECTIONS = new Set(SECTIONS.map(([key]) => key));
  // URL-driven section, fallback to "overview" for bare /lnd or /.
  const section = VALID_SECTIONS.has(sectionParam) ? sectionParam : "overview";
  const sectionLabel = SECTIONS.find(([key]) => key === section)?.[1];
  usePageTitle(sectionLabel ? `L&D · ${sectionLabel}` : "L&D analytics");
  const setSection = (next) => navigate(`/lnd/${next}`);
  const [spotlightRoleName] = useState(() => {
    const storageKey = `lnd-role-name:${session?.user?.id || ""}`;
    try {
      const roleName = sessionStorage.getItem(storageKey) || "";
      sessionStorage.removeItem(storageKey);
      sessionStorage.removeItem(`lnd-role:${session?.user?.id || ""}`);
      return roleName;
    } catch {
      return "";
    }
  });

  /* Ramp stops resolved from the theme once per mount. */
  const ramps = useMemo(() => buildLndRamps(resolveSemantics()), []);

  const cacheKey = useMemo(
    () => `lnd_report_cache_${session?.user?.id || "anon"}`,
    [session?.user?.id],
  );

  const saveCache = (report) => {
    try {
      localStorage.setItem(
        cacheKey,
        JSON.stringify({ data: report, ts: Date.now() }),
      );
    } catch {
      /* storage unavailable (private mode/quota): cache is best-effort */
    }
  };

  const fetchReport = (opts = {}) => {
    const { showLoading = true } = opts;
    if (showLoading) setLoading(true);
    else setRecomputing(true);
    setError("");
    setRecomputeError(""); // clear any previous inline error
    return apiGet("/analysis/lnd", { accessToken: session?.access_token })
      .then((report) => {
        setData(report);
        setIsFromCache(false);
        setCachedAt(Date.now());
        saveCache(report);
        return report;
      })
      .catch((err) => {
        const message = err.message || "Unable to load workforce analytics.";
        setError(message);
        // If we already have data (e.g., from cache), show inline error instead of full page
        if (data) {
          setRecomputeError(message);
        }
        throw err;
      })
      .finally(() => {
        setLoading(false);
        setRecomputing(false);
      });
  };

  useEffect(() => {
    if (!session?.access_token) return undefined;
    if (initial.data) {
      // Cache hit: data is already on screen, recompute is user-driven.
      return undefined;
    }
    // Defer the fetch one macrotask so the effect body performs no
    // synchronous setState (the rule-compliant way to kick off data
    // loading); fetchReport handles loading/error state in its callbacks.
    const timer = setTimeout(() => {
      fetchReport({ showLoading: true }).catch(() => {
        /* rejection already recorded as error state */
      });
    }, 0);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [session?.access_token, cacheKey]);

  const handleRecompute = () => fetchReport({ showLoading: !isFromCache });
  /* Managers need to circulate these numbers; there is no server-side
     report endpoint, so the loaded report is flattened client-side. */
  const handleExportCsv = () => {
    try {
      const stamp = new Date().toISOString().slice(0, 10);
      downloadCsv(`lnd-workforce-report-${stamp}.csv`, lndReportRows(data));
      pushToast("success", "Workforce report exported as CSV.");
    } catch (err) {
      pushToast("error", `Could not export the report: ${err.message}`);
    }
  };
  const handleClearCache = () => {
    try {
      localStorage.removeItem(cacheKey);
    } catch {
      /* storage unavailable: proceed with in-memory clear below */
    }
    setData(null); // clear in-memory data so full error page shows if fetch fails
    setIsFromCache(false);
    setCachedAt(null);
    setRecomputeError("");
    fetchReport({ showLoading: true });
  };

  if (loading) {
    return <PageLoading message="Computing workforce analytics…" />;
  }

  if (error && !data) {
    return (
      <main className="flex h-full items-center justify-center p-6">
        <Notice kind="error" className="max-w-[560px]">
          {error}
        </Notice>
      </main>
    );
  }

  const d = data;
  if (sectionParam && !VALID_SECTIONS.has(sectionParam)) {
    return <NotFoundPage />;
  }
  if (!d?.overview || d.overview.employee_count === 0) {
    return (
      <main className="flex h-full items-center justify-center p-6">
        <EmptyState className="max-w-[560px]">
          <strong className="text-sm font-semibold tracking-tight">
            No workforce data available yet.
          </strong>
          <span className="text-sm text-muted-foreground">
            Analytics will appear once employees register their skills.
          </span>
        </EmptyState>
      </main>
    );
  }

  const o = d.overview;
  const priorityMax = Math.max(
    ...(d.training_priority || []).map((s) => s.priority),
    1,
  );
  const gapDemandMax = Math.max(
    ...(d.gap_demand || []).map((s) => s.gap_points),
    1,
  );
  const sourceTotal =
    (d.source_breakdown?.resume || 0) +
    (d.source_breakdown?.self_assessed || 0) +
    (d.source_breakdown?.cascade || 0) +
    (d.source_breakdown?.derived || 0) +
    (d.source_breakdown?.other || 0);
  const show = (key) => section === key;

  /* Sidebar row counts: "how much is in this section" at a glance. All
     sources are arrays in the report payload (or undefined when empty). */
  const sectionCounts = {
    overview: null,
    readiness: (d.role_pipeline || []).length || null,
    mobility: (d.internal_mobility || []).length || null,
    categories: (d.category_coverage || []).length || null,
    demand: (d.gap_demand || []).length || null,
    leverage: (d.high_leverage || []).length || null,
    priority: (d.training_priority || []).length || null,
    risk: (d.bus_factor || []).length || null,
    distribution: (d.distribution || []).length || null,
    strengths: (d.top_held || []).length || null,
  };
  const rolesAtRisk = (d.bus_factor || []).filter(
    (item) => item.risk === "critical",
  ).length;
  const skillsWithGaps = o.skills_with_gaps;

  return (
    <main className="h-full w-full min-h-0 flex-1">
      <div className="flex h-full min-h-0">
        <aside className="flex w-[260px] shrink-0 flex-col relative overflow-y-auto border-r bg-card">
          <nav aria-label="Analytics sections" className="flex-1 px-2.5 py-3">
            {SECTION_GROUPS.map((group, groupIndex) => (
              <div
                key={group.label}
                className={groupIndex > 0 ? "mt-4 pt-0" : ""}
              >
                <p className="mb-1 px-2 text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">
                  {group.label}
                </p>
                {group.items.map(([key, label, icon, hint]) => {
                  const active = section === key;
                  const count = sectionCounts[key];
                  return (
                    <button
                      key={key}
                      type="button"
                      title={hint}
                      className={`group mb-0.5 flex w-full items-center gap-2.5 rounded-md px-2.5 py-2 text-left text-sm transition-colors ${
                        active
                          ? "bg-primary text-primary-foreground shadow-sm"
                          : "text-foreground/80 hover:bg-accent hover:text-foreground"
                      }`}
                      aria-current={active ? "page" : undefined}
                      onClick={() => setSection(key)}
                    >
                      <Icon
                        name={icon}
                        size={14}
                        className={
                          active
                            ? ""
                            : "text-muted-foreground group-hover:text-foreground"
                        }
                      />
                      <span className="min-w-0 flex-1 truncate font-medium">
                        {label}
                      </span>
                      {count != null && (
                        <span
                          className={`shrink-0 rounded-full px-1.5 py-0.5 text-[10px] font-semibold tabular-nums ${
                            active
                              ? "bg-primary-foreground/20 text-primary-foreground"
                              : "bg-muted text-muted-foreground"
                          }`}
                        >
                          {count}
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>
            ))}
          </nav>

          {/* Alert summary: the two numbers that usually need action. */}
          <div className="px-4">
            <div className="grid grid-cols-2 gap-2">
              <button
                type="button"
                onClick={() => setSection("risk")}
                className="rounded-lg bg-muted p-2.5 text-left transition-colors hover:bg-accent"
                title="Skills with at most one qualified holder"
              >
                <span className="block text-lg font-bold tabular-nums leading-none text-destructive">
                  {rolesAtRisk}
                </span>
                <span className="mt-1 block text-[10px] font-medium leading-tight text-muted-foreground">
                  critical risks
                </span>
              </button>
              <button
                type="button"
                onClick={() => setSection("priority")}
                className="rounded-lg bg-muted p-2.5 text-left transition-colors hover:bg-accent"
                title="Skills short of their target-role level"
              >
                <span className="block text-lg font-bold tabular-nums leading-none text-foreground">
                  {skillsWithGaps}
                </span>
                <span className="mt-1 block text-[10px] font-medium leading-tight text-muted-foreground">
                  skills with gaps
                </span>
              </button>
            </div>
          </div>

          <div className="p-3">
            <Button
              size="sm"
              variant="outline"
              className="w-full"
              onClick={handleExportCsv}
              disabled={!data}
            >
              <Icon name="save" size={12} /> Export CSV
            </Button>
          </div>
        </aside>
        <div className="min-w-0 flex-1 relative overflow-y-auto bg-muted px-4 py-5 pb-10 md:px-8 lg:px-12">
          {show("demand") && !(d.gap_demand || []).length && (
            <p className="mb-4 text-sm text-muted-foreground">
              No target-role shortfalls to display. Employees need recorded
              skills and an active target role to be included.
            </p>
          )}
          {isFromCache && (
            <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-primary/20 bg-primary/10 px-4 py-3">
              <span className="flex items-center gap-2 text-sm font-medium">
                <span
                  className="h-2 w-2 shrink-0 animate-pulse rounded-full bg-primary"
                  aria-hidden="true"
                />
                Viewing cached analytics from {formatCachedAt(cachedAt)}, so
                data may be stale.
              </span>
              <span className="flex items-center gap-2">
                <Button
                  size="sm"
                  variant="outline"
                  onClick={handleClearCache}
                  disabled={recomputing}
                >
                  Clear cache
                </Button>
                <Button
                  size="sm"
                  onClick={handleRecompute}
                  disabled={recomputing}
                >
                  {recomputing ? (
                    <span className="flex items-center gap-1.5">
                      <span className="h-2 w-2 animate-pulse rounded-full bg-primary-foreground" />{" "}
                      Recomputing…
                    </span>
                  ) : (
                    "Recompute"
                  )}
                </Button>
              </span>
            </div>
          )}
          {recomputing && !isFromCache && (
            <div className="mb-4">
              <LoadingState message="Recomputing workforce analytics…" />
            </div>
          )}
          {show("overview") && (
            <>
              <SectionHeader
                title="Workforce overview"
                help={
                  <p>
                    Company totals across all employees. Aspect-derived skills
                    count like recorded ones. Gap-points = total missing levels.
                  </p>
                }
              />
              <div className="mb-5 grid w-full grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-6">
                <StatCard value={o.employee_count} label="Employees" />
                <StatCard value={o.role_count} label="Active roles" />
                <StatCard value={o.total_skills} label="Skills in graph" />
                <StatCard
                  value={o.avg_skills_per_employee}
                  label="Avg skills / employee"
                  decimals={1}
                />
                <StatCard
                  value={o.median_skills_per_employee}
                  label="Median skills / employee"
                  decimals={1}
                />
                <StatCard
                  value={o.avg_skill_level}
                  label="Avg skill level"
                  decimals={2}
                />
                <StatCard
                  value={o.skills_with_demand}
                  label="Skills with role demand"
                />
                <StatCard
                  value={o.skills_with_gaps}
                  label="Skills with target-role gaps"
                  accent
                />
                <StatCard
                  value={o.total_training_demand}
                  label="Target-role gaps (level-points)"
                  accent
                />
                <StatCard
                  value={o.individual_gap_instances}
                  label="Target-role skill shortfalls"
                  accent
                />
                <StatCard
                  value={o.employees_without_skills}
                  label="Employees without skills"
                />
                <StatCard
                  value={o.expert_level_share}
                  label="Advanced / Expert levels (L4-5)"
                  decimals={1}
                  suffix="%"
                />
              </div>

              <div className="mb-5 grid gap-3 lg:grid-cols-3">
                <Card className="p-4">
                  <div className={`mb-2 ${LABEL_CLASS}`}>Expertise depth</div>
                  <DepthDonut
                    depth={
                      d.expertise_depth || {
                        novice: 0,
                        independent: 0,
                        expert: 0,
                        total: 0,
                      }
                    }
                  />
                  <div className="mt-2 text-xs font-medium text-muted-foreground">
                    {o.novice_level_share}% novice · {o.expert_level_share}%
                    advanced / expert
                  </div>
                </Card>
                <Card className="p-4">
                  <div className={`mb-2 ${LABEL_CLASS}`}>
                    Workforce composition
                  </div>
                  <CompositionChart rows={d.workforce_composition || []} />
                </Card>
                {sourceTotal > 0 && (
                  <Card className="p-4">
                    <div className={`mb-2 ${LABEL_CLASS}`}>Skill sources</div>
                    <StackedBar
                      segments={[
                        {
                          label: "Resume parsed",
                          value: d.source_breakdown.resume || 0,
                        },
                        {
                          label: "Self-assessed",
                          value: d.source_breakdown.self_assessed || 0,
                        },
                        {
                          label: "Auto-cascade",
                          value: d.source_breakdown.cascade || 0,
                        },
                        {
                          label: "Aspect-derived",
                          value: d.source_breakdown.derived || 0,
                        },
                        {
                          label: "Other",
                          value: d.source_breakdown.other || 0,
                        },
                      ].filter((segment) => segment.value > 0)}
                    />
                  </Card>
                )}
              </div>
            </>
          )}

          {show("readiness") && (
            <>
              <SectionHeader
                title="Role readiness pipeline"
                help={
                  <p>
                    Requirements each employee still misses per role: Ready (0),
                    Close (1–2), Gap (3–5), Far (6+).
                  </p>
                }
              />
              <Card className="mb-5 p-4">
                <div
                  className={`mb-2.5 flex flex-wrap items-center gap-x-4 gap-y-1.5 ${LABEL_CLASS}`}
                >
                  {[
                    ["Ready", "ready"],
                    ["1-2 away", "close"],
                    ["3-5 away", "gap"],
                    ["6+ away", "far"],
                  ].map(([label, tone]) => (
                    <span key={label} className="flex items-center gap-1.5">
                      <i
                        className="inline-block size-2.5 rounded-[2px]"
                        style={{
                          background: `var(--${tone === "ready" ? "chart-2" : tone === "close" ? "chart-4" : tone === "gap" ? "chart-1" : "muted-foreground"})`,
                        }}
                      />
                      {label}
                    </span>
                  ))}
                </div>
                <div className="grid gap-2.5 lg:grid-cols-2">
                  <PagedList
                    items={d.role_pipeline || []}
                    searchKeys={(r) => r.name}
                    initialQuery={spotlightRoleName}
                    renderItem={(r) => (
                      <div
                        className="rounded-lg bg-muted p-2.5"
                        key={r.role_id}
                      >
                        <div className="mb-2 flex flex-wrap items-center justify-between gap-x-2.5 gap-y-1">
                          <span className={NAME_CLASS} title={r.name}>
                            {r.name}
                          </span>
                          <span className={LABEL_CLASS}>
                            {r.ready}/{r.total} ready · {r.gap_points}{" "}
                            gap-points · {r.employees_with_gaps} with gaps
                          </span>
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() =>
                              onOpenGraph(
                                coverageSpec(
                                  "Role readiness: ",
                                  r,
                                  r.total,
                                  ramps,
                                ),
                              )
                            }
                          >
                            View in skill graph
                          </Button>
                        </div>
                        <MiniStackedBar
                          segments={[
                            { label: "Ready", value: r.ready },
                            { label: "1-2 away", value: r.close },
                            { label: "3-5 away", value: r.gap },
                            { label: "6+ away", value: r.far },
                          ]}
                        />
                        <div className={`mt-2 ${LABEL_CLASS}`}>
                          Closest: {r.min_missing} · {r.employees_with_gaps}{" "}
                          with gaps
                        </div>
                      </div>
                    )}
                  />
                </div>
              </Card>
            </>
          )}

          {show("mobility") && (d.internal_mobility || []).length > 0 && (
            <>
              <SectionHeader
                title="Internal mobility"
                help={
                  <p>
                    Who targets each role, and how many requirements they miss
                    on average.
                  </p>
                }
              />
              <Card className="mb-5 p-4">
                <div className="grid gap-2.5 lg:grid-cols-2">
                  <PagedList
                    items={d.internal_mobility}
                    searchKeys={(item) => item.name}
                    renderItem={(item) => (
                      <MobilityRow
                        key={item.role_id}
                        item={item}
                        onOpenGraph={onOpenGraph}
                        ramps={ramps}
                      />
                    )}
                  />
                </div>
              </Card>
            </>
          )}

          {show("categories") && (
            <>
              <SectionHeader
                title="Category coverage"
                help={
                  <p>
                    Average level and share of holders per category, over
                    role-demanded skills only. Bigger dots = more demanded
                    skills.
                  </p>
                }
              />
              <Card className="mb-5 p-4">
                <ScatterChart
                  numbered
                  numberColor={numberColor}
                  highlight="top-right"
                  xLabel="Average level"
                  yLabel="Coverage %"
                  points={(d.category_coverage || []).map((category) => ({
                    label: category.category,
                    x: category.avg_level,
                    y: category.coverage,
                    size: category.demanded,
                  }))}
                />
                <div className="mt-2 text-xs text-muted-foreground">
                  Each dot is a category, sized by demanded skills. Dot number
                  matches the list below. Shaded corner = deep and widely held
                  (desirable).
                </div>
                <PagedList
                  items={(d.category_coverage || []).map((category, num) => ({
                    ...category,
                    num: num + 1,
                  }))}
                  searchKeys={(category) => category.category}
                  renderItem={(category) => (
                    <div
                      className="mt-2 grid grid-cols-[minmax(120px,180px)_1fr_auto] items-center gap-2.5 py-2"
                      key={category.category}
                    >
                      <span className={`${NAME_CLASS} flex items-center gap-1`}>
                        <span className="font-bold text-primary">
                          {category.num}.
                        </span>
                        <span className="truncate" title={category.category}>
                          {category.category}
                        </span>
                      </span>
                      <span className={LABEL_CLASS}>
                        {category.demanded}/{category.skills} demanded ·{" "}
                        {category.coverage.toFixed(0)}% coverage · avg L
                        {category.avg_level.toFixed(1)}
                      </span>
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => {
                          const levels = {};
                          const colors = {};
                          const values = {};
                          (category.skills_keys || []).forEach((skillKey) => {
                            if (
                              category.covered &&
                              skillKey in category.covered
                            ) {
                              const ratio = o.employee_count
                                ? category.covered[skillKey] / o.employee_count
                                : 0;
                              colors[skillKey] = rampAt(ramps.cov, ratio);
                              values[skillKey] =
                                `${category.covered[skillKey]}/${o.employee_count} hold`;
                            } else {
                              levels[skillKey] = "lnd-cat-member";
                            }
                          });
                          onOpenGraph({
                            title: `Category: ${category.category}`,
                            subtitle:
                              "Node fill = share of employees holding each role-demanded skill",
                            levels,
                            colors,
                            values,
                            gradient: [
                              [ramps.cov[0], "Nobody meets it"],
                              [ramps.cov[2], "About half"],
                              [ramps.cov[4], "Fully met"],
                            ],
                            legend: [["lnd-cat-member", "No role demand"]],
                            dimOthers: true,
                            highlight: new Set(category.skills_keys || []),
                          });
                        }}
                      >
                        <Icon name="graph" size={11} /> View graph
                      </Button>
                    </div>
                  )}
                />
              </Card>
            </>
          )}

          {show("demand") && (d.gap_demand || []).length > 0 && (
            <>
              <SectionHeader
                title="Target-role training needs"
                help={
                  <p>
                    Missing levels per skill, counted on each employee's
                    best-fit path to their target role.
                  </p>
                }
                onView={() =>
                  onOpenGraph({
                    title: "Target-role training needs",
                    subtitle:
                      "Gap-points per skill (deeper = biggest shortfall)",
                    colors: rampColors(
                      d.gap_demand,
                      (g) => g.gap_points,
                      ramps.oxide,
                    ),
                    values: Object.fromEntries(
                      d.gap_demand.map((g) => [g.skill, `${g.gap_points} pts`]),
                    ),
                    gradient: [
                      [ramps.oxide[0], "Low"],
                      [ramps.oxide[2], "High"],
                      [ramps.oxide[3], "Highest shortfall"],
                    ],
                    dimOthers: true,
                  })
                }
              />
              <Card className="mb-5 p-4">
                <DotPlot
                  items={(d.gap_demand || []).map((item) => ({
                    label: item.label,
                    value: item.gap_points,
                  }))}
                  valueLabel={(item) => `${item.value} pts`}
                  max={gapDemandMax}
                />
              </Card>
            </>
          )}

          {show("demand") && (d.role_demand_matrix || []).length > 0 && (
            <>
              <SectionHeader
                title="Role demand matrix"
                help={
                  <p>
                    Required level per role and skill. Roles column = how many
                    roles demand it.
                  </p>
                }
                onView={() =>
                  onOpenGraph({
                    title: "Role demand",
                    subtitle:
                      "How many roles require each skill (deeper = more demanded)",
                    colors: rampColors(
                      d.role_demand_matrix,
                      (r) => r.demand,
                      ramps.green,
                    ),
                    values: Object.fromEntries(
                      d.role_demand_matrix.map((r) => [
                        r.skill,
                        `${r.demand} role${r.demand === 1 ? "" : "s"}`,
                      ]),
                    ),
                    gradient: [
                      [ramps.green[0], "1 role"],
                      [ramps.green[2], "5+ roles"],
                    ],
                    dimOthers: true,
                  })
                }
              />
              <Card className="mb-5 p-4">
                <PagedList
                  items={d.role_demand_matrix}
                  searchKeys={(row) => row.label}
                  renderSlice={(shown) => <DemandMatrix rows={shown} />}
                />
              </Card>
            </>
          )}

          {show("leverage") && (
            <>
              <SectionHeader
                title="Foundational skill reach"
                help={
                  <p>
                    Skills that unlock the most downstream learning, weighted by
                    role demand. Higher = train here first.
                  </p>
                }
                onView={() =>
                  onOpenGraph({
                    title: "High-leverage skills",
                    subtitle:
                      "Ripple effect (deeper = highest unlock potential)",
                    colors: rampColors(
                      d.high_leverage || [],
                      (s) => s.score,
                      ramps.coral,
                    ),
                    values: Object.fromEntries(
                      (d.high_leverage || []).map((s) => [
                        s.skill,
                        `unlocks ${s.unlock_score}`,
                      ]),
                    ),
                    gradient: [
                      [ramps.coral[0], "Low"],
                      [ramps.coral[1], "High"],
                      [ramps.coral[2], "Highest ripple"],
                    ],
                    dimOthers: true,
                  })
                }
              />
              <Card className="mb-5 p-4">
                <ScatterChart
                  numbered
                  numberColor={numberColor}
                  highlight="top-right"
                  xLabel="Role demand"
                  yLabel="Unlocks"
                  points={(d.high_leverage || []).slice(0, 12).map((skill) => ({
                    label: skill.label,
                    x: skill.demand,
                    y: skill.unlock_score,
                    size: skill.score,
                  }))}
                />
                <ol className="mt-2.5 grid gap-x-2.5 sm:grid-cols-3">
                  {(d.high_leverage || []).slice(0, 12).map((skill, i) => (
                    <li
                      key={skill.skill}
                      className="grid grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-1 border-b py-1 text-xs"
                    >
                      <span className="mr-1 font-bold text-primary">
                        {i + 1}.
                      </span>
                      <span className="truncate" title={skill.label}>
                        {skill.label}
                      </span>
                      <strong className="whitespace-nowrap text-xs font-medium text-muted-foreground">
                        Unlocks {skill.unlock_score} · {skill.demand} role
                        {skill.demand === 1 ? "" : "s"}
                      </strong>
                    </li>
                  ))}
                </ol>
                <div className="mt-2 text-xs text-muted-foreground">
                  Dot number matches the key below.
                </div>
              </Card>
            </>
          )}

          {show("priority") && (
            <>
              <SectionHeader
                title="Training priority index"
                help={
                  <p>
                    What to train first: demanded by many roles, missed by many
                    people, with big gaps.
                  </p>
                }
                onView={() =>
                  onOpenGraph({
                    title: "Training priority",
                    subtitle: "Urgency (red = most urgent)",
                    colors: rampColors(
                      d.training_priority || [],
                      (s) => s.priority,
                      ramps.red,
                    ),
                    values: Object.fromEntries(
                      (d.training_priority || []).map((s) => [
                        s.skill,
                        `${s.short_count} short · prio ${s.priority.toFixed(1)}`,
                      ]),
                    ),
                    gradient: [
                      [ramps.red[0], "Low"],
                      [ramps.red[2], "High"],
                      [ramps.red[3], "Most urgent"],
                    ],
                    dimOthers: true,
                  })
                }
              />
              <Card className="mb-5 p-4">
                <DotPlot
                  items={(d.training_priority || []).map((item) => ({
                    label: item.label,
                    value: item.priority,
                  }))}
                  valueLabel={(item) => item.value.toFixed(1)}
                  max={priorityMax}
                />
                <div className="mt-2 text-xs text-muted-foreground">
                  Longer bar = train sooner.
                </div>
              </Card>
            </>
          )}

          {show("risk") && (
            <>
              <SectionHeader
                title="Skill coverage risk"
                help={
                  <p>
                    Demanded skills with at most one qualified holder. Critical
                    = nobody meets the required level.
                  </p>
                }
                onView={() => {
                  const rows = d.bus_factor || [];
                  onOpenGraph({
                    title: "Coverage risk",
                    subtitle:
                      "Red = none meet benchmark; amber = one meets benchmark",
                    levels: Object.fromEntries(
                      rows.map((item) => [
                        item.skill,
                        item.risk === "critical"
                          ? "lnd-risk-critical"
                          : "lnd-risk-high",
                      ]),
                    ),
                    values: Object.fromEntries(
                      rows.map((item) => [
                        item.skill,
                        `${item.holders} holder${item.holders === 1 ? "" : "s"}`,
                      ]),
                    ),
                    legend: [
                      ["lnd-risk-critical", "Critical"],
                      ["lnd-risk-high", "High"],
                    ],
                    dimOthers: true,
                  });
                }}
              />
              <Card className="mb-2 p-4 gap-2">
                <PagedList
                  items={d.bus_factor || []}
                  searchKeys={(item) => item.label}
                  empty={
                    <div className="text-xs text-muted-foreground">
                      No critical or high coverage risks detected.
                    </div>
                  }
                  renderItem={(item) => (
                    <div
                      className="flex items-center gap-3 border-b py-2"
                      key={item.skill}
                    >
                      <span
                        className={`inline-flex shrink-0 items-center gap-1 rounded-[4px] px-1.5 py-0.5 text-xs font-semibold text-white ${
                          item.risk === "critical"
                            ? "bg-destructive"
                            : "bg-chart-4"
                        }`}
                      >
                        <i className="inline-block size-1.5 rounded-full bg-white" />
                        {item.risk}
                      </span>
                      <span
                        className={`min-w-0 flex-1 ${NAME_CLASS}`}
                        title={item.label}
                      >
                        {item.label}
                      </span>
                      <span className={`shrink-0 ${LABEL_CLASS}`}>
                        {item.holders} meet benchmark · {item.recorded_holders}{" "}
                        have recorded skills · required L{item.max_req} ·{" "}
                        {item.demand} role
                        {item.demand === 1 ? "" : "s"}
                      </span>
                    </div>
                  )}
                />
              </Card>

              {(d.shallow_coverage || []).length > 0 && (
                <>
                  <SectionHeader
                    title="Shallow coverage"
                    help={
                      <p>
                        Widely held but rarely deep: under half the holders
                        reach the required level.
                      </p>
                    }
                    onView={() =>
                      onOpenGraph({
                        title: "Shallow coverage",
                        subtitle:
                          "Fewer holders reach the required depth = deeper fill",
                        colors: rampColors(
                          d.shallow_coverage,
                          (s) => Math.max(50 - s.qualified_pct, 1),
                          ramps.steel,
                        ),
                        values: Object.fromEntries(
                          d.shallow_coverage.map((s) => [
                            s.skill,
                            `${Number(s.qualified_pct).toFixed(1)}% at L${s.max_req}`,
                          ]),
                        ),
                        gradient: [
                          [ramps.steel[0], "Mild"],
                          [ramps.steel[2], "Shallow"],
                          [ramps.steel[3], "Very shallow"],
                        ],
                        dimOthers: true,
                      })
                    }
                  />
                  <Card className="mb-5 p-4">
                    <DotPlot
                      items={(d.shallow_coverage || [])
                        .slice()
                        .sort((a, b) => b.qualified_pct - a.qualified_pct)
                        .map((item) => ({
                          label: item.label,
                          value: item.qualified_pct,
                        }))}
                      valueLabel={(item) => `${Number(item.value).toFixed(1)}%`}
                      max={100}
                    />
                    <div className="mt-2 text-xs text-muted-foreground">
                      Shorter bar = shallower coverage.
                    </div>
                  </Card>
                </>
              )}
            </>
          )}

          {show("distribution") && (
            <>
              <SectionHeader
                title="Skill level distribution"
                help={
                  <p>
                    Holders per level for the most-demanded skills (L0 = in the
                    graph, never recorded).
                  </p>
                }
              />
              <Card className="mb-5 p-4">
                <SmallMultiplesLine
                  items={(d.distribution || []).map((item) => ({
                    label: item.label,
                    values: item.counts,
                  }))}
                  xLabels={["L0", "L5"]}
                />
              </Card>

              <SectionHeader
                title="Workforce level histogram"
                help={
                  <p>
                    All recorded levels pooled. Derived levels round to the
                    nearest whole level.
                  </p>
                }
              />
              <Card className="mb-5 p-4">
                <AreaLineChart
                  xLabel="Recorded level"
                  points={(d.level_histogram?.counts || []).map(
                    (count, level) => ({
                      label: `L${level}`,
                      value: count,
                    }),
                  )}
                />
                <div className="mt-2 text-xs text-muted-foreground">
                  {d.level_histogram?.employees_without_skills} employee
                  {d.level_histogram?.employees_without_skills === 1
                    ? " has"
                    : "s have"}{" "}
                  no recorded skills yet.
                </div>
              </Card>
            </>
          )}

          {show("strengths") && (
            <>
              <SectionHeader
                title="Strongest skills in the company"
                help={
                  <p>
                    Most-held skills and their average holder level. Top-right =
                    wide and deep.
                  </p>
                }
                onView={() =>
                  onOpenGraph({
                    title: "Strongest skills",
                    subtitle: "Average proficiency (deeper = higher level)",
                    colors: Object.fromEntries(
                      (d.top_held || []).map((s) => [
                        s.skill,
                        rampAt(ramps.coral, s.avg_level / 5),
                      ]),
                    ),
                    values: Object.fromEntries(
                      (d.top_held || []).map((s) => [
                        s.skill,
                        `avg L${s.avg_level.toFixed(1)} · ${s.holders} hold`,
                      ]),
                    ),
                    gradient: [
                      [ramps.coral[0], "L1"],
                      [ramps.coral[2], "L5"],
                    ],
                    dimOthers: true,
                  })
                }
              />
              <Card className="mb-5 p-4">
                <ScatterChart
                  numbered
                  numberColor={numberColor}
                  highlight="top-right"
                  xLabel="Average level"
                  yLabel="Holders"
                  points={(d.top_held || []).slice(0, 12).map((skill) => ({
                    label: skill.label,
                    x: skill.avg_level,
                    y: skill.holders,
                    size: skill.holders,
                  }))}
                />
                <ol className="mt-2.5 grid gap-x-2.5 sm:grid-cols-3">
                  {(d.top_held || []).slice(0, 12).map((skill, i) => (
                    <li
                      key={skill.skill}
                      className="grid grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-1 border-b py-1 text-xs"
                    >
                      <span className="mr-1 font-bold text-primary">
                        {i + 1}.
                      </span>
                      <span className="truncate" title={skill.label}>
                        {skill.label}
                      </span>
                      <strong className="whitespace-nowrap text-xs font-medium text-muted-foreground">
                        {skill.holders} holders · avg L
                        {skill.avg_level.toFixed(1)}
                      </strong>
                    </li>
                  ))}
                </ol>
                <div className="mt-2 text-xs text-muted-foreground">
                  Dot number matches the key. Top-right = wide and deep.
                </div>
              </Card>
            </>
          )}
        </div>
      </div>
    </main>
  );
}
