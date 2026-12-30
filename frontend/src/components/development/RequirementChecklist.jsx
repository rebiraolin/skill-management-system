import { useMemo, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { Card, CardContent } from "@/components/ui/card";
import Icon from "../common/Icon";
import { groupRequirements } from "../../lib/plan";
import RequirementRow from "./RequirementRow";

/* The full requirement checklist for the selected plan. "Requirements" is a
   container heading; the four status tiles are the switcher, and exactly one
   status group is open at a time - the open one leaves the tile row and
   renders below it, so switching groups replaces rather than stacks. */

const SECTIONS = [
  ["inProgress", "In progress", "text-chart-4"],
  ["ready", "Ready to start", "text-muted-foreground"],
  ["locked", "Locked", "text-destructive"],
  ["met", "Met", "text-chart-2"],
];

const SECTION_ICONS = {
  inProgress: "demand",
  ready: "play",
  locked: "lock",
  met: "check",
};

const SPRING = { type: "spring", stiffness: 420, damping: 34 };

function SectionCard({ label, icon, tone, rows, renderRow, onCollapse }) {
  if (!rows.length) return null;
  return (
    <motion.div
      initial={{ opacity: 0, y: 14 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: -8 }}
      transition={SPRING}
    >
      <Card className="gap-0 overflow-hidden py-0">
        <button
          type="button"
          onClick={onCollapse}
          className="flex w-full cursor-pointer items-center gap-2.5 px-4 py-3 text-left transition-colors hover:bg-muted/50"
          aria-expanded={true}
        >
          <Icon name={icon} size={13} className={tone} />
          <span className={`text-sm font-semibold ${tone}`}>{label}</span>
          <span className="rounded-full bg-muted px-1.5 py-0.5 text-[10px] font-bold tabular-nums text-muted-foreground">
            {rows.length}
          </span>
          <motion.span
            className="ml-auto text-muted-foreground"
            initial={{ rotate: 0 }}
            animate={{ rotate: 45 }}
            transition={SPRING}
          >
            <Icon name="plus" size={13} />
          </motion.span>
        </button>
        <CardContent className="border-t px-4 pb-3 pt-1">
          {rows.map(renderRow)}
        </CardContent>
      </Card>
    </motion.div>
  );
}

export default function RequirementChecklist({
  graphData,
  levels,
  roadmapNodes,
  draftLevels,
  onSetLevel,
  onOpen,
}) {
  // One open group at a time; null = the compact tile row only. Opening a
  // tile replaces whatever was open (the open group is also removed from the
  // tile row, so it never appears twice).
  const [openSection, setOpenSection] = useState(null);
  // Memoized so draft edits don't regroup every row.
  const groups = useMemo(
    () => groupRequirements(roadmapNodes, graphData, levels),
    [roadmapNodes, graphData, levels],
  );
  const total = roadmapNodes.length;
  if (!total) return null;

  // A group can empty out while open (its last skill just got met); fall back
  // to the tile row instead of rendering an empty card.
  const activeId = groups[openSection]?.length ? openSection : null;
  const activeMeta = SECTIONS.find(([id]) => id === activeId);

  const renderRow = (node) => (
    <RequirementRow
      key={node.id}
      node={node}
      savedLevel={node.current || 0}
      draftLevel={draftLevels[node.id]}
      hasAspects={Boolean(
        (graphData.aspects || []).some((a) => a.parent === node.id),
      )}
      onSetLevel={onSetLevel}
      onOpen={onOpen}
    />
  );

  return (
    <section aria-label="Requirements" className="space-y-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2 px-0.5">
        <h2 className="text-base font-semibold tracking-tight">
          Requirements{" "}
          <span className="text-sm font-medium text-muted-foreground">
            ({total})
          </span>
        </h2>
      </div>
      <motion.div
        initial={{ opacity: 0, y: 10 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ type: "spring", stiffness: 400, damping: 32 }}
        className="grid grid-cols-2 gap-2 sm:grid-cols-4"
      >
        {SECTIONS.filter(([id]) => id !== activeId && groups[id].length).map(
          ([id, label, tone]) => (
            <button
              key={id}
              type="button"
              onClick={() => setOpenSection(id)}
              className="cursor-pointer rounded-lg bg-card px-3 py-2.5 text-left transition-colors hover:bg-muted/50"
              aria-expanded={false}
            >
              <div className="flex items-center gap-1.5">
                <Icon name={SECTION_ICONS[id]} size={12} className={tone} />
                <span className={`text-xs font-medium ${tone}`}>{label}</span>
              </div>
              <div className="mt-0.5 text-lg font-semibold tabular-nums">
                {groups[id].length}
              </div>
            </button>
          ),
        )}
      </motion.div>
      <AnimatePresence mode="wait">
        {activeMeta && (
          <SectionCard
            key={activeId}
            label={activeMeta[1]}
            icon={SECTION_ICONS[activeId]}
            tone={activeMeta[2]}
            rows={groups[activeId]}
            renderRow={renderRow}
            onCollapse={() => setOpenSection(null)}
          />
        )}
      </AnimatePresence>
    </section>
  );
}
