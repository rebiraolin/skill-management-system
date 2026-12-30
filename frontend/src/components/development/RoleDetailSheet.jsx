import { useMemo, useState } from "react";
import { motion } from "motion/react";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
  SheetDescription,
  SheetFooter,
} from "@/components/ui/sheet";
import { Progress } from "@/components/ui/progress";
import LevelDots from "../common/LevelDots";
import HoverTip from "../common/HoverTip";
import SectionTitle from "../common/SectionTitle";
import CollapsibleSection from "./CollapsibleSection";
import Icon from "../common/Icon";
import { apiGetBlob } from "../../api/client";
import { pushToast } from "../common/toast";
import { resolveSelectedPlan } from "../../lib/plan";
import { buildRoadmap } from "../../lib/roadmap";

/* Compact role detail. One roadmap drives BOTH the readiness bar and the
   "Skills to learn" list, so the numbers always agree: the requirement set
   is mandatory + the union of every picked stack (opt-in multi-select), or
   the best backend plan when nothing is picked yet. */
export default function RoleDetailSheet({
  roleId,
  exiting = false,
  onClose,
  onBack,
  roles,
  rolePlansByRole,
  graphData,
  levels,
  currentTargetId,
  onSetTarget,
  onOpenSkill,
  settingTarget,
  session,
  /* Stack picks live in the page, not here: this sheet unmounts on close,
     so local state would throw the picks away. The page also owns them so
     "Set as my target" can apply them to the plan. */
  picksByRole = {},
  multiSelect = false,
  onPick,
  onToggleMulti,
}) {
  const [jdLoading, setJdLoading] = useState(false);

  const role = roles.find((r) => r.id === roleId) || null;
  const jdDocId = role?.jd_document_id || null;
  const nodeById = graphData?.nodeById || {};
  const groups = useMemo(() => role?.alternative_groups || [], [role]);
  const picks = useMemo(
    () => (roleId ? picksByRole[roleId] || {} : {}),
    [roleId, picksByRole],
  );

  const planFallback = useMemo(() => {
    if (!role) return null;
    return resolveSelectedPlan(rolePlansByRole[role.id] || [], {}).plan;
  }, [role, rolePlansByRole]);

  const { requirements } = useMemo(() => {
    const pickedSomewhere = groups.some(
      (group) => (picks[group.group_label] || []).length > 0,
    );
    if (pickedSomewhere) {
      const merged = Object.entries(role.mandatory || {}).map(
        ([skill, lvl]) => ({ skill, required_level: lvl }),
      );
      groups.forEach((group) =>
        (picks[group.group_label] || []).forEach((label) => {
          const option = group.options.find((o) => o.label === label);
          if (!option) return;
          Object.entries(option.skills || {}).forEach(([skill, lvl]) => {
            const existing = merged.find((r) => r.skill === skill);
            if (existing) {
              existing.required_level = Math.max(existing.required_level, lvl);
            } else {
              merged.push({ skill, required_level: lvl });
            }
          });
        }),
      );
      const label =
        groups.flatMap((group) => picks[group.group_label] || []).join(" + ") ||
        "Selected stacks";
      return { requirements: merged, pathLabel: label };
    }
    return {
      requirements: planFallback?.requirements || [],
      pathLabel: planFallback?.label,
    };
  }, [groups, picks, role, planFallback]);

  const roadmap = useMemo(
    () =>
      graphData && requirements.length
        ? buildRoadmap(graphData, requirements, levels)
        : { nodes: [], links: [] },
    [graphData, requirements, levels],
  );

  /* Total unmet skills (incl. prerequisites) if a specific option were
     selected on top of the role's mandatory requirements. Same logic as
     StackPicker, but computed against the role's mandatory set. */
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

  const met = roadmap.nodes.filter((node) => node.met).length;
  const total = roadmap.nodes.length;
  const toLearn = roadmap.nodes
    .filter((node) => !node.met)
    .sort(
      (a, b) => (a.tier || 0) - (b.tier || 0) || a.label.localeCompare(b.label),
    );

  /* For each unmet skill, determine which picked option(s) caused it to
     appear (transitively via prerequisites). Mandatory-only skills get no
     cause label. */
  const causeBySkill = useMemo(() => {
    const closureOf = (skillLevels) => {
      const out = new Map(skillLevels);
      const queue = [...out.keys()];
      while (queue.length) {
        const cur = queue.shift();
        graphData.links
          .filter((l) => l.kind === "requires" && l.target === cur)
          .forEach((l) => {
            const lvl = Math.max(
              out.get(l.source) || 0,
              Number(l.required_level) || 1,
            );
            if (!out.has(l.source) || out.get(l.source) < lvl) {
              out.set(l.source, lvl);
              queue.push(l.source);
            }
          });
      }
      return out;
    };

    const mandatoryClosure = closureOf(
      new Map(Object.entries(role.mandatory || {}).map(([s, l]) => [s, l])),
    );

    const causes = {};
    groups.forEach((group) =>
      (picks[group.group_label] || []).forEach((label) => {
        const option = group.options.find((o) => o.label === label);
        if (!option) return;
        const closure = closureOf(
          new Map(Object.entries(option.skills || {}).map(([s, l]) => [s, l])),
        );
        closure.forEach((lvl, skill) => {
          if (mandatoryClosure.has(skill)) return;
          (causes[skill] ||= []).push(label);
        });
      }),
    );
    return causes;
  }, [groups, picks, role, graphData]);

  const suggested = useMemo(() => {
    const best = (rolePlansByRole[role?.id] || [])[0];
    return best ? { ...best.stack_options } : {};
  }, [rolePlansByRole, role]);

  if (!role) return null;
  const isTarget = role.id === currentTargetId;

  // Fetch the JD through the authenticated backend (private storage bucket)
  // and open it in a new tab as an object URL.
  const openJd = async () => {
    if (jdLoading || !jdDocId) return;
    setJdLoading(true);
    try {
      const blob = await apiGetBlob(`/analysis/roles/${role.id}/document`, {
        accessToken: session?.access_token,
      });
      const url = URL.createObjectURL(blob);
      const win = window.open(url, "_blank", "noopener");
      if (!win) {
        // Popup blocked: fall back to same-tab navigation.
        window.location.href = url;
        setTimeout(() => URL.revokeObjectURL(url), 60000);
        return;
      }
      setTimeout(() => URL.revokeObjectURL(url), 60000);
    } catch (err) {
      pushToast("error", `Could not open the job description: ${err.message}`);
    } finally {
      setJdLoading(false);
    }
  };

  const pick = (groupLabel, optionLabel) => {
    const current = picks[groupLabel] || [];
    const next = multiSelect
      ? current.includes(optionLabel)
        ? current.filter((label) => label !== optionLabel)
        : [...current, optionLabel]
      : current.includes(optionLabel)
        ? []
        : [optionLabel];
    onPick(role.id, groupLabel, next);
  };

  let sectionIndex = 0; // stagger counter for the sheet's sections
  const stagger = () => ({
    initial: { opacity: 0, y: 12 },
    animate: { opacity: 1, y: 0 },
    transition: {
      type: "spring",
      stiffness: 400,
      damping: 32,
      delay: 0.05 * sectionIndex++,
    },
  });

  return (
    <Sheet isOpen={Boolean(roleId)}>
      <SheetContent
        className="gap-4 overflow-y-auto sm:max-w-md"
        exiting={exiting}
        onClose={onClose}
        onBack={onBack}
      >
        <SheetHeader>
          <div className="flex items-center justify-between gap-2">
            <SheetTitle className="min-w-0 flex-1 truncate text-lg">
              {role.name}
            </SheetTitle>
            {jdDocId && (
              <Button
                size="sm"
                variant="outline"
                disabled={jdLoading}
                onClick={openJd}
                aria-label="Open the job description (PDF)"
                title="Open the job description (PDF)"
                className="px-2"
              >
                {jdLoading ? (
                  <span
                    aria-hidden="true"
                    className="h-3 w-3 animate-spin rounded-full border border-current border-t-transparent"
                  />
                ) : (
                  <Icon name="file" size={13} />
                )}
              </Button>
            )}
          </div>
          {total === 0 && (
            <SheetDescription>No requirements defined yet</SheetDescription>
          )}
        </SheetHeader>

        {total > 0 && (
          <motion.div {...stagger()} className="flex items-center gap-3">
            <Progress
              aria-label={`Readiness for ${role.name}`}
              value={met}
              maxValue={total}
              className="flex-1"
            />
            <span className="shrink-0 text-sm font-semibold tabular-nums">
              {met}/{total}
            </span>
          </motion.div>
        )}

        {Object.keys(role.mandatory || {}).length > 0 && (
          <motion.div {...stagger()}>
            <SectionTitle>
              Mandatory ({Object.keys(role.mandatory).length})
            </SectionTitle>
            {Object.entries(role.mandatory)
              .sort(([, a], [, b]) => b - a)
              .map(([skillId, required]) => {
                const current = levels[skillId] || 0;
                const isMet = current >= required;
                return (
                  <button
                    key={skillId}
                    type="button"
                    onClick={() => onOpenSkill?.(skillId)}
                    className="flex w-full cursor-pointer items-center justify-between gap-2 rounded-md px-0.5 py-1.5 text-left transition-colors hover:bg-muted/50"
                  >
                    <span className="min-w-0 flex-1 truncate text-sm font-medium">
                      {nodeById[skillId]?.label || skillId}
                    </span>
                    <span className="flex shrink-0 items-center gap-2">
                      <LevelDots current={current} required={required} />
                      <span
                        className={`w-12 text-right text-xs font-semibold tabular-nums ${
                          isMet ? "text-chart-2" : "text-muted-foreground"
                        }`}
                      >
                        {isMet ? "met" : `L${required}`}
                      </span>
                    </span>
                  </button>
                );
              })}
          </motion.div>
        )}

        {groups.length > 0 && (
          <motion.div {...stagger()}>
            <div className="flex items-center justify-between gap-2">
              <SectionTitle>Stack choices</SectionTitle>
              <Checkbox
                isSelected={multiSelect}
                onChange={onToggleMulti}
                className="text-xs font-medium text-muted-foreground"
              >
                Enable multi-select
              </Checkbox>
            </div>
            <div className="space-y-3">
              {groups.map((group) => {
                const groupPicks = picks[group.group_label] || [];
                const isCompare = multiSelect;
                return (
                  <div key={group.group_label}>
                    <div className="mb-1.5 flex items-center gap-2">
                      <span className="text-sm font-semibold">
                        {group.group_label}
                      </span>
                      <span className="text-[11px] text-muted-foreground">
                        {isCompare ? "pick any" : "pick one"}
                      </span>
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {group.options.map((option) => {
                        const isSelected = groupPicks.includes(option.label);
                        const isSuggested =
                          groupPicks.length === 0 &&
                          suggested[group.group_label] === option.label;
                        const entries = Object.entries(option.skills || {});
                        const missing = entries.filter(
                          ([skillId, required]) =>
                            (levels[skillId] || 0) < required,
                        );
                        const metCount = entries.length - missing.length;
                        const chip = (
                          <motion.button
                            type="button"
                            onClick={() =>
                              pick(group.group_label, option.label)
                            }
                            aria-pressed={isSelected}
                            whileTap={{ scale: 0.96 }}
                            className={`cursor-pointer rounded-lg border px-2.5 py-1.5 text-sm font-medium transition-colors duration-200 ${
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
                                missing.length === 0
                                  ? "text-chart-2"
                                  : "opacity-70"
                              }`}
                            >
                              {metCount}/{entries.length}
                            </span>
                          </motion.button>
                        );
                        const totalLearn =
                          toLearnByOption[
                            `${group.group_label}${option.label}`
                          ];
                        return (
                          <HoverTip
                            key={option.label}
                            label={
                              missing.length === 0
                                ? "All skills met"
                                : `Missing: ${missing
                                    .map(
                                      ([skillId, required]) =>
                                        `${nodeById[skillId]?.label || skillId} L${required}`,
                                    )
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
          </motion.div>
        )}

        {toLearn.length > 0 && (
          <motion.div {...stagger()}>
            <CollapsibleSection title="Skills to learn" badge={toLearn.length}>
              <ol className="space-y-1">
                {toLearn.map((node, index) => {
                  const causes = causeBySkill[node.id] || [];
                  const uniqueCauses = [...new Set(causes)];
                  return (
                    <li key={node.id}>
                      <button
                        type="button"
                        onClick={() => onOpenSkill?.(node.id)}
                        className="flex w-full cursor-pointer items-center justify-between gap-2 rounded-md border px-2 py-1 text-sm transition-colors hover:bg-muted/50"
                      >
                        <span className="flex min-w-0 flex-col items-start gap-0.5">
                          <span className="flex items-center gap-2">
                            <span className="w-4 text-xs font-bold tabular-nums text-muted-foreground">
                              {index + 1}
                            </span>
                            <span className="truncate">{node.label}</span>
                          </span>
                          {uniqueCauses.length > 0 && (
                            <span className="ml-6 text-[10px] font-medium text-muted-foreground/70">
                              via {uniqueCauses.join(", ")}
                            </span>
                          )}
                        </span>
                        <span className="shrink-0 text-xs text-muted-foreground">
                          L{node.current || 0} → {node.required}
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ol>
            </CollapsibleSection>
          </motion.div>
        )}

        <SheetFooter className="mt-3">
          <Button
            type="button"
            className="w-full"
            variant={isTarget ? "outline" : "default"}
            disabled={isTarget || settingTarget}
            onPress={() => onSetTarget(role.id)}
          >
            {isTarget
              ? "Current target"
              : settingTarget
                ? "Saving…"
                : "Set as my target"}
          </Button>
        </SheetFooter>
      </SheetContent>
    </Sheet>
  );
}
