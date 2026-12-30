/* Flatten the L&D report (`GET /analysis/lnd` payload) into CSV rows.

   Section titles match the dashboard's SectionHeader text so a reader can
   map a spreadsheet row back to the screen it came from. Empty tables are
   skipped - a section nobody has data for is noise in a spreadsheet.

   Returns an array of arrays ready for toCsv()/downloadCsv(). */

const OVERVIEW_LABELS = {
  employee_count: "Employees",
  role_count: "Active roles",
  total_skills: "Skills in catalogue",
  avg_skills_per_employee: "Avg skills per employee",
  median_skills_per_employee: "Median skills per employee",
  avg_skill_level: "Avg recorded level",
  employees_without_skills: "Employees without skills",
  skills_with_demand: "Skills with demand",
  skills_with_gaps: "Skills with gaps",
  total_training_demand: "Total training demand (gap points)",
  individual_gap_instances: "Individual gap instances",
  novice_level_share: "Levels 1-2 share (%)",
  expert_level_share: "Levels 4-5 share (%)",
};

function addTable(rows, title, headers, body) {
  if (!body.length) return;
  if (rows.length) rows.push([]);
  rows.push([title], headers, ...body);
}

const scalar = (value) => (value === null || value === undefined ? "" : value);

export function lndReportRows(report = {}) {
  const rows = [];
  const overview = report.overview || {};

  rows.push(
    ["L&D workforce report"],
    ["Generated", new Date().toISOString()],
    ["Employees", scalar(overview.employee_count)],
    ["Active roles", scalar(overview.role_count)],
    [],
    ["Workforce overview"],
    ["Metric", "Value"],
    ...Object.keys(OVERVIEW_LABELS).map((key) => [
      OVERVIEW_LABELS[key],
      scalar(overview[key]),
    ]),
  );

  const depth = report.expertise_depth;
  if (depth) {
    addTable(
      rows,
      "Expertise depth",
      ["Tier", "Employees"],
      [
        ["Novice", depth.novice],
        ["Independent", depth.independent],
        ["Expert", depth.expert],
        ["Total", depth.total],
      ],
    );
  }

  const sources = report.source_breakdown;
  if (sources) {
    addTable(
      rows,
      "Where levels came from",
      ["Source", "Levels recorded"],
      Object.entries(sources).map(([key, value]) => [key, value]),
    );
  }

  addTable(
    rows,
    "Workforce composition",
    ["Level band", "Employees"],
    (report.workforce_composition || []).map((row) => [
      row.label,
      row.count,
    ]),
  );

  addTable(
    rows,
    "Role readiness pipeline",
    [
      "Role",
      "Ready",
      "Close",
      "Gap",
      "Far",
      "Total",
      "Min missing",
      "Gap points",
      "Employees with gaps",
    ],
    (report.role_pipeline || []).map((row) => [
      row.name,
      row.ready,
      row.close,
      row.gap,
      row.far,
      row.total,
      row.min_missing,
      row.gap_points,
      row.employees_with_gaps,
    ]),
  );

  addTable(
    rows,
    "Internal mobility",
    ["Role", "Employees targeting it", "Ready", "Close", "Avg skills missing"],
    (report.internal_mobility || []).map((row) => [
      row.name,
      row.count,
      row.ready,
      row.close,
      row.avg_missing,
    ]),
  );

  addTable(
    rows,
    "Category coverage",
    [
      "Category",
      "Skills",
      "Demanded",
      "Avg level",
      "Coverage (%)",
      "Employees holding any",
      "Gap points",
    ],
    (report.category_coverage || []).map((row) => [
      row.category,
      row.skills,
      row.demanded,
      row.avg_level,
      row.coverage,
      row.employees_with_any,
      row.gap_points,
    ]),
  );

  addTable(
    rows,
    "Target-role training needs",
    ["Skill", "Demand", "Employees short", "Gap points"],
    (report.gap_demand || []).map((row) => [
      row.label,
      row.demand,
      row.short_count,
      row.gap_points,
    ]),
  );

  addTable(
    rows,
    "Role demand matrix",
    ["Skill", "Demand", "Roles requiring it"],
    (report.role_demand_matrix || []).map((row) => [
      row.label,
      row.demand,
      (row.requirements || [])
        .map((req) => `${req.role_name} (L${req.required_level})`)
        .join("; "),
    ]),
  );

  addTable(
    rows,
    "Foundational skill reach",
    ["Skill", "Unlock score", "Demand", "Score"],
    (report.high_leverage || []).map((row) => [
      row.label,
      row.unlock_score,
      row.demand,
      row.score,
    ]),
  );

  addTable(
    rows,
    "Training priority index",
    ["Skill", "Demand", "Employees short", "Avg gap", "Priority"],
    (report.training_priority || []).map((row) => [
      row.label,
      row.demand,
      row.short_count,
      row.avg_gap,
      row.priority,
    ]),
  );

  addTable(
    rows,
    "Skill coverage risk",
    ["Skill", "Holders", "Demand", "Max required", "Risk", "Recorded holders"],
    (report.bus_factor || []).map((row) => [
      row.label,
      row.holders,
      row.demand,
      row.max_req,
      row.risk,
      row.recorded_holders,
    ]),
  );

  addTable(
    rows,
    "Shallow coverage",
    ["Skill", "Holders", "Qualified", "Max required", "Demand", "Qualified (%)"],
    (report.shallow_coverage || []).map((row) => [
      row.label,
      row.holders,
      row.qualified,
      row.max_req,
      row.demand,
      row.qualified_pct,
    ]),
  );

  addTable(
    rows,
    "Skill level distribution",
    ["Skill", "L0", "L1", "L2", "L3", "L4", "L5"],
    (report.distribution || []).map((row) => [row.label, ...(row.counts || [])]),
  );

  const histogram = report.level_histogram;
  if (histogram?.counts) {
    addTable(
      rows,
      "Workforce level histogram",
      ["Recorded level", "Employees"],
      histogram.counts.map((count, level) => [`L${level}`, count]),
    );
  }

  addTable(
    rows,
    "Strongest skills in the company",
    ["Skill", "Holders", "Avg level", "Demand"],
    (report.top_held || []).map((row) => [
      row.label,
      row.holders,
      row.avg_level,
      row.demand,
    ]),
  );

  return rows;
}

export default lndReportRows;
