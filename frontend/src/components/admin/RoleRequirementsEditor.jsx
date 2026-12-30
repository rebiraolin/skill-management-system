import { useEffect, useMemo, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectTrigger,
  SelectValue,
  SelectContent,
  SelectItem,
} from "@/components/ui/select";
import {
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
} from "@/components/ui/dropdown-menu";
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
import LevelPicker from "../common/LevelPicker";
import CollapsibleCard from "../common/CollapsibleCard";
import LoadingState from "../common/LoadingState";
import { useToastMessages } from "../common/toast";
import { supabase } from "../../lib/supabaseClient";
import { cleanRole } from "../../lib/text";

/* Role requirements editor — deliberately NOT the master-detail pattern
   used by the skill graph editor, because the mental model is different:
   you pick ONE role from a dropdown and shape its checklist. Layout:
   header (role dropdown + create) -> add row -> grouped requirement table.
   Skills without a category land in "Other". */

function normalizeKey(value) {
  return String(value || "")
    .trim()
    .toLowerCase()
    .replace(/\s+/g, "-");
}

/* Unique group key for a new stack (the column is unique per role).
   Module scope so the component body stays pure. */
function newStackKey() {
  return `stack-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`;
}

/* Flatten the three stack tables into the shape the UI renders:
   [{ id, role_id, group_label, options: [{ id, label, skills: [...] }] }] */
function buildStacks(groups, options, optionSkills) {
  const skillsByOption = new Map();
  for (const row of optionSkills) {
    if (!skillsByOption.has(row.option_id))
      skillsByOption.set(row.option_id, []);
    skillsByOption.get(row.option_id).push(row);
  }
  const optionsByGroup = new Map();
  for (const option of options) {
    if (!optionsByGroup.has(option.group_id))
      optionsByGroup.set(option.group_id, []);
    optionsByGroup.get(option.group_id).push({
      id: option.id,
      label: option.label,
      sort_order: option.sort_order ?? 0,
      skills: (skillsByOption.get(option.id) || []).map((row) => ({
        skill_id: row.skill_id,
        required_level: row.required_level,
      })),
    });
  }
  return groups
    .map((group) => ({
      id: group.id,
      role_id: group.role_id,
      group_key: group.group_key,
      group_label: group.group_label,
      options: (optionsByGroup.get(group.id) || []).sort(
        (a, b) => a.sort_order - b.sort_order,
      ),
    }))
    .sort((a, b) => a.group_label.localeCompare(b.group_label));
}

export default function RoleRequirementsEditor({ onRolesChanged }) {
  const [roles, setRoles] = useState([]);
  const [skills, setSkills] = useState([]);
  const [requirements, setRequirements] = useState([]);
  // Alternative stacks: [{ id, group_label, options: [{ id, label, skills }] }]
  const [stacks, setStacks] = useState([]);
  const [selectedRoleId, setSelectedRoleId] = useState("");
  const [pendingLevel, setPendingLevel] = useState(3);
  const [createOpen, setCreateOpen] = useState(false);
  const [newRole, setNewRole] = useState({ name: "", role_key: "" });
  const [renaming, setRenaming] = useState(null);
  const [pendingDelete, setPendingDelete] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  useToastMessages([
    ["error", error],
    ["success", success],
  ]);

  const reload = async () => {
    const [
      roleResult,
      skillResult,
      reqResult,
      groupResult,
      optionResult,
      optionSkillResult,
    ] = await Promise.all([
      supabase
        .from("roles")
        .select("id, role_key, name, is_active")
        .order("name", { ascending: true }),
      supabase
        .from("skills")
        .select("id, skill_key, label, category")
        .order("label", { ascending: true }),
      supabase
        .from("role_requirements")
        .select("role_id, skill_id, required_level"),
      supabase
        .from("role_alternative_groups")
        .select("id, role_id, group_key, group_label"),
      supabase
        .from("role_alternative_options")
        .select("id, group_id, label, sort_order"),
      supabase
        .from("role_alternative_option_skills")
        .select("option_id, skill_id, required_level"),
    ]);
    if (roleResult.error) throw roleResult.error;
    if (skillResult.error) throw skillResult.error;
    if (reqResult.error) throw reqResult.error;
    if (groupResult.error) throw groupResult.error;
    if (optionResult.error) throw optionResult.error;
    if (optionSkillResult.error) throw optionSkillResult.error;
    setRoles((roleResult.data || []).map(cleanRole));
    setSkills(skillResult.data || []);
    setRequirements(reqResult.data || []);
    setStacks(
      buildStacks(
        groupResult.data || [],
        optionResult.data || [],
        optionSkillResult.data || [],
      ),
    );
    return roleResult.data || [];
  };

  useEffect(() => {
    let active = true;
    const timer = setTimeout(() => {
      reload()
        .then((loadedRoles) => {
          if (active && !selectedRoleId && loadedRoles.length) {
            setSelectedRoleId(loadedRoles[0].id);
          }
        })
        .catch((err) => {
          if (active) setError(`Unable to load roles: ${err.message}`);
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

  const skillById = useMemo(
    () => new Map(skills.map((s) => [s.id, s])),
    [skills],
  );
  const selectedRole = roles.find((r) => r.id === selectedRoleId);
  const reqsForRole = useMemo(
    () => requirements.filter((r) => r.role_id === selectedRoleId),
    [requirements, selectedRoleId],
  );

  /* Requirements grouped by the skill's category, "Other" last. */
  const grouped = useMemo(() => {
    const byCategory = new Map();
    reqsForRole.forEach((req) => {
      const category = skillById.get(req.skill_id)?.category || "Other";
      if (!byCategory.has(category)) byCategory.set(category, []);
      byCategory.get(category).push(req);
    });
    return [...byCategory.entries()]
      .sort(([a], [b]) =>
        a === "Other" ? 1 : b === "Other" ? -1 : a.localeCompare(b),
      )
      .map(([category, rows]) => ({
        category,
        rows: rows.sort((a, b) =>
          (skillById.get(a.skill_id)?.label || "").localeCompare(
            skillById.get(b.skill_id)?.label || "",
          ),
        ),
      }));
  }, [reqsForRole, skillById]);

  /* Only this role's stacks, plus flat targets for the "move to stack" menu. */
  const stacksForRole = useMemo(
    () => stacks.filter((stack) => stack.role_id === selectedRoleId),
    [stacks, selectedRoleId],
  );
  const stackTargets = useMemo(
    () =>
      stacksForRole.flatMap((stack) =>
        stack.options.map((option) => ({
          key: option.id,
          label: `${stack.group_label} · ${option.label}`,
        })),
      ),
    [stacksForRole],
  );

  /* Combobox results: what the add row offers right now. */
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  // The skill chosen from the list is STAGED, never saved on click: the
  // level is confirmed explicitly with the Add button (or Enter).
  const [stagedSkill, setStagedSkill] = useState(null);
  const addBoxRef = useRef(null);
  const takenIds = useMemo(
    () => new Set(reqsForRole.map((r) => r.skill_id)),
    [reqsForRole],
  );
  const matches = useMemo(() => {
    const q = query.trim().toLowerCase();
    return skills
      .filter((s) => !takenIds.has(s.id))
      .filter((s) =>
        q ? `${s.label} ${s.skill_key}`.toLowerCase().includes(q) : true,
      )
      .slice(0, 7);
  }, [skills, takenIds, query]);

  useEffect(() => {
    const onOutside = (event) => {
      if (!addBoxRef.current?.contains(event.target)) setOpen(false);
    };
    document.addEventListener("mousedown", onOutside);
    return () => document.removeEventListener("mousedown", onOutside);
  }, []);

  const flash = (message) => {
    setSuccess(message);
    setTimeout(() => setSuccess(""), 3500);
  };

  const stageSkill = (skill) => {
    setStagedSkill(skill);
    setQuery(skill.label);
    setOpen(false);
  };

  const addStaged = () => {
    if (stagedSkill) addRequirement(stagedSkill.id);
  };

  const createRole = async (event) => {
    event.preventDefault();
    const name = newRole.name.trim();
    const roleKey = normalizeKey(newRole.role_key || newRole.name);
    if (!name || !roleKey) return;
    setBusy("create");
    setError("");
    try {
      const { data, error: insertError } = await supabase
        .from("roles")
        .insert({ name, role_key: roleKey, is_active: true })
        .select("id, role_key, name, is_active")
        .single();
      if (insertError) throw insertError;
      setRoles((current) =>
        [...current, data].sort((a, b) => a.name.localeCompare(b.name)),
      );
      setSelectedRoleId(data.id);
      setCreateOpen(false);
      setNewRole({ name: "", role_key: "" });
      flash(`${data.name} was created.`);
      onRolesChanged?.();
    } catch (err) {
      setError(err.message || "Unable to create the role.");
    } finally {
      setBusy("");
    }
  };

  const renameRole = async () => {
    if (!renaming?.name.trim()) return;
    setBusy(`rename:${renaming.id}`);
    setError("");
    try {
      const { data, error: updateError } = await supabase
        .from("roles")
        .update({ name: renaming.name.trim() })
        .eq("id", renaming.id)
        .select("id, role_key, name, is_active")
        .single();
      if (updateError) throw updateError;
      setRoles((current) =>
        current
          .map((r) => (r.id === data.id ? data : r))
          .sort((a, b) => a.name.localeCompare(b.name)),
      );
      setRenaming(null);
      flash("Role renamed.");
      onRolesChanged?.();
    } catch (err) {
      setError(err.message || "Unable to rename the role.");
    } finally {
      setBusy("");
    }
  };

  const deleteRole = async () => {
    const role = pendingDelete;
    if (!role) return;
    setPendingDelete(null);
    setBusy(`delete:${role.id}`);
    setError("");
    try {
      const { error: deleteError } = await supabase
        .from("roles")
        .delete()
        .eq("id", role.id);
      if (deleteError) throw deleteError;
      const remaining = roles.filter((r) => r.id !== role.id);
      setRoles(remaining);
      setRequirements((current) =>
        current.filter((r) => r.role_id !== role.id),
      );
      if (selectedRoleId === role.id) {
        setSelectedRoleId(remaining[0]?.id || "");
      }
      flash(`${role.name} was deleted.`);
      onRolesChanged?.();
    } catch (err) {
      setError(err.message || "Unable to delete the role.");
    } finally {
      setBusy("");
    }
  };

  const addRequirement = async (skillId) => {
    if (!selectedRole || !skillId || takenIds.has(skillId)) return;
    setBusy(`add:${skillId}`);
    setError("");
    setOpen(false);
    try {
      const { error: upsertError } = await supabase
        .from("role_requirements")
        .upsert(
          {
            role_id: selectedRole.id,
            skill_id: skillId,
            required_level: pendingLevel,
          },
          { onConflict: "role_id,skill_id" },
        );
      if (upsertError) throw upsertError;
      await reload();
      setQuery("");
      setStagedSkill(null);
      flash(
        `${skillById.get(skillId)?.label || "Skill"} must be level ${pendingLevel}+.`,
      );
    } catch (err) {
      setError(err.message || "Unable to add the requirement.");
    } finally {
      setBusy("");
    }
  };

  const updateRequirement = async (skillId, requiredLevel) => {
    if (!selectedRole) return;
    setBusy(`req:${skillId}`);
    setError("");
    try {
      const { error: updateError } = await supabase
        .from("role_requirements")
        .update({ required_level: requiredLevel })
        .eq("role_id", selectedRole.id)
        .eq("skill_id", skillId);
      if (updateError) throw updateError;
      await reload();
    } catch (err) {
      setError(err.message || "Unable to update the requirement.");
    } finally {
      setBusy("");
    }
  };

  const removeRequirement = async (skillId) => {
    if (!selectedRole) return;
    setBusy(`req:${skillId}`);
    setError("");
    try {
      const { error: deleteError } = await supabase
        .from("role_requirements")
        .delete()
        .eq("role_id", selectedRole.id)
        .eq("skill_id", skillId);
      if (deleteError) throw deleteError;
      await reload();
    } catch (err) {
      setError(err.message || "Unable to remove the requirement.");
    } finally {
      setBusy("");
    }
  };

  /* ---- stack choices ------------------------------------------------
     A stack group holds options; an employee satisfies the role with ONE
     option. Skills move freely between Required and a stack - the parse
     proposes the split, the admin owns it. */

  const createStackOption = async () => {
    const { data: group, error: groupError } = await supabase
      .from("role_alternative_groups")
      .insert({
        role_id: selectedRoleId,
        group_key: newStackKey(),
        group_label: `Stack choice ${stacksForRole.length + 1}`,
      })
      .select("id")
      .single();
    if (groupError) throw groupError;
    const { data: option, error: optionError } = await supabase
      .from("role_alternative_options")
      .insert({ group_id: group.id, label: "Option 1", sort_order: 0 })
      .select("id")
      .single();
    if (optionError) throw optionError;
    return option.id;
  };

  const createStack = async () => {
    if (!selectedRole) return;
    setBusy("stack:new");
    setError("");
    try {
      await createStackOption();
      await reload();
      flash("Stack choice created — move skills into it from Required.");
    } catch (err) {
      setError(err.message || "Unable to create the stack.");
    } finally {
      setBusy("");
    }
  };

  const moveRequiredToStack = async (skillId, optionId, level) => {
    if (!selectedRole) return;
    setBusy(`stackmove:${skillId}`);
    setError("");
    try {
      const target =
        optionId === "__new__" ? await createStackOption() : optionId;
      const { error: removeError } = await supabase
        .from("role_requirements")
        .delete()
        .eq("role_id", selectedRole.id)
        .eq("skill_id", skillId);
      if (removeError) throw removeError;
      const { error: insertError } = await supabase
        .from("role_alternative_option_skills")
        .upsert(
          { option_id: target, skill_id: skillId, required_level: level },
          { onConflict: "option_id,skill_id" },
        );
      if (insertError) throw insertError;
      await reload();
      flash(`${skillById.get(skillId)?.label || "Skill"} moved into a stack.`);
    } catch (err) {
      setError(err.message || "Unable to move the skill.");
    } finally {
      setBusy("");
    }
  };

  const moveStackSkillToRequired = async (optionId, skillId, level) => {
    if (!selectedRole) return;
    setBusy(`stackmove:${skillId}`);
    setError("");
    try {
      const { error: removeError } = await supabase
        .from("role_alternative_option_skills")
        .delete()
        .eq("option_id", optionId)
        .eq("skill_id", skillId);
      if (removeError) throw removeError;
      const { error: insertError } = await supabase
        .from("role_requirements")
        .upsert(
          {
            role_id: selectedRole.id,
            skill_id: skillId,
            required_level: level,
          },
          { onConflict: "role_id,skill_id" },
        );
      if (insertError) throw insertError;
      await reload();
      flash(
        `${skillById.get(skillId)?.label || "Skill"} is now required for everyone.`,
      );
    } catch (err) {
      setError(err.message || "Unable to move the skill.");
    } finally {
      setBusy("");
    }
  };

  const updateStackLevel = async (optionId, skillId, level) => {
    setBusy(`stacklvl:${optionId}:${skillId}`);
    setError("");
    try {
      const { error: updateError } = await supabase
        .from("role_alternative_option_skills")
        .update({ required_level: level })
        .eq("option_id", optionId)
        .eq("skill_id", skillId);
      if (updateError) throw updateError;
      await reload();
    } catch (err) {
      setError(err.message || "Unable to update the level.");
    } finally {
      setBusy("");
    }
  };

  const removeStackSkill = async (optionId, skillId) => {
    setBusy(`stacklvl:${optionId}:${skillId}`);
    setError("");
    try {
      const { error: deleteError } = await supabase
        .from("role_alternative_option_skills")
        .delete()
        .eq("option_id", optionId)
        .eq("skill_id", skillId);
      if (deleteError) throw deleteError;
      await reload();
    } catch (err) {
      setError(err.message || "Unable to remove the skill.");
    } finally {
      setBusy("");
    }
  };

  if (loading)
    return (
      <LoadingState message="Loading roles…" variant="rows" className="my-1" />
    );

  const actions = (
    <>
      {/* Role selector row: the one decision up front. */}
      <Select
        selectedKey={selectedRoleId || null}
        onSelectionChange={(key) => setSelectedRoleId(String(key))}
        aria-label="Role"
      >
        <SelectTrigger className="h-8 w-[220px]">
          <SelectValue placeholder="Select a role…" />
        </SelectTrigger>
        <SelectContent>
          {roles.map((role) => (
            <SelectItem key={role.id} id={role.id}>
              {role.name}
              {!role.is_active ? " (inactive)" : ""}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      <Button
        variant="outline"
        size="sm"
        disabled={!selectedRole}
        onClick={() =>
          setRenaming({ id: selectedRole.id, name: selectedRole.name })
        }
      >
        <Icon name="edit" size={11} /> Rename
      </Button>
      <Button
        variant="outline"
        size="sm"
        disabled={!selectedRole || busy === `delete:${selectedRole.id}`}
        onClick={() => setPendingDelete(selectedRole)}
      >
        <Icon name="trash" size={11} /> Delete
      </Button>
      <Button size="sm" onClick={() => setCreateOpen(true)}>
        <Icon name="plus" size={12} /> New role
      </Button>
    </>
  );

  return (
    <CollapsibleCard
      title="Role requirements"
      icon="role"
      meta={
        selectedRole
          ? `· ${reqsForRole.length} required${
              stacksForRole.length
                ? ` · ${stacksForRole.length} stack${
                    stacksForRole.length === 1 ? "" : "s"
                  }`
                : ""
            }`
          : ""
      }
      actions={actions}

      overlays={
        <>
          {/* Create role dialog */}
          {createOpen && (
            <DialogContent
              isOpen
              onOpenChange={(open) => !open && setCreateOpen(false)}
              className="max-w-[440px]"
            >
              <DialogHeader>
                <DialogTitle>Create role</DialogTitle>
              </DialogHeader>
              <form className="grid gap-3" onSubmit={createRole}>
                <div className="grid gap-1.5">
                  <Label htmlFor="new-role-name">Role name</Label>
                  <Input
                    id="new-role-name"
                    value={newRole.name}
                    onChange={(event) =>
                      setNewRole((c) => ({ ...c, name: event.target.value }))
                    }
                    placeholder="Backend Engineer"
                    required
                    autoFocus
                  />
                </div>
                <div className="grid gap-1.5">
                  <Label htmlFor="new-role-key">
                    Role key{" "}
                    <span className="text-xs text-muted-foreground">
                      (optional — derived from the name)
                    </span>
                  </Label>
                  <Input
                    id="new-role-key"
                    value={newRole.role_key}
                    onChange={(event) =>
                      setNewRole((c) => ({
                        ...c,
                        role_key: event.target.value,
                      }))
                    }
                    placeholder="backend-engineer"
                  />
                </div>
                <DialogFooter>
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() => setCreateOpen(false)}
                    disabled={busy === "create"}
                  >
                    Cancel
                  </Button>
                  <Button type="submit" disabled={busy === "create"}>
                    {busy === "create" ? "Creating…" : "Create role"}
                  </Button>
                </DialogFooter>
              </form>
            </DialogContent>
          )}

          {/* Rename dialog */}
          {renaming && (
            <DialogContent
              isOpen
              onOpenChange={(open) => !open && setRenaming(null)}
              className="max-w-[400px]"
            >
              <DialogHeader>
                <DialogTitle>Rename role</DialogTitle>
              </DialogHeader>
              <div className="grid gap-3">
                <div className="grid gap-1.5">
                  <Label htmlFor="rename-role">Role name</Label>
                  <Input
                    id="rename-role"
                    value={renaming.name}
                    onChange={(event) =>
                      setRenaming((c) => ({ ...c, name: event.target.value }))
                    }
                    autoFocus
                  />
                </div>
                <DialogFooter>
                  <Button variant="outline" onClick={() => setRenaming(null)}>
                    Cancel
                  </Button>
                  <Button
                    onClick={renameRole}
                    disabled={busy === `rename:${renaming.id}`}
                  >
                    {busy === `rename:${renaming.id}` ? "Saving…" : "Save"}
                  </Button>
                </DialogFooter>
              </div>
            </DialogContent>
          )}

          {/* Delete role confirmation */}
          <AlertDialogContent
            aria-label="Confirm role deletion"
            isOpen={Boolean(pendingDelete)}
            onOpenChange={(open) => !open && setPendingDelete(null)}
          >
            <AlertDialogHeader>
              <AlertDialogTitle>
                Delete role “{pendingDelete?.name}”?
              </AlertDialogTitle>
              <AlertDialogDescription>
                Its required skills are removed with it. Employees targeting
                this role will need to pick another. This cannot be undone.
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel>Cancel</AlertDialogCancel>
              <AlertDialogAction
                slot="close"
                onPress={() => pendingDelete && deleteRole()}
              >
                Delete role
              </AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </>
      }
    >
      {!roles.length ? (
        <div className="flex flex-col items-center gap-3 px-6 py-10 text-center">
          <p className="text-sm text-muted-foreground">
            No roles yet. Create the first one to define its required skills.
          </p>
          <Button size="sm" onClick={() => setCreateOpen(true)}>
            <Icon name="plus" size={12} /> New role
          </Button>
        </div>
      ) : (
        selectedRole && (
          <div className="flex flex-col gap-3 px-6 py-4">
            {/* Add requirement: combobox + level, one row. Pick a level
                FIRST, then search and click the skill. */}
            <div className="rounded-lg border bg-muted/30 p-3">
              <div className="flex flex-wrap items-end gap-2">
                <div className="relative min-w-[240px] flex-1" ref={addBoxRef}>
                  <Label htmlFor="add-req-input" className="mb-1.5 block">
                    Add a required skill
                  </Label>
                  <Input
                    id="add-req-input"
                    value={query}
                    onChange={(event) => {
                      setQuery(event.target.value);
                      setStagedSkill(null);
                      setOpen(true);
                    }}
                    onFocus={() => setOpen(true)}
                    onKeyDown={(event) => {
                      if (event.key === "Enter") {
                        event.preventDefault();
                        if (stagedSkill) addStaged();
                        else if (matches.length) stageSkill(matches[0]);
                      }
                      if (event.key === "Escape") setOpen(false);
                    }}
                    placeholder="Search skills by name…"
                    autoComplete="off"
                    role="combobox"
                    aria-expanded={open}
                    aria-controls="add-req-list"
                  />
                  {open && matches.length > 0 && (
                    <ul
                      id="add-req-list"
                      role="listbox"
                      className="absolute z-30 mt-1 max-h-[240px] w-full overflow-y-auto rounded-lg border bg-popover shadow-lg"
                    >
                      {matches.map((skill) => (
                        <li key={skill.id}>
                          <button
                            type="button"
                            role="option"
                            aria-selected={stagedSkill?.id === skill.id}
                            onClick={() => stageSkill(skill)}
                            className="flex w-full items-center justify-between gap-3 px-3 py-2 text-left text-sm hover:bg-accent"
                          >
                            <span className="min-w-0 truncate font-medium">
                              {skill.label}
                            </span>
                            <span className="shrink-0 text-xs text-muted-foreground">
                              {skill.category || "Other"}
                            </span>
                          </button>
                        </li>
                      ))}
                    </ul>
                  )}
                  {open && query.trim() && !matches.length && (
                    <p className="absolute z-30 mt-1 w-full rounded-lg border bg-popover px-3 py-2.5 text-xs text-muted-foreground shadow-lg">
                      No skills match “{query.trim()}”. Create it in the Skills
                      tab first.
                    </p>
                  )}
                </div>
                <div>
                  <Label className="mb-1.5 block">Level needed</Label>
                  <LevelPicker
                    value={pendingLevel}
                    onChange={setPendingLevel}
                    ariaLabel="Level for the next added skill"
                  />
                </div>
                <Button
                  size="sm"
                  disabled={
                    !stagedSkill ||
                    takenIds.has(stagedSkill.id) ||
                    busy === `add:${stagedSkill?.id}`
                  }
                  onClick={addStaged}
                  title={
                    stagedSkill
                      ? `Add ${stagedSkill.label} at level ${pendingLevel}+`
                      : "Pick a skill first"
                  }
                >
                  <Icon name="plus" size={12} /> Add
                </Button>
              </div>
            </div>

            {/* Requirements grouped by category. */}
            {grouped.length ? (
              <div className="flex flex-col gap-3">
                {grouped.map(({ category, rows }) => (
                  <div
                    key={category}
                    className="overflow-hidden rounded-lg border"
                  >
                    <div className="flex items-center gap-2 bg-muted/50 px-3 py-1.5">
                      <span className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                        {category}
                      </span>
                      <span className="text-[11px] text-muted-foreground">
                        · {rows.length}
                      </span>
                    </div>
                    <div className="grid grid-cols-1 gap-x-5 px-2 py-1.5 sm:grid-cols-2">
                      {rows.map((req) => {
                        const skill = skillById.get(req.skill_id);
                        return (
                          <div
                            key={req.skill_id}
                            className="flex min-w-0 items-center gap-2 rounded-md px-1.5 py-1 hover:bg-muted/60"
                          >
                            <span
                              className="min-w-0 flex-1 truncate text-sm font-medium"
                              title={skill?.label}
                            >
                              {skill?.label || "Unknown skill"}
                            </span>
                            <LevelPicker
                              value={req.required_level}
                              onChange={(level) =>
                                updateRequirement(req.skill_id, level)
                              }
                              disabled={busy === `req:${req.skill_id}`}
                              ariaLabel={`Required level for ${skill?.label}`}
                            />
                            <DropdownMenu>
                              <Button
                                variant="outline"
                                size="sm"
                                className="h-7 px-2 text-xs"
                                title="Move into a stack choice instead"
                              >
                                <Icon name="link" size={11} /> Stack
                              </Button>
                              <DropdownMenuContent
                                aria-label="Move to a stack choice"
                                className="max-h-72"
                                onAction={(key) =>
                                  moveRequiredToStack(
                                    req.skill_id,
                                    String(key),
                                    req.required_level,
                                  )
                                }
                              >
                                {stackTargets.map((target) => (
                                  <DropdownMenuItem
                                    key={target.key}
                                    id={target.key}
                                  >
                                    {target.label}
                                  </DropdownMenuItem>
                                ))}
                                <DropdownMenuItem id="__new__">
                                  + New stack choice
                                </DropdownMenuItem>
                              </DropdownMenuContent>
                            </DropdownMenu>
                            <Button
                              variant="ghost"
                              size="icon"
                              className="size-7 shrink-0 text-muted-foreground hover:text-destructive"
                              disabled={busy === `req:${req.skill_id}`}
                              onClick={() => removeRequirement(req.skill_id)}
                              title={`Remove ${skill?.label}`}
                              aria-label={`Remove ${skill?.label}`}
                            >
                              <Icon name="trash" size={13} />
                            </Button>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="rounded-lg border border-dashed px-6 py-8 text-center">
                <p className="text-sm font-medium">
                  No required skills for {selectedRole.name} yet.
                </p>
                <p className="mt-1 text-xs text-muted-foreground">
                  Search above, stage a skill, press Add.
                </p>
              </div>
            )}

            {/* Stack choices: ONE option per group satisfies the role. */}
            <div className="flex flex-col gap-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-baseline gap-2">
                  <span className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                    Stack choices
                  </span>
                  <span className="text-[11px] text-muted-foreground">
                    pick one option per group
                  </span>
                </div>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={createStack}
                  disabled={busy === "stack:new"}
                >
                  <Icon name="plus" size={12} /> New stack
                </Button>
              </div>

              {stacksForRole.length ? (
                <div className="flex flex-col gap-3">
                  {stacksForRole.map((stack) => (
                    <div
                      key={stack.id}
                      className="overflow-hidden rounded-lg border"
                    >
                      <div className="flex items-center gap-2 bg-muted/50 px-3 py-1.5">
                        <span className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                          {stack.group_label}
                        </span>
                        <span className="ml-auto text-[11px] text-muted-foreground">
                          {stack.options.length} option
                          {stack.options.length === 1 ? "" : "s"}
                        </span>
                      </div>
                      {stack.options.map((option) => (
                        <div key={option.id}>
                          <div className="flex items-center gap-2 border-b bg-muted/30 px-3 py-1.5">
                            <Badge variant="secondary">{option.label}</Badge>
                            <span className="text-[11px] text-muted-foreground">
                              one of these is enough
                            </span>
                          </div>
                          {option.skills.length ? (
                            <ul>
                              {option.skills.map((row) => {
                                const stackSkill = skillById.get(row.skill_id);
                                const busyKey = `stacklvl:${option.id}:${row.skill_id}`;
                                return (
                                  <li
                                    key={row.skill_id}
                                    className="flex items-center gap-2.5 px-3 py-1.5"
                                  >
                                    <span
                                      className="min-w-0 flex-1 truncate text-sm font-medium"
                                      title={stackSkill?.label}
                                    >
                                      {stackSkill?.label || "Unknown skill"}
                                    </span>
                                    <LevelPicker
                                      value={row.required_level}
                                      onChange={(level) =>
                                        updateStackLevel(
                                          option.id,
                                          row.skill_id,
                                          level,
                                        )
                                      }
                                      disabled={busy === busyKey}
                                      ariaLabel={`Level for ${stackSkill?.label}`}
                                    />
                                    <Button
                                      variant="outline"
                                      size="sm"
                                      disabled={
                                        busy === `stackmove:${row.skill_id}`
                                      }
                                      onClick={() =>
                                        moveStackSkillToRequired(
                                          option.id,
                                          row.skill_id,
                                          row.required_level,
                                        )
                                      }
                                      title="Everyone must have this - move it to Required"
                                    >
                                      Required
                                    </Button>
                                    <Button
                                      variant="outline"
                                      size="sm"
                                      disabled={busy === busyKey}
                                      onClick={() =>
                                        removeStackSkill(
                                          option.id,
                                          row.skill_id,
                                        )
                                      }
                                      title={`Remove ${stackSkill?.label}`}
                                    >
                                      <Icon name="trash" size={11} />
                                    </Button>
                                  </li>
                                );
                              })}
                            </ul>
                          ) : (
                            <p className="px-3 py-2 text-xs text-muted-foreground">
                              No skills in this option yet — move one in from
                              Required above.
                            </p>
                          )}
                        </div>
                      ))}
                    </div>
                  ))}
                </div>
              ) : (
                <div className="rounded-lg border border-dashed px-4 py-5 text-center">
                  <p className="text-sm font-medium">
                    No stack choices for {selectedRole.name} yet.
                  </p>
                  <p className="mt-1 text-xs text-muted-foreground">
                    Create a stack, then move skills into it from Required.
                  </p>
                </div>
              )}
            </div>
          </div>
        )
      )}
    </CollapsibleCard>
  );
}
