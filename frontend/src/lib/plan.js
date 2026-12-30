/* Helpers over the target-role plan (buildRoadmap output + role-plans API).
   Pure functions so the checklist UI stays dumb and testable. */

import { buildRoadmap } from "./roadmap.js";

/* Per-role summary for the Roles browser: the best plan (plans arrive
   sorted "fewest to learn") plus readiness of its cascaded requirement
   set against the employee's saved levels. */
export function summarizeRole(plans, graphData, levels = {}) {
  const best = plans?.[0] || null;
  if (!best || !graphData) return null;
  const roadmap = buildRoadmap(graphData, best.requirements || [], levels);
  return {
    best,
    met: roadmap.nodes.filter((node) => node.met).length,
    total: roadmap.nodes.length,
    missingCount: best.missing_count || 0,
    ready: Boolean(best.ready),
  };
}

/* Group cascaded requirement rows (buildRoadmap nodes) into the four
   checklist buckets. Locked rows are annotated with the unmet prerequisite
   closest to being met ("needs Git at level 2, you have 1"). */
export function groupRequirements(rows, graphData, levels = {}) {
  const groups = { met: [], inProgress: [], ready: [], locked: [] };
  const byTierThenLabel = (a, b) =>
    (a.tier || 0) - (b.tier || 0) || String(a.label).localeCompare(String(b.label));

  for (const row of rows) {
    if (row.met) {
      groups.met.push(row);
      continue;
    }
    if ((row.current || 0) > 0) {
      groups.inProgress.push(row);
      continue;
    }
    if (row.unlocked) {
      groups.ready.push(row);
      continue;
    }

    const blockers = graphData.links
      .filter(
        (l) =>
          l.kind === "requires" &&
          l.target === row.id &&
          (levels[l.source] || 0) < (Number(l.required_level) || 1),
      )
      .map((l) => ({
        label: graphData.nodeById?.[l.source]?.label || l.source,
        required: Number(l.required_level) || 1,
        current: levels[l.source] || 0,
      }))
      .sort((a, b) => b.current - a.current);
    const blockedBy = blockers[0] || null;
    groups.locked.push({ ...row, blockedBy });
  }

  for (const key of Object.keys(groups)) groups[key].sort(byTierThenLabel);
  return groups;
}

/* The few actionable skills: unmet, prerequisites already met, closest to
   the required level first, then highest downstream unlock count. */
export function pickNextUp(rows, limit = 3) {
  return rows
    .filter((row) => !row.met && row.unlocked)
    .sort(
      (a, b) =>
        (a.required - a.current) - (b.required - b.current) ||
        (b.unlockScore || 0) - (a.unlockScore || 0) ||
        String(a.label).localeCompare(String(b.label)),
    )
    .slice(0, limit);
}

/* Find the plan matching the employee's {groupLabel: optionLabel} stack
   picks. Falls back to the best plan (plans arrive sorted "fewest to
   learn" from the API), so partial selections still show something. */
export function resolveSelectedPlan(plans, selection = {}) {
  if (!plans.length) return { plan: null, matched: false };
  const picked = Object.entries(selection).filter(([, option]) => option);
  if (picked.length) {
    const match = plans.find((plan) =>
      picked.every(([group, option]) => plan.stack_options?.[group] === option),
    );
    if (match) return { plan: match, matched: true };
  }
  return { plan: plans[0], matched: false };
}

/* Which option of each alternative group the best plan uses, used to tag
   "Suggested" on stack cards before the employee picks anything. */
export function suggestedOptions(plans) {
  const best = plans[0];
  return best ? { ...best.stack_options } : {};
}

/* One human-readable sentence describing what a resume parse produced.
   Kept out of ResumeUpload's JSX so the toast text stays testable and the
   component render readable. */
export function buildParseSummary(result) {
  if (!result) return "";
  const skills = result.skills_added ?? 0;
  let text = `Resume parsed: ${skills} skill${skills === 1 ? "" : "s"} added`;

  const details = result.profile_items_added || {};
  const profileCount = Object.values(details).reduce((a, b) => a + b, 0);
  if (profileCount > 0) {
    text += ` · ${profileCount} profile detail${profileCount === 1 ? "" : "s"} filled in`;
  }
  if (result.profile_warning) {
    text += `. ${result.profile_warning}`;
  }
  const unmatched = result.unmatched_labels || [];
  if (unmatched.length > 0) {
    text += ` ${unmatched.length} mentioned skill${unmatched.length === 1 ? "" : "s"} could not be matched to the graph and ${unmatched.length === 1 ? "was" : "were"} skipped.`;
  }
  return text;
}
