import { useEffect, useMemo, useState } from "react";
import { motion } from "motion/react";
import { Badge } from "@/components/ui/badge";
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
  SheetDescription,
} from "@/components/ui/sheet";
import { apiPost } from "../../api/client";
import { previewCascade } from "../../lib/cascadePreview";
import {
  aspectsByParent,
  effectiveAspectLevel,
  formatLevel,
} from "../../lib/aspects";
import { sourceLabel } from "./sourceLabels";
import LevelPicker from "../common/LevelPicker";
import SectionTitle from "../common/SectionTitle";
import CollapsibleSection from "./CollapsibleSection";
import AspectRadarChart from "./AspectRadarChart";

/* One aspect row: leaf aspects get an inline LevelPicker (contextual draft
   scoped to the root parent); aspects WITH their own aspects expand inline
   into a dropdown of their sub-aspects, recursively, no sheet-hopping. */
function AspectRow({
  entry,
  rootParent,
  grouped,
  graphData,
  levels,
  aspectDrafts,
  contextualLevels,
  sharedParents,
  skillId,
  onSetAspectLevel,
  depth = 0,
}) {
  const [expanded, setExpanded] = useState(false);
  const key = `${rootParent}::${entry.aspect}`;
  const draft = aspectDrafts[key];
  const hasSub = Boolean(grouped[entry.aspect]?.length);
  const level = hasSub
    ? effectiveAspectLevel(
        entry.aspect,
        rootParent,
        levels,
        contextualLevels,
        grouped,
        new Set(),
      )
    : (draft ??
      effectiveAspectLevel(
        entry.aspect,
        rootParent,
        levels,
        contextualLevels,
        grouped,
        new Set(),
      ));
  const label = graphData.nodeById[entry.aspect]?.label || entry.aspect;

  return (
    <li>
      <div
        className="flex items-center justify-between gap-2 rounded-md bg-muted px-2.5 py-1.5 text-sm"
        style={depth > 0 ? { marginLeft: depth * 14 } : undefined}
      >
        <span className="min-w-0 flex-1">
          <span className="block truncate font-medium">
            {hasSub ? (
              <button
                type="button"
                onClick={() => setExpanded((v) => !v)}
                aria-expanded={expanded}
                className="cursor-pointer hover:text-primary"
                title={expanded ? "Collapse sub-aspects" : "Expand sub-aspects"}
              >
                <span className="mr-1 inline-block w-3 text-muted-foreground">
                  {expanded ? "▾" : "▸"}
                </span>
                {label}
              </button>
            ) : (
              label
            )}
          </span>
          <span className="text-[11px] tabular-nums text-muted-foreground">
            weight {Number(entry.weight).toFixed(2)}
            {draft !== undefined && !hasSub && " · draft"}
            <br />
          </span>
        </span>
        {hasSub ? (
          <span className="shrink-0 text-xs font-semibold tabular-nums text-muted-foreground">
            {formatLevel(level)}
          </span>
        ) : (
          <LevelPicker
            value={Math.round(level)}
            minLevel={0}
            ariaLabel={`Level for ${label}`}
            onChange={(next) =>
              onSetAspectLevel?.(rootParent, entry.aspect, next)
            }
          />
        )}
      </div>
      {hasSub && expanded && (
        <ul className="mt-1.5 space-y-1.5">
          {(grouped[entry.aspect] || []).map((sub) => (
            <AspectRow
              key={sub.aspect}
              entry={sub}
              rootParent={rootParent}
              grouped={grouped}
              graphData={graphData}
              levels={levels}
              aspectDrafts={aspectDrafts}
              contextualLevels={contextualLevels}
              sharedParents={sharedParents}
              skillId={skillId}
              onSetAspectLevel={onSetAspectLevel}
              depth={depth + 1}
            />
          ))}
        </ul>
      )}
    </li>
  );
}

/* One parent's aspect editors: radar + a row per aspect. Nested aspects
   expand inline (see AspectRow) so everything stays editable in place. */
function AspectSection({
  skillId,
  rootParent,
  grouped,
  graphData,
  levels,
  aspectDrafts,
  contextualLevels,
  onSetAspectLevel,
  stagger,
}) {
  const entries = grouped[skillId] || [];
  const breakdown = entries.map((entry) => ({
    ...entry,
    label: graphData.nodeById[entry.aspect]?.label || entry.aspect,
    level: effectiveAspectLevel(
      entry.aspect,
      rootParent,
      levels,
      contextualLevels,
      grouped,
      new Set(),
    ),
    hasAspects: Boolean(grouped[entry.aspect]?.length),
  }));
  // Aspect drafts preview live in the radar: overlay drafts onto contextuals.
  const previewed = breakdown.map((row) => {
    const draft = aspectDrafts[`${rootParent}::${row.aspect}`];
    return row.hasAspects || draft === undefined
      ? row
      : { ...row, level: draft };
  });
  const sharedParents = {};
  Object.entries(grouped).forEach(([parent, list]) => {
    list.forEach((e) => {
      if (!sharedParents[e.aspect]) sharedParents[e.aspect] = [];
      sharedParents[e.aspect].push(parent);
    });
  });

  return (
    <motion.div {...stagger()}>
      <SectionTitle>Aspects</SectionTitle>
      <AspectRadarChart
        breakdown={previewed}
        derivedLevel={levels[skillId] || 0}
      />
      <ul className="mt-2 space-y-1.5">
        {breakdown.map((row) => (
          <AspectRow
            key={row.aspect}
            entry={row}
            rootParent={rootParent}
            grouped={grouped}
            graphData={graphData}
            levels={levels}
            aspectDrafts={aspectDrafts}
            contextualLevels={contextualLevels}
            sharedParents={sharedParents}
            skillId={skillId}
            onSetAspectLevel={onSetAspectLevel}
          />
        ))}
      </ul>
    </motion.div>
  );
}

/* Skill detail sheet: replaces the old graph right-click "learning path
   inspector". Shows level + provenance, plan context, the ordered
   path-to-unlock, and a 0-5 picker with a live cascade preview.

   ASPECTS: a skill WITH aspects has a DERIVED level (weighted average) and
   cannot be set directly, the sheet shows a radar of its aspects and a
   picker per aspect instead. Aspects with their own aspects expand inline
   into editable dropdowns scoped to the same root parent (Python's subtree
   never leaks into Go's). Path-to-unlock steps are clickable and open the
   corresponding skill sheet stacked on top. */
export default function SkillDetailSheet({
  skillId,
  rootParentId = null,
  exiting = false,
  onClose,
  onBack,
  graphData,
  levels,
  draftLevels,
  aspectDrafts = {},
  contextualLevels = {},
  sources,
  targetName,
  planNodes = [],
  planLinks = [],
  onSetLevel,
  onSetAspectLevel,
  onOpenSkill,
  session,
}) {
  const node = skillId ? graphData.nodeById[skillId] : null;
  const grouped = useMemo(
    () => aspectsByParent(graphData.aspects || []),
    [graphData.aspects],
  );
  const hasAspects = Boolean(grouped[skillId]?.length);
  // Effective root for contextual scoping: the topmost parent being edited.
  const rootParent = rootParentId || (hasAspects ? skillId : null);
  const savedLevel = levels[skillId] || 0;
  const draftLevel = draftLevels[skillId];
  const chosenLevel = draftLevel ?? savedLevel;

  // Fetched path is keyed by skill so reopening another skill shows a
  // loading state without synchronous setState in the effect.
  const [fetchState, setFetchState] = useState({
    skillId: null,
    track: null,
    error: "",
  });

  useEffect(() => {
    if (!skillId) return undefined;
    let active = true;
    apiPost(
      "/analysis/learning-path",
      { target_skill: skillId, employee_levels: levels },
      { accessToken: session?.access_token },
    )
      .then((res) => {
        if (active)
          setFetchState({
            skillId,
            track: res.tracks?.[0] || null,
            error: "",
          });
      })
      .catch((err) => {
        if (active)
          setFetchState({
            skillId,
            track: null,
            error: err.message || "Unable to load the path.",
          });
      });
    return () => {
      active = false;
    };
    // Levels snapshot at open time; route shape is a graph property.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [skillId]);

  const fetchStale = fetchState.skillId !== skillId;

  const planNode = useMemo(
    () => planNodes.find((n) => n.id === skillId) || null,
    [planNodes, skillId],
  );

  // How many unmet plan skills transitively build on this one.
  const unlocksInPlan = useMemo(() => {
    if (!skillId) return 0;
    const planIds = new Set(planNodes.map((n) => n.id));
    const requiredById = new Map(planNodes.map((n) => [n.id, n.required]));
    const seen = new Set();
    const queue = [skillId];
    while (queue.length) {
      const current = queue.shift();
      for (const link of planLinks) {
        if (link.kind !== "requires" || link.source !== current) continue;
        const target = link.target;
        if (!planIds.has(target) || seen.has(target)) continue;
        seen.add(target);
        queue.push(target);
      }
    }
    return [...seen].filter(
      (id) => (levels[id] || 0) < (requiredById.get(id) || 1),
    ).length;
  }, [skillId, planLinks, planNodes, levels]);

  const cascade = useMemo(() => {
    if (!skillId || chosenLevel === savedLevel) return null;
    return previewCascade(graphData.links, levels, skillId, chosenLevel);
  }, [skillId, chosenLevel, savedLevel, graphData.links, levels]);

  if (!node) return null;

  const autoChanges = cascade?.changes.filter((c) => !c.isDirect) || [];

  // Section entrance stagger for the sheet body.
  let sectionIndex = 0;
  const stagger = () => ({
    initial: { opacity: 0, y: 12 },
    animate: { opacity: 1, y: 0 },
    transition: {
      type: "spring",
      stiffness: 400,
      damping: 32,
      delay: 0.06 * sectionIndex++,
    },
  });

  return (
    <Sheet isOpen={Boolean(skillId)}>
      <SheetContent
        className="gap-4 overflow-y-auto sm:max-w-md"
        exiting={exiting}
        onClose={onClose}
        onBack={onBack}
      >
        <SheetHeader>
          <SheetTitle className="text-lg">{node.label}</SheetTitle>
          <SheetDescription>
            {planNode
              ? `Required for ${targetName || "your target"} at L${planNode.required}`
              : "Not part of your current plan"}
          </SheetDescription>
        </SheetHeader>

        <motion.div {...stagger()}>
          {/*<SectionTitle>Your level</SectionTitle>*/}
          {hasAspects ? (
            <div className="flex items-center justify-between gap-2">
              <div className="text-sm">
                <strong className="text-lg">{formatLevel(savedLevel)}</strong>{" "}
                <Badge variant="secondary" className="ml-1">
                  derived
                </Badge>
              </div>
              <span className="text-xs text-muted-foreground">
                Computed via aspects below
              </span>
            </div>
          ) : (
            <div className="flex items-center justify-between gap-2">
              <div className="text-sm">
                <strong className="text-lg">{formatLevel(savedLevel)}</strong>{" "}
                <Badge variant="secondary" className="ml-1">
                  {sourceLabel(sources?.[skillId])}
                </Badge>
                {draftLevel !== undefined && draftLevel !== savedLevel && (
                  <Badge variant="warning" className="ml-1">
                    Draft {formatLevel(draftLevel)}
                  </Badge>
                )}
              </div>
              <LevelPicker
                value={chosenLevel}
                minLevel={0}
                ariaLabel={`Level for ${node.label}`}
                onChange={(next) => onSetLevel?.(skillId, next)}
              />
            </div>
          )}
          {autoChanges.length > 0 && (
            <div className="mt-2 rounded-md bg-muted px-2.5 py-2 text-xs">
              <div className="space-y-0.5">
                <span className="font-semibold">Saving will also update:</span>
                {autoChanges.map((change) => (
                  <div key={change.skill}>
                    {change.newLevel === 0 ? (
                      <>
                        Remove{" "}
                        <strong>
                          {graphData.nodeById[change.skill]?.label ||
                            change.skill}
                        </strong>{" "}
                        (prerequisite no longer met)
                      </>
                    ) : (
                      <>
                        <strong>
                          {graphData.nodeById[change.skill]?.label ||
                            change.skill}
                        </strong>{" "}
                        → L{change.newLevel}{" "}
                        <span className="text-muted-foreground">
                          (prerequisite of this skill)
                        </span>
                      </>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}
        </motion.div>

        {hasAspects && (
          <AspectSection
            skillId={skillId}
            rootParent={rootParent}
            grouped={grouped}
            graphData={graphData}
            levels={levels}
            aspectDrafts={aspectDrafts}
            contextualLevels={contextualLevels}
            onSetAspectLevel={onSetAspectLevel}
            stagger={stagger}
          />
        )}

        {planNode && (
          <motion.div {...stagger()}>
            <SectionTitle>Relevance</SectionTitle>
            <p className="text-sm text-muted-foreground">
              {unlocksInPlan > 0
                ? `${unlocksInPlan} skill${unlocksInPlan === 1 ? "" : "s"} in your plan build on this one.`
                : "No remaining plan skills depend on this one."}
            </p>
          </motion.div>
        )}

        <motion.div {...stagger()}>
          <CollapsibleSection title="Path to unlock">
            {!fetchStale && fetchState.error && (
              <p role="alert" className="text-xs text-destructive">
                {fetchState.error}
              </p>
            )}
            {fetchStale && (
              <p className="text-xs text-muted-foreground">Loading path…</p>
            )}
            {!fetchStale &&
              !fetchState.error &&
              fetchState.track &&
              (fetchState.track.ordered_steps.length ? (
                <ol className="space-y-1.5">
                  {fetchState.track.ordered_steps.map((step, index) => (
                    <li key={step.skill}>
                      <button
                        type="button"
                        onClick={() => onOpenSkill?.(step.skill)}
                        title={`Open ${graphData.nodeById[step.skill]?.label || step.label}`}
                        className="flex w-full cursor-pointer items-center justify-between gap-2 rounded-md bg-muted px-2.5 py-1.5 text-left text-sm transition-colors hover:bg-accent"
                      >
                        <span className="flex min-w-0 items-center gap-2">
                          <span
                            className={`text-xs font-bold ${
                              step.status === "acquired"
                                ? "text-chart-2"
                                : step.status === "insufficient"
                                  ? "text-chart-4"
                                  : "text-muted-foreground"
                            }`}
                          >
                            {index + 1}
                          </span>
                          <span className="truncate">
                            {graphData.nodeById[step.skill]?.label ||
                              step.label}
                          </span>
                        </span>
                        <span
                          className={`shrink-0 text-xs font-semibold ${
                            step.status === "acquired"
                              ? "text-chart-2"
                              : step.status === "insufficient"
                                ? "text-chart-4"
                                : "text-muted-foreground"
                          }`}
                        >
                          {step.status === "acquired"
                            ? "met"
                            : `${formatLevel(step.current_level)} → ${formatLevel(step.required_level)}`}
                        </span>
                      </button>
                    </li>
                  ))}
                </ol>
              ) : (
                <p className="text-sm text-muted-foreground">
                  No prerequisites, so you can start learning anytime.
                </p>
              ))}
          </CollapsibleSection>
        </motion.div>
      </SheetContent>
    </Sheet>
  );
}
