import { useMemo, useState, useEffect } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectTrigger,
  SelectValue,
  SelectContent,
  SelectItem,
} from "@/components/ui/select";
import { Toolbar } from "../common/Toolbar";
import SearchInput from "../common/SearchInput";
import {
  Table,
  TableHeader,
  TableBody,
  TableRow,
  TableHead,
  TableCell,
} from "@/components/ui/table";
import {
  AlertDialogContent,
  AlertDialogHeader,
  AlertDialogFooter,
  AlertDialogTitle,
  AlertDialogDescription,
  AlertDialogCancel,
  AlertDialogAction,
} from "@/components/ui/alert-dialog";
import LoadingState from "../common/LoadingState";
import Pagination from "../common/Pagination";
import { useToastMessages } from "../common/toast";
import { supabase } from "../../lib/supabaseClient";
import { apiPost } from "../../api/client";
const CATEGORIES = [
  "Programming foundations and languages",
  "Frontend, mobile and user experience",
  "Backend and APIs",
  "Databases and data engineering",
  "Cloud and DevOps",
  "Security and networking",
  "AI and machine learning",
  "Testing and quality",
  "Business platforms and integrations",
  "Professional and delivery skills",
];
const PAGE_SIZE = 5;
const EMPTY_SKILL = { skill_key: "", label: "", category: "" };

export default function SkillManagement({ session }) {
  const [skills, setSkills] = useState([]);
  const [form, setForm] = useState(EMPTY_SKILL);
  const [editingId, setEditingId] = useState("");
  const [editForm, setEditForm] = useState({ label: "", category: "" });
  const [search, setSearch] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("all");
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(true);
  const [busyKey, setBusyKey] = useState("");
  const [pendingDelete, setPendingDelete] = useState(null);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [similar, setSimilar] = useState([]);
  useToastMessages([
    ["error", error],
    ["success", success],
  ]);

  /* Jev near-duplicate check as the name is typed (debounced, silent when
     Jev is unavailable): warns before a duplicate skill gets created. */
  useEffect(() => {
    const label = form.label.trim();
    if (label.length < 3) return undefined;
    const timer = setTimeout(async () => {
      try {
        const matches = await apiPost(
          "/aspects/similar",
          { label },
          { accessToken: session?.access_token },
        );
        setSimilar(Array.isArray(matches) ? matches : []);
      } catch {
        setSimilar([]);
      }
    }, 500);
    return () => clearTimeout(timer);
  }, [form.label, session?.access_token]);

  useEffect(() => {
    let active = true;
    const loadSkills = async () => {
      const { data, error: loadError } = await supabase
        .from("skills")
        .select("id, skill_key, label, category")
        .order("label", { ascending: true });

      if (!active) return;
      if (loadError) setError(`Unable to load skills: ${loadError.message}`);
      setSkills(data || []);
      setLoading(false);
    };

    loadSkills();
    return () => {
      active = false;
    };
  }, []);

  const categories = useMemo(
    () => [...new Set(skills.map((s) => s.category).filter(Boolean))].sort(),
    [skills],
  );

  const filteredSkills = useMemo(() => {
    const query = search.trim().toLowerCase();
    return skills.filter((skill) => {
      if (categoryFilter !== "all" && skill.category !== categoryFilter)
        return false;
      if (!query) return true;
      return [skill.skill_key, skill.label, skill.category].some((value) =>
        value.toLowerCase().includes(query),
      );
    });
  }, [search, skills, categoryFilter]);

  const pageCount = Math.max(1, Math.ceil(filteredSkills.length / PAGE_SIZE));
  const visibleSkills = filteredSkills.slice(
    (Math.min(page, pageCount) - 1) * PAGE_SIZE,
    Math.min(page, pageCount) * PAGE_SIZE,
  );

  const clearMessages = () => {
    setError("");
    setSuccess("");
  };

  const createSkill = async (event) => {
    event.preventDefault();
    clearMessages();
    setBusyKey("create");

    const payload = {
      skill_key: form.skill_key.trim().toLowerCase().replace(/\s+/g, "-"),
      label: form.label.trim(),
      category: form.category.trim(),
    };
    const { data, error: createError } = await supabase
      .from("skills")
      .insert(payload)
      .select("id, skill_key, label, category")
      .single();

    if (createError) {
      setError(`Unable to create skill: ${createError.message}`);
    } else {
      setSkills((current) =>
        [...current, data].sort((a, b) => a.label.localeCompare(b.label)),
      );
      setForm(EMPTY_SKILL);
      setSimilar([]);
      setSuccess(`${data.label} was created.`);
    }
    setBusyKey("");
  };

  const startEditing = (skill) => {
    clearMessages();
    setEditingId(skill.id);
    setEditForm({ label: skill.label, category: skill.category });
  };

  const saveSkill = async (skill) => {
    clearMessages();
    setBusyKey(`edit:${skill.id}`);
    const { data, error: updateError } = await supabase
      .from("skills")
      .update({
        label: editForm.label.trim(),
        category: editForm.category.trim(),
      })
      .eq("id", skill.id)
      .select("id, skill_key, label, category")
      .single();

    if (updateError) {
      setError(`Unable to update ${skill.label}: ${updateError.message}`);
    } else {
      setSkills((current) =>
        current
          .map((item) => (item.id === data.id ? data : item))
          .sort((a, b) => a.label.localeCompare(b.label)),
      );
      setEditingId("");
      setSuccess(`${data.label} was updated.`);
    }
    setBusyKey("");
  };

  const deleteSkill = async () => {
    const skill = pendingDelete;
    if (!skill) return;
    setPendingDelete(null);

    clearMessages();
    setBusyKey(`delete:${skill.id}`);
    const { error: deleteError } = await supabase
      .from("skills")
      .delete()
      .eq("id", skill.id);

    if (deleteError) {
      setError(`Unable to delete ${skill.label}: ${deleteError.message}`);
    } else {
      setSkills((current) => current.filter((item) => item.id !== skill.id));
      setSuccess(`${skill.label} was deleted.`);
    }
    setBusyKey("");
  };

  if (loading)
    return (
      <LoadingState message="Loading skills…" variant="rows" className="my-1" />
    );

  return (
    <section className="flex flex-col gap-4" aria-labelledby="skills-title">
      <Card className="gap-0 py-0">
        <CardHeader className="border-b py-3.5">
          <CardTitle id="skills-title" className="text-base">
            Create skill
          </CardTitle>
        </CardHeader>
        <form onSubmit={createSkill}>
          <div className="grid items-end gap-3 px-6 pb-4 pt-3 sm:grid-cols-[1.1fr_1.4fr_1.2fr_auto]">
            <div className="grid gap-1.5">
              <Label htmlFor="new-skill-key">Skill key</Label>
              <Input
                id="new-skill-key"
                type="text"
                value={form.skill_key}
                onChange={(event) =>
                  setForm((current) => ({
                    ...current,
                    skill_key: event.target.value,
                  }))
                }
                placeholder="data-engineering"
                required
              />
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="new-skill-label">Skill name</Label>
              <Input
                id="new-skill-label"
                type="text"
                value={form.label}
                onChange={(event) => {
                  const next = event.target.value;
                  setForm((current) => ({ ...current, label: next }));
                  if (next.trim().length < 3) setSimilar([]);
                }}
                placeholder="Data Engineering"
                required
              />
              {similar.length > 0 && (
                <p role="status" className="text-xs text-chart-4">
                  Similar existing skill{similar.length === 1 ? "" : "s"}:{" "}
                  {similar
                    .map(
                      (s) => `${s.label} (${Math.round(s.probability * 100)}%)`,
                    )
                    .join(", ")}
                  . Create anyway only if genuinely distinct.
                </p>
              )}
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="new-skill-category">Category</Label>
              <Select
                aria-label="Skill category"
                selectedKey={form.category || null}
                onSelectionChange={(key) =>
                  setForm((current) => ({ ...current, category: String(key) }))
                }
                isRequired
              >
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {CATEGORIES.map((category) => (
                    <SelectItem id={category} key={category}>
                      {category}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <Button type="submit" disabled={busyKey === "create"}>
              {busyKey === "create" ? (
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-2 w-2 animate-pulse rounded-full bg-primary-foreground" />{" "}
                  Creating…
                </span>
              ) : (
                "Create skill"
              )}
            </Button>
          </div>
        </form>
      </Card>

      <Card className="gap-0 py-0">
        <CardHeader className="border-b py-3.5">
          <CardTitle className="text-base">Skill catalogue</CardTitle>
        </CardHeader>
        <Toolbar meta={`${filteredSkills.length} of ${skills.length} skills`}>
          <SearchInput
            value={search}
            onChange={(value) => {
              setSearch(value);
              setPage(1);
            }}
            placeholder="Search skills..."
            ariaLabel="Search skills"
            wrapperClassName="w-auto flex-none min-w-[260px] max-w-[360px] lg:w-[320px]"
          />
          <Select
            selectedKey={categoryFilter}
            onSelectionChange={(v) => {
              setCategoryFilter(v);
              setPage(1);
            }}
            aria-label="Filter by category"
          >
            <SelectTrigger className="h-8 w-[150px] shrink-0">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem id="all">All categories</SelectItem>
              {categories.map((cat) => (
                <SelectItem key={cat} id={cat}>
                  {cat}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Toolbar>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="px-6">Skill key</TableHead>
              <TableHead>Skill name</TableHead>
              <TableHead>Category</TableHead>
              <TableHead className="text-right">Actions</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {visibleSkills.map((skill) => {
              const editing = editingId === skill.id;
              return (
                <TableRow key={skill.id}>
                  <TableCell className="px-6">
                    <code className="rounded bg-muted px-1.5 py-0.5 text-xs">
                      {skill.skill_key}
                    </code>
                  </TableCell>
                  <TableCell>
                    {editing ? (
                      <Input
                        className="h-8"
                        value={editForm.label}
                        onChange={(event) =>
                          setEditForm((current) => ({
                            ...current,
                            label: event.target.value,
                          }))
                        }
                        aria-label={`Label for ${skill.skill_key}`}
                      />
                    ) : (
                      skill.label
                    )}
                  </TableCell>
                  <TableCell>
                    {editing ? (
                      <Select
                        aria-label={`Category for ${skill.skill_key}`}
                        selectedKey={editForm.category || null}
                        onSelectionChange={(key) =>
                          setEditForm((current) => ({
                            ...current,
                            category: String(key),
                          }))
                        }
                      >
                        <SelectTrigger>
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          {[
                            ...new Set(
                              [...CATEGORIES, editForm.category].filter(
                                Boolean,
                              ),
                            ),
                          ].map((category) => (
                            <SelectItem id={category} key={category}>
                              {category}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    ) : (
                      skill.category
                    )}
                  </TableCell>
                  <TableCell>
                    <div className="flex flex-wrap items-center justify-end gap-1.5">
                      {editing ? (
                        <>
                          <Button
                            size="sm"
                            disabled={
                              busyKey === `edit:${skill.id}` ||
                              !editForm.label.trim() ||
                              !editForm.category.trim()
                            }
                            onClick={() => saveSkill(skill)}
                          >
                            {busyKey === `edit:${skill.id}` ? (
                              <span className="inline-flex items-center gap-1.5">
                                <span className="h-2 w-2 animate-pulse rounded-full bg-primary-foreground" />{" "}
                                Saving…
                              </span>
                            ) : (
                              "Save"
                            )}
                          </Button>
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => setEditingId("")}
                          >
                            Cancel
                          </Button>
                        </>
                      ) : (
                        <>
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => startEditing(skill)}
                          >
                            Edit
                          </Button>
                          <Button
                            variant="outline"
                            size="sm"
                            disabled={busyKey === `delete:${skill.id}`}
                            onClick={() => setPendingDelete(skill)}
                          >
                            {busyKey === `delete:${skill.id}` ? (
                              <span className="inline-flex items-center gap-1.5">
                                <span className="h-2 w-2 animate-pulse rounded-full bg-white" />{" "}
                                Deleting…
                              </span>
                            ) : (
                              "Delete"
                            )}
                          </Button>
                        </>
                      )}
                    </div>
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
        <Pagination
          page={Math.min(page, pageCount)}
          pageCount={pageCount}
          onPage={setPage}
        />
      </Card>

      <AlertDialogContent
        aria-label="Confirm skill deletion"
        isOpen={Boolean(pendingDelete)}
        onOpenChange={(isOpen) => !isOpen && setPendingDelete(null)}
      >
        <AlertDialogHeader>
          <AlertDialogTitle>Delete “{pendingDelete?.label}”?</AlertDialogTitle>
          <AlertDialogDescription>
            Its graph edges will also be deleted. Deletion will be blocked if a
            role or employee still references this skill.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Cancel</AlertDialogCancel>
          <AlertDialogAction slot="close" onPress={deleteSkill}>
            Delete skill
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </section>
  );
}
