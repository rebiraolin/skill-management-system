import { useEffect, useMemo, useState } from "react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectTrigger,
  SelectValue,
  SelectContent,
  SelectItem,
} from "@/components/ui/select";
import { Badge } from "@/components/ui/badge";
import {
  AlertDialogContent,
  AlertDialogHeader,
  AlertDialogFooter,
  AlertDialogTitle,
  AlertDialogDescription,
  AlertDialogCancel,
  AlertDialogAction,
} from "@/components/ui/alert-dialog";
import Icon from "../common/Icon";
import CollapsibleCard from "../common/CollapsibleCard";
import LevelPicker from "../common/LevelPicker";
import SearchInput from "../common/SearchInput";
import EmptyState from "../common/EmptyState";
import LoadingState from "../common/LoadingState";
import { useToastMessages } from "../common/toast";
import { supabase } from "../../lib/supabaseClient";
import { apiGet, apiPost } from "../../api/client";
import { validateAspectList } from "../../lib/aspects";

/* One card, two graph-editing modes:
   - Aspects: compose a parent skill from weighted sub-skills
     (skill_aspects, weights sum to 1).
   - Relationships: prerequisites / related edges (skill_links).
   Both share the same master skill list so the admin stays in one place. */


/* Row components live at module scope on purpose: defining them inside the
   editor recreated their component type on every render, which remounted the
   row and dropped focus out of the weight input after every keystroke. */

function RelationshipRow({
  link,
  other,
  direction,
  busy,
  onLevelChange,
  onRemove,
}) {
  const outgoing = direction === "out";
  const label = other?.label || "Unknown skill";
  if (!outgoing) {
    return (
      <div className="flex min-w-0 items-center gap-2 rounded-md px-1.5 py-1 hover:bg-muted/60">
        <Icon
          name="link"
          size={12}
          className="shrink-0 text-muted-foreground"
        />
        <span className="min-w-0 flex-1 truncate text-sm font-medium" title={label}>
          {label}
        </span>
        <span className="shrink-0 text-xs text-muted-foreground">
          is required by this skill
        </span>
      </div>
    );
  }

  return (
    <div className="flex min-w-0 flex-wrap items-center gap-2 rounded-md px-1.5 py-1 hover:bg-muted/60">
      <Icon
        name="target"
        size={12}
        className="shrink-0 text-muted-foreground"
      />
      <span className="min-w-0 flex-1 truncate text-sm font-medium" title={label}>
        {label}
      </span>
      <span className="hidden shrink-0 text-xs text-muted-foreground sm:inline">
        needs at
      </span>
      <LevelPicker
        value={link.required_level || 1}
        ariaLabel={`Required level for ${label}`}
        className="shrink-0"
        onChange={(level) => onLevelChange(link, level)}
      />
      <Button
        variant="ghost"
        size="icon"
        className="size-7 shrink-0 text-muted-foreground hover:text-destructive"
        disabled={busy}
        onClick={() => onRemove(link)}
        aria-label={`Remove ${label}`}
        title={`Remove ${label}`}
      >
        <Icon name="trash" size={13} />
      </Button>
    </div>
  );
}

function AspectWeightRow({ row, index, label, sharedWith, busy, onChange, onRemove }) {
  const pct = Math.round((Number(row.weight) || 0) * 100);
  return (
    <li className="px-3 py-2">
      <div className="flex items-center gap-2">
        <span
          className="min-w-0 flex-1 truncate text-sm font-medium"
          title={label}
        >
          {label}
        </span>
        {sharedWith && (
          <Badge
            variant="outline"
            className="shrink-0"
            title={`Also an aspect of: ${sharedWith.join(", ")}`}
          >
            shared
          </Badge>
        )}
        <Input
          className="h-7 w-20 text-right"
          type="number"
          min="0"
          max="1"
          step="0.05"
          value={row.weight}
          disabled={busy}
          onChange={(event) => onChange(index, event.target.value)}
          aria-label={`Weight for ${label}`}
        />
        <span className="w-10 text-right text-xs tabular-nums text-muted-foreground">
          {pct}%
        </span>
        <Button
          variant="ghost"
          size="icon"
          className="size-7 text-muted-foreground hover:text-destructive"
          disabled={busy}
          onClick={() => onRemove(index)}
          aria-label={`Remove ${label}`}
          title={`Remove ${label}`}
        >
          <Icon name="trash" size={13} />
        </Button>
      </div>
      <div className="mt-1 h-1 w-full overflow-hidden rounded-full bg-muted">
        <div
          className="h-full rounded-full bg-primary/70"
          style={{ width: `${Math.min(100, pct)}%` }}
        />
      </div>
    </li>
  );
}

export default function SkillGraphEditor({ session }) {
  const [mode, setMode] = useState("aspects"); // aspects | links
  const [skills, setSkills] = useState([]);
  const [graph, setGraph] = useState({ aspects: [], shared: {} });
  const [links, setLinks] = useState([]);
  const [selectedKey, setSelectedKey] = useState("");
  const [skillQuery, setSkillQuery] = useState("");

  // Aspects state
  const [newAspect, setNewAspect] = useState("");
  const [rowOverrides, setRowOverrides] = useState({});
  const [savingAspects, setSavingAspects] = useState(false);

  // Links state
  const [newLinkKey, setNewLinkKey] = useState("");
  const [newLevel, setNewLevel] = useState(1);
  const [pendingLink, setPendingLink] = useState(null);

  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  useToastMessages([
    ["error", error],
    ["success", success],
  ]);

  const loadSkillsAndLinks = async () => {
    const [skillResult, linkResult] = await Promise.all([
      supabase
        .from("skills")
        .select("id, skill_key, label, category")
        .order("label", { ascending: true }),
      supabase
        .from("skill_links")
        .select("source_skill_id, target_skill_id, kind, required_level"),
    ]);
    if (skillResult.error) throw skillResult.error;
    if (linkResult.error) throw linkResult.error;
    setSkills(skillResult.data || []);
    setLinks(linkResult.data || []);
  };

  const loadAspects = async () => {
    const loadedGraph = await apiGet("/aspects/graph", {
      accessToken: session?.access_token,
    }).catch(() => ({ aspects: [], shared: {} }));
    setGraph(loadedGraph);
  };

  useEffect(() => {
    let active = true;
    const timer = setTimeout(() => {
      Promise.all([loadSkillsAndLinks(), loadAspects()])
        .catch((err) => {
          if (active) setError(`Unable to load the skill graph: ${err.message}`);
        })
        .finally(() => {
          if (active) setLoading(false);
        });
    }, 0);
    return () => {
      active = false;
      clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  /* ---------- shared lookups ---------- */
  const skillById = useMemo(
    () => new Map(skills.map((s) => [s.id, s])),
    [skills],
  );
  const idByKey = useMemo(
    () => new Map(skills.map((s) => [s.skill_key, s.id])),
    [skills],
  );
  const labelOf = useMemo(() => {
    const map = Object.fromEntries(
      (skills || []).map((s) => [s.skill_key, s.label]),
    );
    return (key) => map[key] || key;
  }, [skills]);

  const selectedSkill = skills.find((s) => s.skill_key === selectedKey);

  const aspectsByParent = useMemo(
    () => new Map((graph.aspects || []).map((a) => [a.parent, a])),
    [graph],
  );
  const linkCountBySkill = useMemo(() => {
    const counts = new Map();
    links.forEach((l) => {
      counts.set(l.source_skill_id, (counts.get(l.source_skill_id) || 0) + 1);
      counts.set(l.target_skill_id, (counts.get(l.target_skill_id) || 0) + 1);
    });
    return counts;
  }, [links]);

  const filteredSkills = useMemo(() => {
    const q = skillQuery.trim().toLowerCase();
    return q
      ? skills.filter((s) =>
          `${s.label} ${s.skill_key}`.toLowerCase().includes(q),
        )
      : skills;
  }, [skills, skillQuery]);

  const flash = (message) => {
    setSuccess(message);
    setTimeout(() => setSuccess(""), 3500);
  };

  /* ---------- aspects logic (from AspectManagement) ---------- */
  const aspectRowsGraph = useMemo(() => {
    if (!selectedKey) return [];
    const entry = (graph.aspects || []).find((a) => a.parent === selectedKey);
    return (entry?.entries || []).map((e) => ({
      aspect: e.aspect,
      weight: e.weight,
    }));
  }, [selectedKey, graph]);
  const aspectRows = rowOverrides[selectedKey] ?? aspectRowsGraph;
  const setAspectRows = (updater) => {
    setRowOverrides((prev) => {
      const current = prev[selectedKey] ?? aspectRowsGraph;
      const next = typeof updater === "function" ? updater(current) : updater;
      return { ...prev, [selectedKey]: next };
    });
  };

  const aspectDirty = aspectRows.some((row, index) => {
    const saved = aspectRowsGraph[index];
    return (
      !saved ||
      saved.aspect !== row.aspect ||
      Number(saved.weight) !== Number(row.weight)
    );
  });
  const aspectValidation = validateAspectList(aspectRows);
  const aspectTotal = aspectRows.reduce(
    (sum, r) => sum + (Number(r.weight) || 0),
    0,
  );

  const addAspect = () => {
    if (!newAspect || aspectRows.some((r) => r.aspect === newAspect)) return;
    setAspectRows((prev) => [...prev, { aspect: newAspect, weight: 0.2 }]);
    setNewAspect("");
    setError("");
    setSuccess("");
  };

  const normalizeAspects = () => {
    const sum = aspectRows.reduce((s, r) => s + (Number(r.weight) || 0), 0);
    if (!(sum > 0)) return;
    setAspectRows((prev) =>
      prev.map((r) => ({
        ...r,
        weight: Math.round((Number(r.weight) / sum) * 10000) / 10000,
      })),
    );
  };

  /* Decision-model assist: Jev scores how important each aspect is to the
     parent, code normalizes to 1, the admin reviews before saving. */
  const suggestWeights = async () => {
    if (!selectedKey || aspectRows.length < 2) return;
    setBusy("suggest");
    setError("");
    try {
      const result = await apiPost(
        "/aspects/suggest-weights",
        { parent: selectedKey, aspects: aspectRows },
        { accessToken: session?.access_token },
      );
      const byAspect = Object.fromEntries(
        (result.suggestions || []).map((entry) => [
          entry.aspect,
          entry.weight,
        ]),
      );
      setAspectRows((prev) =>
        prev.map((row) => ({
          ...row,
          weight: byAspect[row.aspect] ?? row.weight,
        })),
      );
      flash(
        result.jev
          ? "Suggested weights applied to the draft - press Save aspects to keep them."
          : "Decision model unavailable - even weights applied to the draft.",
      );
    } catch (err) {
      setError(err.message || "Unable to suggest weights.");
    } finally {
      setBusy("");
    }
  };

  /* Undo a suggestion (or any weight edit): drop the local override so the
     saved weights from the server come back. Nothing is written until
     Save aspects. */
  const revertAspects = () => {
    setRowOverrides((prev) => {
      const next = { ...prev };
      delete next[selectedKey];
      return next;
    });
    setError("");
  };

  const saveAspects = async () => {
    if (aspectValidation) {
      setError(aspectValidation);
      return;
    }
    setSavingAspects(true);
    setError("");
    setSuccess("");
    try {
      await apiPost(
        "/aspects/define",
        { parent: selectedKey, aspects: aspectRows },
        { accessToken: session?.access_token },
      );
      await loadAspects();
      flash(
        `${labelOf(selectedKey)} now derives from ${aspectRows.length} aspect${aspectRows.length === 1 ? "" : "s"}.`,
      );
    } catch (err) {
      setError(err.message || "Unable to save aspects.");
    } finally {
      setSavingAspects(false);
    }
  };

  const removeParentAspects = async () => {
    if (!selectedKey) return;
    setSavingAspects(true);
    setError("");
    setSuccess("");
    try {
      const parentId = idByKey.get(selectedKey);
      if (parentId) {
        await supabase
          .from("skill_aspects")
          .delete()
          .eq("parent_skill_id", parentId);
      }
      await loadAspects();
      setRowOverrides((prev) => ({ ...prev, [selectedKey]: [] }));
      flash(`${labelOf(selectedKey)} is now a leaf skill (levels set directly).`);
    } catch (err) {
      setError(err.message || "Unable to remove aspects.");
    } finally {
      setSavingAspects(false);
    }
  };

  /* ---------- links logic (from SkillLinksManagement) ---------- */
  const selectedId = selectedSkill?.id;
  // Sorted by the other skill's label on purpose: the DB has no order, and
  // an UPDATE moves a row's physical position, so saving a level used to
  // reshuffle the list under the cursor.
  const outgoing = useMemo(
    () =>
      links
        .filter((l) => l.source_skill_id === selectedId)
        .sort((a, b) =>
          labelOf(a.target_skill_id).localeCompare(labelOf(b.target_skill_id)),
        ),
    [links, selectedId, labelOf],
  );
  const incoming = useMemo(
    () =>
      links
        .filter((l) => l.target_skill_id === selectedId)
        .sort((a, b) =>
          labelOf(a.source_skill_id).localeCompare(labelOf(b.source_skill_id)),
        ),
    [links, selectedId, labelOf],
  );

  const candidateSkillsForLinks = skills.filter(
    (s) => s.id !== selectedId && !outgoing.some((l) => l.target_skill_id === s.id),
  );

  const reloadLinks = async () => {
    const linkResult = await supabase
      .from("skill_links")
      .select("source_skill_id, target_skill_id, kind, required_level");
    if (linkResult.error) throw linkResult.error;
    setLinks(linkResult.data || []);
  };

  /* `requires` edges must keep the graph acyclic: the loader refuses to
     build a graph with a cycle, which would take the whole backend down.
     Reachability is checked before every write that introduces one. */
  const canReach = (startId, goalId) => {
    if (!startId || !goalId) return false;
    const stack = [startId];
    const seen = new Set();
    while (stack.length) {
      const current = stack.pop();
      if (current === goalId) return true;
      if (seen.has(current)) continue;
      seen.add(current);
      for (const link of links) {
        if (link.kind === "requires" && link.source_skill_id === current) {
          stack.push(link.target_skill_id);
        }
      }
    }
    return false;
  };

  const addLink = async () => {
    if (!selectedSkill || !newLinkKey) return;
    const targetId = idByKey.get(newLinkKey);
    if (!targetId) return;
    if (canReach(targetId, selectedSkill.id)) {
      setError(
        `Not added: ${labelOf(newLinkKey)} already depends on ${selectedSkill.label}, so this would create a cycle.`,
      );
      return;
    }
    setBusy("add-link");
    setError("");
    try {
      const { error: insertError } = await supabase
        .from("skill_links")
        .upsert(
          {
            source_skill_id: selectedSkill.id,
            target_skill_id: targetId,
            kind: "requires",
            required_level: newLevel,
          },
          { onConflict: "source_skill_id,target_skill_id" },
        );
      if (insertError) throw insertError;
      await reloadLinks();
      setNewLinkKey("");
      flash("Relationship added.");
    } catch (err) {
      setError(err.message || "Unable to add the relationship.");
    } finally {
      setBusy("");
    }
  };

  const updateLink = async (link, patch) => {
    setBusy(`link:${link.source_skill_id}:${link.target_skill_id}`);
    setError("");
    try {
      const { error: updateError } = await supabase
        .from("skill_links")
        .update(patch)
        .eq("source_skill_id", link.source_skill_id)
        .eq("target_skill_id", link.target_skill_id);
      if (updateError) throw updateError;
      await reloadLinks();
    } catch (err) {
      setError(err.message || "Unable to update the relationship.");
    } finally {
      setBusy("");
    }
  };

  const removeLink = async (link) => {
    setBusy(`link:${link.source_skill_id}:${link.target_skill_id}`);
    setError("");
    try {
      const { error: deleteError } = await supabase
        .from("skill_links")
        .delete()
        .eq("source_skill_id", link.source_skill_id)
        .eq("target_skill_id", link.target_skill_id);
      if (deleteError) throw deleteError;
      await reloadLinks();
      flash("Relationship removed.");
    } catch (err) {
      setError(err.message || "Unable to remove the relationship.");
    } finally {
      setBusy("");
    }
  };

  const aspectCandidates = skills.filter(
    (s) => s.skill_key !== selectedKey && !aspectRows.some((r) => r.aspect === s.skill_key),
  );

  if (loading)
    return (
      <LoadingState message="Loading skill graph…" variant="panes" className="my-1" />
    );

  const modeTabs = (
    <div className="flex rounded-lg bg-muted p-0.5" role="tablist" aria-label="Editor mode">
      {[
        ["aspects", "Aspects", "category"],
        ["links", "Relationships", "link"],
      ].map(([value, tabLabel, icon]) => (
        <button
          key={value}
          type="button"
          role="tab"
          aria-selected={mode === value}
          onClick={() => setMode(value)}
          className={cn(
            "flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-medium transition-colors",
            mode === value
              ? "bg-card text-foreground shadow-sm"
              : "text-muted-foreground hover:text-foreground",
          )}
        >
          <Icon name={icon} size={13} /> {tabLabel}
        </button>
      ))}
    </div>
  );

  return (
    <CollapsibleCard
      title="Skill graph editor"
      icon="graph"
      meta={
        selectedKey
          ? `· ${selectedSkill?.label}`
          : ""
      }
      actions={modeTabs}

      overlays={
        <>
            <AlertDialogContent
              aria-label="Confirm removal"
              isOpen={Boolean(pendingLink)}
              onOpenChange={(open) => !open && setPendingLink(null)}
            >
              <AlertDialogHeader>
                <AlertDialogTitle>Remove this relationship?</AlertDialogTitle>
                <AlertDialogDescription>
                  {pendingLink &&
                    `${labelOf(String(pendingLink.source_skill_id))} → ${labelOf(String(pendingLink.target_skill_id))} will be deleted. Skills that relied on it may unlock differently.`}
                </AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancel>Cancel</AlertDialogCancel>
                <AlertDialogAction
                  onPress={() => {
                    if (!pendingLink) return;
                    const link = pendingLink;
                    setPendingLink(null);
                    removeLink(link);
                  }}
                >
                  Remove
                </AlertDialogAction>
              </AlertDialogFooter>
            </AlertDialogContent>
        </>
      }
    >

      <div className="grid gap-4 px-6 py-5 lg:grid-cols-[260px_minmax(0,1fr)]">
        {/* Shared master list */}
        <div className="flex flex-col gap-2">
          <SearchInput
            value={skillQuery}
            onChange={setSkillQuery}
            placeholder="Search skills…"
            ariaLabel="Search skills"
            wrapperClassName="max-w-none"
          />
          <div
            className="max-h-[440px] overflow-y-auto rounded-lg border"
            role="listbox"
            aria-label="Skills"
          >
            {filteredSkills.map((s) => {
              const aspectEntry = aspectsByParent.get(s.skill_key);
              const linkCount = linkCountBySkill.get(s.id) || 0;
              const selected = s.skill_key === selectedKey;
              return (
                <button
                  key={s.skill_key}
                  type="button"
                  role="option"
                  aria-selected={selected}
                  onClick={() => setSelectedKey(s.skill_key)}
                  className={cn(
                    "flex w-full cursor-pointer items-center justify-between gap-2 px-3 py-2 text-left text-sm",
                    selected
                      ? "bg-primary/10 font-semibold text-primary"
                      : "hover:bg-muted/60",
                  )}
                >
                  <span className="min-w-0 truncate">{s.label}</span>
                  <span className="flex shrink-0 items-center gap-1">
                    {aspectEntry && (
                      <Badge variant="secondary" className="text-[10px]">
                        {aspectEntry.entries.length} aspect
                        {aspectEntry.entries.length === 1 ? "" : "s"}
                      </Badge>
                    )}
                    {linkCount > 0 && (
                      <Badge variant="outline" className="text-[10px]">
                        {linkCount}
                      </Badge>
                    )}
                  </span>
                </button>
              );
            })}
            {!filteredSkills.length && (
              <p className="px-3 py-4 text-sm text-muted-foreground">
                No skills match.
              </p>
            )}
          </div>
        </div>

        {/* Detail pane */}
        <div className="flex min-w-0 flex-col gap-4">
          {selectedSkill ? (
            mode === "aspects" ? (
              <>
                <div>
                  <h3 className="text-sm font-semibold">{selectedSkill.label}</h3>
                  <p className="text-xs text-muted-foreground">
                    {aspectRows.length
                      ? `${aspectRows.length} aspect${aspectRows.length === 1 ? "" : "s"} — level derives from the weighted average`
                      : "Leaf skill — levels are set directly"}
                  </p>
                </div>

                <div className="overflow-hidden rounded-lg border">
                  <div className="flex items-center gap-3 bg-muted/50 px-3 py-1.5 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                    <span className="min-w-0 flex-1">Aspect</span>
                    <span className="w-44 shrink-0 text-right">Weight</span>
                  </div>

                  {aspectRows.length ? (
                    <ul>
                      {aspectRows.map((row, index) => (
                        <AspectWeightRow
                          key={row.aspect}
                          row={row}
                          index={index}
                          label={labelOf(row.aspect)}
                          sharedWith={
                            graph.shared?.[row.aspect]?.length > 1
                              ? graph.shared[row.aspect]
                                  .filter((parent) => parent !== selectedKey)
                                  .map(labelOf)
                              : null
                          }
                          busy={savingAspects}
                          onChange={(rowIndex, weight) =>
                            setAspectRows((prev) =>
                              prev.map((candidate, i) =>
                                i === rowIndex
                                  ? { ...candidate, weight }
                                  : candidate,
                              ),
                            )
                          }
                          onRemove={(rowIndex) =>
                            setAspectRows((prev) =>
                              prev.filter((_, i) => i !== rowIndex),
                            )
                          }
                        />
                      ))}
                    </ul>
                  ) : (
                    <p className="px-3 py-3 text-sm text-muted-foreground">
                      No aspects yet, add sub-skills below. Saving with no
                      aspects keeps {labelOf(selectedKey)} as a leaf skill.
                    </p>
                  )}

                  <div className="flex flex-wrap items-center justify-between gap-2 bg-muted/30 px-3 py-2">
                    {aspectRows.length ? (
                      <Badge variant={aspectValidation ? "destructive" : "success"}>
                        Total: {aspectTotal.toFixed(3)} / 1.000
                      </Badge>
                    ) : (
                      <span className="text-xs text-muted-foreground">
                        Leaf skill, no weighted aspects
                      </span>
                    )}
                    {aspectValidation && aspectRows.length > 0 && (
                      <span className="text-xs text-destructive">
                        {aspectValidation}
                      </span>
                    )}
                    <div className="flex items-center gap-1">
                      {aspectDirty && (
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={revertAspects}
                          title="Throw away local weight edits and show the saved values again"
                        >
                          Revert
                        </Button>
                      )}
                      {aspectRows.length > 1 && (
                        <Button
                          variant="ghost"
                          size="sm"
                          disabled={busy === "suggest"}
                          onClick={suggestWeights}
                          title="Let the decision model rank how important each aspect is"
                        >
                          {busy === "suggest" ? (
                            "Suggesting…"
                          ) : (
                            <>
                              <Icon name="sparkles" size={12} /> Suggest
                              weights
                            </>
                          )}
                        </Button>
                      )}
                      {aspectRows.length > 0 && (
                        <Button variant="ghost" size="sm" onClick={normalizeAspects}>
                          Normalize to 1
                        </Button>
                      )}
                    </div>
                  </div>
                </div>

                <div className="flex flex-wrap items-end gap-2">
                  <div className="grid min-w-[220px] flex-1 gap-1.5">
                    <Label>Add aspect</Label>
                    <Select
                      selectedKey={newAspect || null}
                      onSelectionChange={(k) => setNewAspect(String(k))}
                      aria-label="Add aspect"
                    >
                      <SelectTrigger>
                        <SelectValue placeholder="Select a skill…" />
                      </SelectTrigger>
                      <SelectContent>
                        {aspectCandidates.map((s) => (
                          <SelectItem key={s.skill_key} id={s.skill_key}>
                            {s.label}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </div>
                  <Button
                    variant="outline"
                    onClick={addAspect}
                    disabled={!newAspect}
                  >
                    <Icon name="plus" size={13} /> Add
                  </Button>
                </div>

                <div className="flex flex-wrap gap-2">
                  <Button
                    onClick={saveAspects}
                    disabled={savingAspects || Boolean(aspectValidation)}
                  >
                    {savingAspects ? "Saving…" : "Save aspects"}
                  </Button>
                  {aspectRows.length > 0 && (
                    <Button
                      variant="outline"
                      onClick={removeParentAspects}
                      disabled={savingAspects}
                    >
                      Remove all (make leaf)
                    </Button>
                  )}
                </div>
              </>
            ) : (
              <>
                <div>
                  <h3 className="text-sm font-semibold">{selectedSkill.label}</h3>
                  <p className="text-xs text-muted-foreground">
                    {outgoing.length} outgoing · {incoming.length} incoming
                    relationship{outgoing.length + incoming.length === 1 ? "" : "s"}
                  </p>
                </div>

                <div className="overflow-hidden rounded-lg border">
                  <div className="flex items-center justify-between gap-3 bg-muted/50 px-3 py-1.5">
                    <span className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                      This skill requires
                    </span>
                    <span className="text-[11px] text-muted-foreground">
                      {outgoing.length} outgoing
                    </span>
                  </div>
                  {outgoing.length ? (
                    <div className="grid grid-cols-1 gap-x-5 px-2 py-1.5 sm:grid-cols-2">
                      {outgoing.map((link) => (
                        <RelationshipRow
                          key={`${link.source_skill_id}->${link.target_skill_id}`}
                          link={link}
                          other={skillById.get(link.target_skill_id)}
                          direction="out"
                          busy={
                            busy ===
                            `link:${link.source_skill_id}:${link.target_skill_id}`
                          }
                          onLevelChange={(row, level) =>
                            updateLink(row, {
                              kind: "requires",
                              required_level: level,
                            })
                          }
                          onRemove={(row) => setPendingLink(row)}
                        />
                      ))}
                    </div>
                  ) : (
                    <p className="px-3 py-3 text-sm text-muted-foreground">
                      No requirements yet — add the skills someone needs first.
                    </p>
                  )}
                </div>

                {incoming.length > 0 && (
                  <div className="overflow-hidden rounded-lg border">
                    <div className="flex items-center justify-between gap-3 bg-muted/50 px-3 py-1.5">
                      <span className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                        Required by
                      </span>
                      <span className="text-[11px] text-muted-foreground">
                        {incoming.length} incoming
                      </span>
                    </div>
                    <div className="grid grid-cols-1 gap-x-5 px-2 py-1.5 sm:grid-cols-2">
                      {incoming.map((link) => (
                        <RelationshipRow
                          key={`${link.source_skill_id}->${link.target_skill_id}`}
                          link={link}
                          other={skillById.get(link.source_skill_id)}
                          direction="in"
                        />
                      ))}
                    </div>
                  </div>
                )}

                <div className="rounded-lg border bg-muted/30 p-3">
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <span className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                      Add relationship
                    </span>
                  </div>
                  <div className="mt-2 flex flex-wrap items-end gap-2">
                    <div className="grid min-w-[220px] flex-1 gap-1.5">
                      <Label htmlFor="link-target">Skill</Label>
                      <Select
                        selectedKey={newLinkKey || null}
                        onSelectionChange={(k) => setNewLinkKey(String(k))}
                        aria-label="Target skill"
                      >
                        <SelectTrigger id="link-target">
                          <SelectValue placeholder="Select a skill…" />
                        </SelectTrigger>
                        <SelectContent>
                          {candidateSkillsForLinks.map((s) => (
                            <SelectItem key={s.skill_key} id={s.skill_key}>
                              {s.label}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    </div>
                    <div className="grid gap-1.5">
                      <Label>Level</Label>
                      <LevelPicker
                        value={newLevel}
                        onChange={setNewLevel}
                        ariaLabel="Required level"
                      />
                    </div>
                    <Button
                      variant="outline"
                      onClick={addLink}
                      disabled={!newLinkKey || busy === "add-link"}
                    >
                      <Icon name="plus" size={13} /> Add
                    </Button>
                  </div>
                </div>
              </>
            )
          ) : (
            <EmptyState className="min-h-[320px] flex-1">
              <strong>Select a skill</strong>
              Pick a skill on the left to edit its aspects or relationships.
            </EmptyState>
          )}

        </div>
      </div>

    </CollapsibleCard>
  );
}
