import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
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
  DialogDescription,
} from "@/components/ui/dialog";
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
import { supabase } from "../../lib/supabaseClient";
import { formatProfileDate } from "./profileUtils";

const TYPES = {
  achievement: {
    label: "Achievement",
    table: "employee_achievements",
    date: "date",
    description: "description",
    organization: "context",
  },
  award: {
    label: "Award",
    table: "employee_awards",
    date: "date",
    description: "description",
    organization: "issuer",
  },
  publication: {
    label: "Publication",
    table: "employee_publications",
    date: "publication_date",
    description: "summary",
    organization: "publisher",
  },
};
const EMPTY = {
  type: "achievement",
  title: "",
  date: "",
  description: "",
  organization: "",
  url: "",
};
const safeLink = (url) => (/^https?:\/\//i.test(url || "") ? url : null);

async function loadHighlights(userId) {
  const groups = await Promise.all(
    Object.entries(TYPES).map(async ([type, config]) => {
      const columns = `id,title,${config.date},${config.description},${config.organization}${type === "publication" ? ",url" : ""}`;
      const { data, error } = await supabase
        .from(config.table)
        .select(columns)
        .eq("employee_id", userId);
      if (error) throw new Error(error.message);
      return (data || []).map((row) => ({
        id: row.id,
        type,
        title: row.title,
        date: row[config.date] || "",
        description: row[config.description] || "",
        organization: row[config.organization] || "",
        url: row.url || "",
      }));
    }),
  );
  return groups
    .flat()
    .sort(
      (a, b) => b.date.localeCompare(a.date) || a.title.localeCompare(b.title),
    );
}

export default function HighlightsSection({ userId, refreshKey = 0 }) {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [form, setForm] = useState(null);
  const [saving, setSaving] = useState(false);
  const [pendingDelete, setPendingDelete] = useState(null);
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    let active = true;
    loadHighlights(userId)
      .then((rows) => {
        if (active) {
          setItems(rows);
          setError("");
        }
      })
      .catch((err) => {
        if (active) setError(err.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [userId, refreshKey, revision]);
  const update = (field, value) =>
    setForm((current) => ({ ...current, [field]: value }));
  const save = async (event) => {
    event.preventDefault();
    if (saving || !form.title.trim()) return;
    setSaving(true);
    setError("");
    try {
      const config = TYPES[form.type];
      const payload = {
        title: form.title.trim(),
        [config.date]: form.date || null,
        [config.description]: form.description.trim() || null,
        [config.organization]: form.organization.trim() || null,
      };
      if (form.type === "publication") payload.url = form.url.trim() || null;
      const query = form.id
        ? supabase
            .from(config.table)
            .update(payload)
            .eq("id", form.id)
            .eq("employee_id", userId)
        : supabase
            .from(config.table)
            .insert({ ...payload, employee_id: userId });
      const { error: failure } = await query;
      if (failure) throw failure;
      setForm(null);
      setRevision((value) => value + 1);
    } catch (err) {
      setError(`Unable to save highlight: ${err.message}`);
    } finally {
      setSaving(false);
    }
  };
  const remove = async () => {
    if (!pendingDelete || saving) return;
    setSaving(true);
    setError("");
    try {
      const { error: failure } = await supabase
        .from(TYPES[pendingDelete.type].table)
        .delete()
        .eq("id", pendingDelete.id)
        .eq("employee_id", userId);
      if (failure) throw failure;
      setPendingDelete(null);
      setRevision((value) => value + 1);
    } catch (err) {
      setError(`Unable to delete highlight: ${err.message}`);
    } finally {
      setSaving(false);
    }
  };
  return (
    <Card className="min-w-0 gap-0 py-0">
      <CardHeader className="flex-row items-center justify-between gap-3 border-b !py-4">
        <CardTitle className="flex items-center gap-2 text-base">
          <Icon name="achievement" size={15} /> Highlights
        </CardTitle>
        <Button
          size="sm"
          onPress={() => {
            setError("");
            setForm({ ...EMPTY });
          }}
        >
          <Icon name="plus" size={13} /> Add highlight
        </Button>
      </CardHeader>
      <div className="max-h-[300px] overflow-y-auto px-4 pb-2 pt-1">
        {error && (
          <p role="alert" className="py-2 text-sm text-destructive">
            {error}
          </p>
        )}
        {loading && (
          <p className="py-2 text-sm text-muted-foreground">
            Loading highlights...
          </p>
        )}
        {!loading && !items.length && (
          <p className="py-2 text-sm text-muted-foreground">
            No highlights added yet.
          </p>
        )}
        {items.map((item) => (
          <article
            key={`${item.type}:${item.id}`}
            className="flex flex-wrap items-start justify-between gap-3 py-3"
          >
            <div className="min-w-0 flex-1">
              <div className="mb-1 flex items-center gap-2">
                <Badge variant="secondary">{TYPES[item.type].label}</Badge>
                <span className="text-xs text-muted-foreground">
                  {formatProfileDate(item.date)}
                </span>
              </div>
              <h3 className="text-sm font-semibold">{item.title}</h3>
              {item.organization && (
                <p className="mt-0.5 text-xs text-muted-foreground">
                  {item.organization}
                </p>
              )}
              {item.description && (
                <p className="mt-1 whitespace-pre-wrap text-sm leading-relaxed text-muted-foreground">
                  {item.description}
                </p>
              )}
              {safeLink(item.url) && (
                <a
                  href={safeLink(item.url)}
                  target="_blank"
                  rel="noreferrer"
                  className="mt-1 inline-flex text-xs underline"
                >
                  View publication
                </a>
              )}
            </div>
            <div className="flex gap-1.5">
              <Button
                size="sm"
                variant="outline"
                onPress={() => {
                  setError("");
                  setForm({ ...item });
                }}
              >
                <Icon name="edit" size={11} /> Edit
              </Button>
              <Button
                size="sm"
                variant="outline"
                onPress={() => setPendingDelete(item)}
              >
                <Icon name="trash" size={11} /> Delete
              </Button>
            </div>
          </article>
        ))}
      </div>
      <DialogContent
        isOpen={Boolean(form)}
        onOpenChange={(open) => {
          if (!open && !saving) setForm(null);
        }}
        aria-label="Highlight details"
      >
        <DialogHeader>
          <DialogTitle>
            {form?.id ? "Edit highlight" : "Add highlight"}
          </DialogTitle>
          <DialogDescription>
            Record a relevant achievement, award, or publication.
          </DialogDescription>
        </DialogHeader>
        {form && (
          <form onSubmit={save} className="grid gap-3 sm:grid-cols-2">
            <div className="grid gap-1.5">
              <Label>Type</Label>
              <Select
                aria-label="Highlight type"
                selectedKey={form.type}
                isDisabled={Boolean(form.id) || saving}
                onSelectionChange={(key) => update("type", key)}
              >
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {Object.entries(TYPES).map(([key, value]) => (
                    <SelectItem id={key} key={key}>
                      {value.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="highlight-date">Date (optional)</Label>
              <Input
                id="highlight-date"
                type="date"
                value={form.date}
                onChange={(e) => update("date", e.target.value)}
              />
            </div>
            <div className="grid gap-1.5 sm:col-span-2">
              <Label htmlFor="highlight-title">Title</Label>
              <Input
                id="highlight-title"
                required
                value={form.title}
                onChange={(e) => update("title", e.target.value)}
              />
            </div>
            <div className="grid gap-1.5 sm:col-span-2">
              <Label htmlFor="highlight-org">
                Organization or context (optional)
              </Label>
              <Input
                id="highlight-org"
                value={form.organization}
                onChange={(e) => update("organization", e.target.value)}
              />
            </div>
            <div className="grid gap-1.5 sm:col-span-2">
              <Label htmlFor="highlight-description">Short description</Label>
              <Textarea
                id="highlight-description"
                rows={3}
                value={form.description}
                onChange={(e) => update("description", e.target.value)}
              />
            </div>
            {form.type === "publication" && (
              <div className="grid gap-1.5 sm:col-span-2">
                <Label htmlFor="highlight-url">
                  Publication link (optional)
                </Label>
                <Input
                  id="highlight-url"
                  type="url"
                  value={form.url}
                  onChange={(e) => update("url", e.target.value)}
                />
              </div>
            )}
            {error && (
              <p
                role="alert"
                className="text-sm text-destructive sm:col-span-2"
              >
                {error}
              </p>
            )}
            <div className="flex gap-2 sm:col-span-2">
              <Button type="submit" isDisabled={saving}>
                {saving ? "Saving..." : "Save highlight"}
              </Button>
              <Button
                variant="outline"
                isDisabled={saving}
                onPress={() => setForm(null)}
              >
                Cancel
              </Button>
            </div>
          </form>
        )}
      </DialogContent>
      <AlertDialogContent
        isOpen={Boolean(pendingDelete)}
        onOpenChange={(open) => {
          if (!open && !saving) setPendingDelete(null);
        }}
        aria-label="Delete highlight"
      >
        <AlertDialogHeader>
          <AlertDialogTitle>Delete this highlight?</AlertDialogTitle>
          <AlertDialogDescription>
            This removes the selected entry from your profile.
          </AlertDialogDescription>
        </AlertDialogHeader>
        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
        <AlertDialogFooter>
          <AlertDialogCancel isDisabled={saving}>Cancel</AlertDialogCancel>
          <AlertDialogAction isDisabled={saving} onPress={remove}>
            Delete
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </Card>
  );
}
