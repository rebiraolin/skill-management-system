import { useMemo } from "react";

import { motion } from "motion/react";
import HoverTip from "../common/HoverTip";
import { suggestedOptions } from "../../lib/plan";
import { buildRoadmap } from "../../lib/roadmap";

/* Compact stack chooser: each group is a row of option chips showing how
   many of the stack's skills you already meet. Hovering a chip reveals
   which skills are still missing AND the total learning cost of selecting
   that stack (its skills plus prerequisites, on top of the mandatory set). */
export default function StackPicker({
  role,
  plans,
  selection,
  levels,
  graphData,
  onSelect,
}) {
  // Memoized so the toLearnByOption memo below has stable dependencies.
  const groups = useMemo(() => role?.alternative_groups || [], [role]);
  const suggested = suggestedOptions(plans);

  const missingOf = (option) =>
    Object.entries(option.skills || {})
      .filter(([skillId, required]) => (levels[skillId] || 0) < required)
      .map(([skillId, required]) => ({
        label: graphData.nodeById[skillId]?.label || skillId,
        required,
      }));

  /* Total unmet skills (incl. prerequisites) if this stack were selected
     on top of the role's mandatory requirements. Memoized once per group. */
  const toLearnByOption = useMemo(() => {
    const counts = {};
    groups.forEach((group) =>
      group.options.forEach((option) => {
        const reqs = Object.entries(role.mandatory || {}).map(
          ([skill, lvl]) => ({ skill, required_level: lvl }),
        );
        Object.entries(option.skills || {}).forEach(([skill, lvl]) => {
          const existing = reqs.find((r) => r.skill === skill);
          if (existing) {
            existing.required_level = Math.max(existing.required_level, lvl);
          } else {
            reqs.push({ skill, required_level: lvl });
          }
        });
        const road = buildRoadmap(graphData, reqs, levels);
        counts[`${group.group_label}${option.label}`] = road.nodes.filter(
          (n) => !n.met,
        ).length;
      }),
    );
    return counts;
  }, [groups, role, graphData, levels]);

  if (!groups.length) return null;

  return (
    <div className="space-y-3">
      {groups.map((group) => {
        const groupValue = selection[group.group_label];
        const isCompare = Array.isArray(groupValue);

        return (
          <div key={group.group_label}>
            <div className="mb-1.5 flex items-center gap-2">
              <h3 className="text-sm font-semibold">{group.group_label}</h3>
              <span className="text-[11px] text-muted-foreground">
                {isCompare ? "pick any" : "pick one"}
              </span>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {group.options.map((option, optionIndex) => {
                const isSelected = isCompare
                  ? groupValue.includes(option.label)
                  : groupValue === option.label;
                const hasPicks = isCompare
                  ? groupValue.length > 0
                  : Boolean(groupValue);
                const isSuggested =
                  !hasPicks && suggested[group.group_label] === option.label;
                const entries = Object.entries(option.skills || {});
                const missing = missingOf(option);
                const total = entries.length;
                const met = total - missing.length;

                const chip = (
                  <motion.button
                    type="button"
                    onClick={() => onSelect(group.group_label, option.label)}
                    aria-pressed={isSelected}
                    initial={{ opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    whileTap={{ scale: 0.96 }}
                    transition={{
                      type: "spring",
                      stiffness: 420,
                      damping: 32,
                      delay: optionIndex * 0.05,
                    }}
                    className={`cursor-pointer rounded-lg border px-2.5 py-1.5 text-left text-sm font-medium transition-colors duration-200 ${
                      isSelected
                        ? "border-primary bg-primary/10 text-foreground"
                        : isSuggested
                          ? "border-primary/40 bg-muted/40 text-foreground"
                          : "border-border bg-card text-muted-foreground hover:border-foreground/40 hover:text-foreground"
                    }`}
                  >
                    {option.label}
                    <span
                      className={`ml-1.5 text-[11px] font-semibold tabular-nums ${
                        missing.length === 0 && total > 0
                          ? "text-chart-2"
                          : "opacity-70"
                      }`}
                    >
                      {met}/{total}
                    </span>
                  </motion.button>
                );

                const totalLearn =
                  toLearnByOption[`${group.group_label}${option.label}`];
                return (
                  <HoverTip
                    key={option.label}
                    label={
                      missing.length === 0
                        ? "All skills met"
                        : `Missing: ${missing
                            .map((m) => `${m.label} L${m.required}`)
                            .join(", ")} - ${totalLearn} total skills`
                    }
                  >
                    {chip}
                  </HoverTip>
                );
              })}
            </div>
          </div>
        );
      })}
    </div>
  );
}
