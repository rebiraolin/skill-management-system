import { useMemo, useState } from "react";
import { motion } from "motion/react";
import { Badge } from "@/components/ui/badge";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import SearchInput from "../common/SearchInput";
import SectionTitle from "../common/SectionTitle";

/* Category-grouped browser over the whole skill catalogue. Picking a skill
   the employee doesn't have yet starts a level-1 draft and opens the detail
   sheet; picking an owned skill just opens the sheet. */
export default function AddSkillDialog({
  isOpen,
  onOpenChange,
  graphData,
  levels,
  onPick,
}) {
  const [query, setQuery] = useState("");

  const grouped = useMemo(() => {
    const trimmed = query.trim().toLowerCase();
    const nodes = graphData.nodes.filter((node) =>
      trimmed ? node.label.toLowerCase().includes(trimmed) : true,
    );
    const byCategory = new Map();
    for (const node of nodes) {
      const category = node.category || "Other";
      if (!byCategory.has(category)) byCategory.set(category, []);
      byCategory.get(category).push(node);
    }
    return [...byCategory.entries()]
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([category, list]) => [
        category,
        list.sort((a, b) => a.label.localeCompare(b.label)).slice(0, 40),
      ]);
  }, [graphData.nodes, query]);

  return (
    <Dialog isOpen={isOpen} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-xl" onClose={() => onOpenChange(false)}>
        <motion.div
          initial={{ opacity: 0, y: 14, scale: 0.98 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          transition={{ type: "spring", stiffness: 420, damping: 30 }}
          className="grid gap-4"
        >
        <DialogHeader>
          <DialogTitle>Add or find a skill</DialogTitle>
          <DialogDescription>
            Pick a skill to set your level. New leaf skills start at level 1;
            skills with aspects derive their level from a radar instead.
            Adjust it before saving.
          </DialogDescription>
        </DialogHeader>
        <SearchInput
          value={query}
          onChange={setQuery}
          placeholder="Search all skills…"
          ariaLabel="Search all skills"
          wrapperClassName="mb-1 max-w-none"
          autoFocus
        />
        <div className="max-h-[50vh] overflow-y-auto pr-1">
          {grouped.length === 0 && (
            <p className="py-6 text-center text-sm text-muted-foreground">
              No skills match “{query.trim()}”.
            </p>
          )}
          {grouped.map(([category, list]) => (
            <div key={category}>
              <SectionTitle>{category}</SectionTitle>
              {list.map((node) => {
                const level = levels[node.id] || 0;
                const hasAspects = (graphData.aspects || []).some(
                  (a) => a.parent === node.id,
                );
                const fmt = (v) => {
                  const n = Math.max(0, Math.min(5, Number(v) || 0));
                  return Number.isInteger(n) ? `L${n}` : `L${n.toFixed(1)}`;
                };
                return (
                  <div
                    key={node.id}
                    className="flex items-center justify-between gap-2 px-1 py-2"
                  >
                    <span className="min-w-0 flex-1 truncate text-sm font-medium">
                      {node.label}
                    </span>
                    {level > 0 ? (
                      <Badge variant="secondary">
                        {fmt(level)}{hasAspects ? " derived" : ""}
                      </Badge>
                    ) : hasAspects ? (
                      <Badge variant="secondary">derived</Badge>
                    ) : null}
                    <Button
                      type="button"
                      size="sm"
                      variant={level > 0 || hasAspects ? "outline" : "default"}
                      onClick={() => onPick(node.id)}
                    >
                      {level > 0 || hasAspects ? "View" : "Add"}
                    </Button>
                  </div>
                );
              })}
            </div>
          ))}
        </div>
        </motion.div>
      </DialogContent>
    </Dialog>
  );
}
