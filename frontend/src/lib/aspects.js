/* Aspect derivation, client mirror of backend skill_analysis/aspects.py.
   Parent skills WITH aspects have DERIVED float levels:
     derived(parent) = sum(weight_i * effective(aspect_i)), weights sum to 1.
   Leaf aspects resolve contextually:
     contextual(parent, aspect) if set, else global aspect level (migration).
   Mid-level aspects recurse in the SAME root-parent context so Python's
   subtree never leaks into Go's.
*/

export const MAX_LEVEL = 5;

export const clampLevel = (value) => {
  const n = Number(value);
  if (!Number.isFinite(n)) return 0;
  return Math.max(0, Math.min(MAX_LEVEL, Math.round(n * 100) / 100));
};

export const formatLevel = (value) => {
  const n = clampLevel(value);
  return Number.isInteger(n) ? `L${n}` : `L${n.toFixed(1)}`;
};

export function aspectsByParent(aspects = []) {
  const map = {};
  (aspects || []).forEach((entry) => {
    if (!entry?.parent || !entry?.aspect) return;
    if (!map[entry.parent]) map[entry.parent] = [];
    map[entry.parent].push({
      parent: entry.parent,
      aspect: entry.aspect,
      weight: Number(entry.weight) || 0,
    });
  });
  return map;
}

export function effectiveAspectLevel(
  aspect,
  rootParent,
  globalLevels = {},
  contextual = {},
  grouped = {},
  visited = new Set(),
) {
  if (visited.has(aspect)) return 0;
  const nextVisited = new Set(visited);
  nextVisited.add(aspect);

  const sub = grouped[aspect];
  if (sub?.length) {
    let total = 0;
    sub.forEach((entry) => {
      total += Number(entry.weight || 0) * effectiveAspectLevel(
        entry.aspect, rootParent, globalLevels, contextual, grouped, nextVisited,
      );
    });
    return clampLevel(total);
  }
  if (!rootParent) return clampLevel(globalLevels[aspect] || 0);
  const key = `${rootParent}::${aspect}`;
  if (key in contextual) return clampLevel(contextual[key]);
  return clampLevel(globalLevels[aspect] || 0);
}

export function computeDerivedLevels(globalLevels = {}, contextual = {}, grouped = {}) {
  const derived = {};
  Object.entries(grouped).forEach(([parent, entries]) => {
    let total = 0;
    entries.forEach((entry) => {
      total += Number(entry.weight || 0) * effectiveAspectLevel(
        entry.aspect, parent, globalLevels, contextual, grouped, new Set(),
      );
    });
    // Omit zero derivations: absent = 0 (DB convention), so fresh
    // employees show no skills instead of a wall of "L0 derived".
    const level = clampLevel(total);
    if (level > 0) derived[parent] = level;
  });
  return derived;
}

export function mergeEffectiveLevels(globalLevels = {}, contextual = {}, grouped = {}) {
  return { ...globalLevels, ...computeDerivedLevels(globalLevels, contextual, grouped) };
}

/* Breakdown for one parent's radar: every aspect with its effective level,
   weight, and whether it drills down further. */
export function parentBreakdown(parent, globalLevels = {}, contextual = {}, grouped = {}, labelById = {}) {
  return (grouped[parent] || []).map((entry) => ({
    ...entry,
    label: labelById[entry.aspect] || entry.aspect,
    level: effectiveAspectLevel(
      entry.aspect, parent, globalLevels, contextual, grouped, new Set(),
    ),
    hasAspects: Boolean(grouped[entry.aspect]?.length),
  }));
}

export function sharedAspectWarnings(grouped = {}) {
  const parentsByAspect = {};
  Object.entries(grouped).forEach(([parent, entries]) => {
    entries.forEach((entry) => {
      if (!parentsByAspect[entry.aspect]) parentsByAspect[entry.aspect] = new Set();
      parentsByAspect[entry.aspect].add(parent);
    });
  });
  const out = {};
  Object.entries(parentsByAspect).forEach(([aspect, parents]) => {
    if (parents.size > 1) out[aspect] = [...parents].sort();
  });
  return out;
}

export const contextualKey = (parent, aspect) => `${parent}::${aspect}`;

/* Validate a parent's aspect list before POST /aspects/define. Returns an
   error string or "" when valid. */
export function validateAspectList(entries = []) {
  if (!entries.length) return "Add at least one aspect.";
  const seen = new Set();
  let total = 0;
  for (const entry of entries) {
    if (!entry.aspect) return "Every aspect needs a skill.";
    if (seen.has(entry.aspect)) return `Duplicate aspect: ${entry.aspect}.`;
    seen.add(entry.aspect);
    const w = Number(entry.weight);
    if (!Number.isFinite(w) || w <= 0 || w > 1) {
      return `Weight for ${entry.aspect} must be in (0, 1].`;
    }
    total += w;
  }
  if (Math.abs(total - 1) > 1e-4) {
    return `Weights sum to ${total.toFixed(3)}, they must sum to 1.`;
  }
  return "";
}
