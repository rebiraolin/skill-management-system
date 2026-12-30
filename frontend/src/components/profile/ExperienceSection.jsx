import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { Checkbox } from "@/components/ui/checkbox";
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
import { useToastMessages } from "../common/toast";
import { supabase } from "../../lib/supabaseClient";

const EMPTY_EXPERIENCE = {
  company: "",
  job_title: "",
  start_date: "",
  end_date: "",
  description: "",
  current: false,
};

function formatDate(value) {
  if (!value) return "Date not specified";
  return new Intl.DateTimeFormat(undefined, { year: "numeric", month: "short" })
    .format(new Date(`${value}T00:00:00`));
}

export default function ExperienceSection({ userId, refreshKey = 0 }) {
  const [items, setItems] = useState([]);
  const [form, setForm] = useState(EMPTY_EXPERIENCE);
  const [editingId, setEditingId] = useState("");
  const [formOpen, setFormOpen] = useState(false);
  const [pendingDelete, setPendingDelete] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  useToastMessages([["error", error], ["success", success]]);

  const loadItems = async () => {
    const { data, error: loadError } = await supabase
      .from("employee_experience")
      .select("id,employee_id,company,job_title,start_date,end_date,description,sort_order")
      .eq("employee_id", userId)
      .order("start_date", { ascending: false, nullsFirst: false });
    if (loadError) setError(`Unable to load experience: ${loadError.message}`);
    else setItems(data || []);
    setLoading(false);
  };

  useEffect(() => {
    if (!supabase || !userId) return undefined;
    let active = true;
    const load = async () => {
      const { data, error: loadError } = await supabase
        .from("employee_experience")
        .select("id,employee_id,company,job_title,start_date,end_date,description,sort_order")
        .eq("employee_id", userId)
        .order("start_date", { ascending: false, nullsFirst: false });
      if (!active) return;
      if (loadError) setError(`Unable to load experience: ${loadError.message}`);
      else setItems(data || []);
      setLoading(false);
    };
    load();
    return () => { active = false; };
  }, [userId, refreshKey]);

  const updateField = (field, value) => {
    setForm((current) => ({ ...current, [field]: value }));
    setError("");
    setSuccess("");
  };

  const openCreate = () => {
    setForm(EMPTY_EXPERIENCE);
    setEditingId("");
    setFormOpen(true);
    setError("");
    setSuccess("");
  };

  const openEdit = (item) => {
    setForm({
      company: item.company,
      job_title: item.job_title,
      start_date: item.start_date || "",
      end_date: item.end_date || "",
      description: item.description || "",
      current: !item.end_date,
    });
    setEditingId(item.id);
    setFormOpen(true);
    setError("");
    setSuccess("");
  };

  const closeForm = () => {
    setFormOpen(false);
    setEditingId("");
    setForm(EMPTY_EXPERIENCE);
  };

  const saveItem = async (event) => {
    event.preventDefault();
    const endDate = form.current ? null : form.end_date || null;
    if (form.start_date && endDate && endDate < form.start_date) {
      setError("The end date cannot be before the start date.");
      return;
    }
    setSaving(true);
    setError("");
    setSuccess("");
    const payload = {
      employee_id: userId,
      company: form.company.trim(),
      job_title: form.job_title.trim(),
      start_date: form.start_date || null,
      end_date: endDate,
      description: form.description.trim() || null,
    };
    const query = editingId
      ? supabase.from("employee_experience").update(payload).eq("id", editingId).eq("employee_id", userId)
      : supabase.from("employee_experience").insert(payload);
    const { error: saveError } = await query;
    if (saveError) setError(`Unable to save experience: ${saveError.message}`);
    else {
      closeForm();
      await loadItems();
      setSuccess(editingId ? "Experience updated." : "Experience added.");
    }
    setSaving(false);
  };

  const deleteItem = async () => {
    const item = pendingDelete;
    if (!item) return;
    setPendingDelete(null);
    setError("");
    setSuccess("");
    const { error: deleteError } = await supabase
      .from("employee_experience")
      .delete()
      .eq("id", item.id)
      .eq("employee_id", userId);
    if (deleteError) setError(`Unable to delete experience: ${deleteError.message}`);
    else {
      setItems((current) => current.filter((entry) => entry.id !== item.id));
      setSuccess("Experience deleted.");
    }
  };

  return (
    <Card className="min-w-0 flex-1 gap-0 py-0">
      <CardHeader className="flex-row items-center justify-between gap-3 border-b !py-4">
        <CardTitle className="flex flex-wrap items-center gap-2 text-base">
          <Icon name="work" size={15} /> Work Experience
        </CardTitle>
        <Button type="button" size="sm" onClick={openCreate}>
          <Icon name="plus" size={13} /> Add Experience
        </Button>
      </CardHeader>

      <div className="max-h-[300px] flex-1 overflow-y-auto px-4 pb-2 pt-1">
        {loading ? (
          <div className="py-2 text-sm font-medium text-muted-foreground">Loading experience...</div>
        ) : !items.length ? (
          <p className="py-2 text-sm font-medium text-muted-foreground">No work experience added yet.</p>
        ) : items.map((item) => (
          <article className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1.5 py-2.5" key={item.id}>
            <div className="min-w-0 flex-1">
              <div className="mb-1 text-xs font-semibold text-muted-foreground">
                {formatDate(item.start_date)} to {item.end_date ? formatDate(item.end_date) : "Present"}
              </div>
              <h3 className="text-sm font-semibold">{item.job_title}</h3>
              <h4 className="mt-0.5 text-xs font-medium text-muted-foreground">{item.company}</h4>
              {item.description && (
                <p className="mt-1 max-w-[760px] whitespace-pre-wrap text-sm leading-relaxed text-muted-foreground">
                  {item.description}
                </p>
              )}
            </div>
            <div className="flex shrink-0 gap-1.5">
              <Button variant="outline" size="sm" type="button" onClick={() => openEdit(item)}>
                <Icon name="edit" size={11} /> Edit
              </Button>
              <Button variant="outline" size="sm" type="button" onClick={() => setPendingDelete(item)}>
                <Icon name="trash" size={11} /> Delete
              </Button>
            </div>
          </article>
        ))}
      </div>

      <DialogContent
        aria-label="Edit experience"
        isOpen={formOpen}
        onOpenChange={(open) => !open && closeForm()}
      >
        <DialogHeader>
          <DialogTitle>
            {editingId ? "Update experience" : "Add experience"}
          </DialogTitle>
          <DialogDescription>
            Add the roles that best explain your practical experience.
          </DialogDescription>
        </DialogHeader>
        <form className="grid gap-3 sm:grid-cols-2" onSubmit={saveItem}>
          <div className="grid gap-1.5">
            <Label>Company</Label>
            <Input type="text" value={form.company} onChange={(event) => updateField("company", event.target.value)} required />
          </div>
          <div className="grid gap-1.5">
            <Label>Job title</Label>
            <Input type="text" value={form.job_title} onChange={(event) => updateField("job_title", event.target.value)} required />
          </div>
          <div className="grid gap-1.5">
            <Label>Start date</Label>
            <Input type="date" value={form.start_date} onChange={(event) => updateField("start_date", event.target.value)} />
          </div>
          <div className="grid gap-1.5">
            <Label>End date</Label>
            <Input type="date" value={form.end_date} onChange={(event) => updateField("end_date", event.target.value)} disabled={form.current} />
          </div>
          <div className="sm:col-span-2">
            <Checkbox
              isSelected={form.current}
              onChange={(checked) => updateField("current", checked)}
            >
              I currently work here
            </Checkbox>
          </div>
          <div className="grid gap-1.5 sm:col-span-2">
            <Label>Description</Label>
            <Textarea
              value={form.description}
              onChange={(event) => updateField("description", event.target.value)}
              rows={5}
              placeholder="Responsibilities, impact, and accomplishments"
            />
          </div>
          <div className="flex flex-wrap items-center gap-2 sm:col-span-2">
            <Button type="submit" disabled={saving}>
              <Icon name={editingId ? "check" : "plus"} size={13} /> {saving ? "Saving..." : editingId ? "Update experience" : "Add experience"}
            </Button>
            <Button variant="outline" type="button" onClick={closeForm} disabled={saving}>
              <Icon name="close" size={12} /> Cancel
            </Button>
          </div>
        </form>
      </DialogContent>

      <AlertDialogContent
        aria-label="Confirm experience deletion"
        isOpen={Boolean(pendingDelete)}
        onOpenChange={(open) => !open && setPendingDelete(null)}
      >
        <AlertDialogHeader>
          <AlertDialogTitle>
            Delete your {pendingDelete?.job_title} experience at {pendingDelete?.company}?
          </AlertDialogTitle>
          <AlertDialogDescription>This cannot be undone.</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Cancel</AlertDialogCancel>
          <AlertDialogAction slot="close" onPress={deleteItem}>Delete</AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </Card>
  );
}
