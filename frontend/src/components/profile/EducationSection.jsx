import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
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

const EMPTY_EDUCATION = {
  institution: "",
  degree: "",
  field_of_study: "",
  start_date: "",
  end_date: "",
};

function formatDate(value) {
  if (!value) return "Date not specified";
  return new Intl.DateTimeFormat(undefined, { year: "numeric", month: "short" })
    .format(new Date(`${value}T00:00:00`));
}

export default function EducationSection({ userId, refreshKey = 0 }) {
  const [items, setItems] = useState([]);
  const [form, setForm] = useState(EMPTY_EDUCATION);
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
      .from("employee_education")
      .select("id,employee_id,institution,degree,field_of_study,start_date,end_date,sort_order")
      .eq("employee_id", userId)
      .order("start_date", { ascending: false, nullsFirst: false });
    if (loadError) setError(`Unable to load education: ${loadError.message}`);
    else setItems(data || []);
    setLoading(false);
  };

  useEffect(() => {
    if (!supabase || !userId) return undefined;
    let active = true;
    const load = async () => {
      const { data, error: loadError } = await supabase
        .from("employee_education")
        .select("id,employee_id,institution,degree,field_of_study,start_date,end_date,sort_order")
        .eq("employee_id", userId)
        .order("start_date", { ascending: false, nullsFirst: false });
      if (!active) return;
      if (loadError) setError(`Unable to load education: ${loadError.message}`);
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
    setForm(EMPTY_EDUCATION);
    setEditingId("");
    setFormOpen(true);
    setError("");
    setSuccess("");
  };

  const openEdit = (item) => {
    setForm({
      institution: item.institution,
      degree: item.degree || "",
      field_of_study: item.field_of_study || "",
      start_date: item.start_date || "",
      end_date: item.end_date || "",
    });
    setEditingId(item.id);
    setFormOpen(true);
    setError("");
    setSuccess("");
  };

  const closeForm = () => {
    setFormOpen(false);
    setEditingId("");
    setForm(EMPTY_EDUCATION);
  };

  const saveItem = async (event) => {
    event.preventDefault();
    if (form.start_date && form.end_date && form.end_date < form.start_date) {
      setError("The end date cannot be before the start date.");
      return;
    }
    setSaving(true);
    setError("");
    setSuccess("");
    const payload = {
      employee_id: userId,
      institution: form.institution.trim(),
      degree: form.degree.trim() || null,
      field_of_study: form.field_of_study.trim() || null,
      start_date: form.start_date || null,
      end_date: form.end_date || null,
    };
    const query = editingId
      ? supabase.from("employee_education").update(payload).eq("id", editingId).eq("employee_id", userId)
      : supabase.from("employee_education").insert(payload);
    const { error: saveError } = await query;
    if (saveError) setError(`Unable to save education: ${saveError.message}`);
    else {
      closeForm();
      await loadItems();
      setSuccess(editingId ? "Education updated." : "Education added.");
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
      .from("employee_education")
      .delete()
      .eq("id", item.id)
      .eq("employee_id", userId);
    if (deleteError) setError(`Unable to delete education: ${deleteError.message}`);
    else {
      setItems((current) => current.filter((entry) => entry.id !== item.id));
      setSuccess("Education deleted.");
    }
  };

  return (
    <Card className="min-w-0 flex-1 gap-0 py-0">
      <CardHeader className="flex-row items-center justify-between gap-3 border-b !py-4">
        <CardTitle className="flex flex-wrap items-center gap-2 text-base">
          <Icon name="education" size={15} /> Education
        </CardTitle>
        <Button type="button" size="sm" onClick={openCreate}>
          <Icon name="plus" size={13} /> Add Education
        </Button>
      </CardHeader>

      <div className="max-h-[300px] flex-1 overflow-y-auto px-4 pb-2 pt-1">
        {loading ? (
          <div className="py-2 text-sm font-medium text-muted-foreground">Loading education...</div>
        ) : !items.length ? (
          <p className="py-2 text-sm font-medium text-muted-foreground">No education entries added yet.</p>
        ) : items.map((item) => (
          <article className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1.5 py-2.5" key={item.id}>
            <div className="min-w-0 flex-1">
              <div className="mb-1 text-xs font-semibold text-muted-foreground">
                {formatDate(item.start_date)} to {formatDate(item.end_date)}
              </div>
              <h3 className="text-sm font-semibold">{item.degree || item.field_of_study || "Education"}</h3>
              <h4 className="mt-0.5 text-xs font-medium text-muted-foreground">{item.institution}</h4>
              {item.degree && item.field_of_study && (
                <p className="mt-1 max-w-[760px] whitespace-pre-wrap text-sm leading-relaxed text-muted-foreground">
                  {item.field_of_study}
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
        aria-label="Edit education"
        isOpen={formOpen}
        onOpenChange={(open) => !open && closeForm()}
      >
        <DialogHeader>
          <DialogTitle>
            {editingId ? "Update education" : "Add education"}
          </DialogTitle>
          <DialogDescription>Record degrees, programs, and areas of study.</DialogDescription>
        </DialogHeader>
        <form className="grid gap-3 sm:grid-cols-2" onSubmit={saveItem}>
          <div className="grid gap-1.5 sm:col-span-2">
            <Label>Institution</Label>
            <Input type="text" value={form.institution} onChange={(event) => updateField("institution", event.target.value)} required />
          </div>
          <div className="grid gap-1.5">
            <Label>Degree</Label>
            <Input type="text" value={form.degree} onChange={(event) => updateField("degree", event.target.value)} placeholder="Bachelor of Science" />
          </div>
          <div className="grid gap-1.5">
            <Label>Field of study</Label>
            <Input type="text" value={form.field_of_study} onChange={(event) => updateField("field_of_study", event.target.value)} placeholder="Computer Science" />
          </div>
          <div className="grid gap-1.5">
            <Label>Start date</Label>
            <Input type="date" value={form.start_date} onChange={(event) => updateField("start_date", event.target.value)} />
          </div>
          <div className="grid gap-1.5">
            <Label>End date</Label>
            <Input type="date" value={form.end_date} onChange={(event) => updateField("end_date", event.target.value)} />
          </div>
          <div className="flex flex-wrap items-center gap-2 sm:col-span-2">
            <Button type="submit" disabled={saving}>
              <Icon name={editingId ? "check" : "plus"} size={13} /> {saving ? "Saving..." : editingId ? "Update education" : "Add education"}
            </Button>
            <Button variant="outline" type="button" onClick={closeForm} disabled={saving}>
              <Icon name="close" size={12} /> Cancel
            </Button>
          </div>
        </form>
      </DialogContent>

      <AlertDialogContent
        aria-label="Confirm education deletion"
        isOpen={Boolean(pendingDelete)}
        onOpenChange={(open) => !open && setPendingDelete(null)}
      >
        <AlertDialogHeader>
          <AlertDialogTitle>
            Delete your education entry for {pendingDelete?.institution}?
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
