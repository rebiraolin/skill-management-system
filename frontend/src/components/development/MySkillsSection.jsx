import { useMemo, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import EmptyState from "../common/EmptyState";
import Icon from "../common/Icon";
import SearchInput from "../common/SearchInput";
import LevelDots from "../common/LevelDots";

/* "My skills" tab: everything the employee holds as compact grid cards
   grouped by collapsed-by-default categories. Clicking a card opens the
   detail sheet, which owns level editing and the unlock path.
   Contextual aspect proficiencies (e.g. Embeddings L4 *via RAG*) get their
   own section: aspects are skills too, and a parent-scoped level would
   otherwise be invisible here. Clicking one opens the parent sheet, where
   the radar editor lives. */
export default function MySkillsSection({
  graphData,
  employee,
  draftLevels,
  contextualLevels = {},
  aspectDrafts = {},
  onOpen,
  onAddClick,
}) {
  const [openCategories, setOpenCategories] = useState(() => new Set());
  const [aspectsOpen, setAspectsOpen] = useState(false);
  const [query, setQuery] = useState("");
  const q = query.trim().toLowerCase();
  const fmt = (v) => {
    const n = Math.max(0, Math.min(5, Number(v) || 0));
    return Number.isInteger(n) ? `L${n}` : `L${n.toFixed(1)}`;
  };

  const owned = useMemo(
    () =>
      Object.entries(employee?.skills || {})
        .filter(
          ([skillId, level]) =>
            graphData.nodeById[skillId] && Number(level) > 0,
        )
        .map(([skillId, level]) => ({
          node: graphData.nodeById[skillId],
          level,
        }))
        .sort((a, b) => a.node.label.localeCompare(b.node.label)),
    [employee?.skills, graphData.nodeById],
  );

  const grouped = useMemo(() => {
    const byCategory = new Map();
    for (const item of owned) {
      if (q && !item.node.label.toLowerCase().includes(q)) continue;
      const category = item.node.category || "Other";
      if (!byCategory.has(category)) byCategory.set(category, []);
      byCategory.get(category).push(item);
    }
    return [...byCategory.entries()].sort(([a], [b]) => a.localeCompare(b));
  }, [owned, q]);

  const aspectParents = useMemo(() => {
    const set = new Set();
    (graphData.aspects || []).forEach((a) => {
      if (a?.parent) set.add(a.parent);
    });
    return set;
  }, [graphData.aspects]);

  /* Parent-scoped aspect levels (persisted + drafts). Without this section
     a level like "Embeddings L4 via RAG" would be stored yet invisible. */
  const scoped = useMemo(() => {
    const merged = { ...contextualLevels, ...aspectDrafts };
    return Object.entries(merged)
      .map(([key, level]) => {
        const [parentId, aspectId] = String(key).split("::");
        return { key, parentId, aspectId, level: Number(level) || 0 };
      })
      .filter(
        ({ parentId, aspectId, level }) =>
          level > 0 &&
          graphData.nodeById[parentId] &&
          graphData.nodeById[aspectId] &&
          (!q ||
            graphData.nodeById[aspectId].label.toLowerCase().includes(q) ||
            graphData.nodeById[parentId].label.toLowerCase().includes(q)),
      )
      .sort((a, b) =>
        graphData.nodeById[a.aspectId].label.localeCompare(
          graphData.nodeById[b.aspectId].label,
        ),
      );
  }, [contextualLevels, aspectDrafts, graphData, q]);

  const toggleCategory = (category) => {
    setOpenCategories((previous) => {
      const next = new Set(previous);
      if (next.has(category)) next.delete(category);
      else next.add(category);
      return next;
    });
  };

  return (
    <Card className="gap-2 py-4">
      <CardHeader className="flex flex-row items-center justify-between gap-2">
        <CardTitle className="text-base">My skills ({owned.length})</CardTitle>
        <Button size="sm" onClick={onAddClick}>
          <Icon name="plus" size={13} className="mr-1.5" />
          Add a skill
        </Button>
      </CardHeader>
      <CardContent>
        {(owned.length > 0 || scoped.length > 0) && (
          <SearchInput
            value={query}
            onChange={setQuery}
            placeholder="Search my skills…"
            ariaLabel="Search my skills"
            wrapperClassName="mb-1 max-w-none"
          />
        )}
        {!owned.length && !scoped.length && !q ? (
          <EmptyState>
            <strong>No skills recorded yet</strong>
            <span>
              Add skills manually or upload your resume from the Profile page.
            </span>
            <Button size="sm" className="mt-2" onClick={onAddClick}>
              <Icon name="plus" size={13} className="mr-1.5" />
              Add your first skill
            </Button>
          </EmptyState>
        ) : (
          grouped.map(([category, items]) => {
            const open = q ? true : openCategories.has(category);
            return (
              <div key={category}>
                <button
                  type="button"
                  onClick={() => toggleCategory(category)}
                  className="mt-2 flex w-full cursor-pointer items-center gap-2.5 px-1.5 py-2.5 text-left transition-colors hover:bg-muted/50"
                  aria-expanded={open}
                >
                  <motion.span
                    className="text-muted-foreground"
                    animate={{ rotate: open ? 45 : 0 }}
                    transition={{ type: "spring", stiffness: 420, damping: 30 }}
                  >
                    <Icon name="plus" size={12} />
                  </motion.span>
                  <span className="text-sm font-semibold">{category}</span>
                  <span className="rounded-full bg-muted px-1.5 py-0.5 text-[10px] font-bold tabular-nums text-muted-foreground">
                    {items.length}
                  </span>
                </button>
                <AnimatePresence initial={false}>
                  {open && (
                    <motion.div
                      key="rows"
                      initial={{ height: 0, opacity: 0 }}
                      animate={{ height: "auto", opacity: 1 }}
                      exit={{ height: 0, opacity: 0 }}
                      transition={{
                        type: "spring",
                        stiffness: 380,
                        damping: 34,
                        opacity: { duration: 0.15 },
                      }}
                      className="overflow-hidden"
                    >
                      <div className="grid gap-2 px-1 pb-2 pt-1 sm:grid-cols-2">
                        {items.map(({ node, level }) => {
                          const draft = draftLevels[node.id];
                          const isDraft =
                            draft !== undefined && draft !== level;
                          const shownLevel = draft ?? level;
                          const isDerived = aspectParents.has(node.id);
                          return (
                            <motion.button
                              key={node.id}
                              type="button"
                              onClick={() => onOpen(node.id)}
                              whileTap={{ scale: 0.98 }}
                              className={`cursor-pointer rounded-lg bg-muted px-2.5 py-2 text-left transition-colors duration-200 hover:bg-accent ${
                                isDraft ? "ring-1 ring-primary/50" : ""
                              }`}
                            >
                              <div className="flex items-center justify-between gap-2">
                                <span
                                  className="min-w-0 flex-1 truncate text-sm font-medium"
                                  title={node.label}
                                >
                                  {node.label}
                                </span>
                                <span className="flex shrink-0 items-center gap-1.5">
                                  {isDerived ? (
                                    <Badge variant="secondary">
                                      {fmt(shownLevel)} derived
                                    </Badge>
                                  ) : isDraft ? (
                                    <Badge variant="warning">
                                      {fmt(shownLevel)}
                                    </Badge>
                                  ) : (
                                    <Badge variant="secondary">
                                      {fmt(shownLevel)}
                                    </Badge>
                                  )}
                                </span>
                              </div>
                              <div className="mt-1.5">
                                <LevelDots current={level} required={0} />
                              </div>
                            </motion.button>
                          );
                        })}
                      </div>
                    </motion.div>
                  )}
                </AnimatePresence>
              </div>
            );
          })
        )}

        {scoped.length > 0 && (
          <div>
            <button
              type="button"
              onClick={() => setAspectsOpen((v) => !v)}
              className="mt-2 flex w-full cursor-pointer items-center gap-2.5 px-1.5 py-2.5 text-left transition-colors hover:bg-muted/50"
              aria-expanded={q ? true : aspectsOpen}
            >
              <motion.span
                className="text-muted-foreground"
                animate={{ rotate: q || aspectsOpen ? 45 : 0 }}
                transition={{ type: "spring", stiffness: 420, damping: 30 }}
              >
                <Icon name="plus" size={12} />
              </motion.span>
              <span className="text-sm font-semibold">
                Aspect proficiencies
              </span>
              <span className="rounded-full bg-muted px-1.5 py-0.5 text-[10px] font-bold tabular-nums text-muted-foreground">
                {scoped.length}
              </span>
            </button>
            <AnimatePresence initial={false}>
              {(q || aspectsOpen) && (
                <motion.div
                  key="scoped-rows"
                  initial={{ height: 0, opacity: 0 }}
                  animate={{ height: "auto", opacity: 1 }}
                  exit={{ height: 0, opacity: 0 }}
                  transition={{
                    type: "spring",
                    stiffness: 380,
                    damping: 34,
                    opacity: { duration: 0.15 },
                  }}
                  className="overflow-hidden"
                >
                  <div className="grid gap-2 px-1 pb-2 pt-1 sm:grid-cols-2">
                    {scoped.map(({ key, parentId, aspectId, level }) => {
                      const node = graphData.nodeById[aspectId];
                      const parent = graphData.nodeById[parentId];
                      const isDraft = aspectDrafts[key] !== undefined;
                      return (
                        <motion.button
                          key={key}
                          type="button"
                          onClick={() => onOpen(parentId)}
                          whileTap={{ scale: 0.98 }}
                          className={`cursor-pointer rounded-lg bg-muted px-2.5 py-2 text-left transition-colors duration-200 hover:bg-accent ${
                            isDraft ? "ring-1 ring-primary/50" : ""
                          }`}
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span
                              className="min-w-0 flex-1 truncate text-sm font-medium"
                              title={node.label}
                            >
                              {node.label}
                            </span>
                            <span className="flex shrink-0 items-center gap-1.5">
                              <Badge variant="secondary">
                                {fmt(level)} scoped
                              </Badge>
                              {isDraft && (
                                <Badge variant="warning">draft</Badge>
                              )}
                            </span>
                          </div>
                          <div
                            className="mt-0.5 truncate text-[11px] text-muted-foreground"
                            title={`Scoped to ${parent.label}`}
                          >
                            via {parent.label}
                          </div>
                        </motion.button>
                      );
                    })}
                  </div>
                </motion.div>
              )}
            </AnimatePresence>
          </div>
        )}

        {q && !grouped.length && !scoped.length && (
          <p className="py-6 text-center text-sm text-muted-foreground">
            No skills match “{query.trim()}”.
          </p>
        )}
      </CardContent>
    </Card>
  );
}
