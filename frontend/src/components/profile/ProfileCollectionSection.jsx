import { useEffect, useMemo, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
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
import LoadingState from "../common/LoadingState";
import { useToastMessages } from "../common/toast";
import { supabase } from "../../lib/supabaseClient";

export default function ProfileCollectionSection({
  userId,
  table,
  title,
  description,
  icon,
  singular,
  fields,
  orderField = "sort_order",
  dateRange,
  renderItem,
  refreshKey = 0,
}) {
  const emptyForm = useMemo(
    () => Object.fromEntries(fields.map(({ name }) => [name, ""])),
    [fields],
  );
  const selectColumns = useMemo(
    () => `id,employee_id,${fields.map(({ name }) => name).join(",")}`,
    [fields],
  );
  const [items, setItems] = useState([]);
  const [form, setForm] = useState(emptyForm);
  const [editingId, setEditingId] = useState("");
  const [formOpen, setFormOpen] = useState(false);
  const [pendingDelete, setPendingDelete] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  useToastMessages([["error", error], ["success", success]]);

  const fetchItems = async () => {
    const { data, error: loadError } = await supabase
      .from(table)
      .select(selectColumns)
      .eq("employee_id", userId)
      .order(orderField, { ascending: false, nullsFirst: false });
    if (loadError) setError(`Unable to load ${title.toLowerCase()}: ${loadError.message}`);
    else setItems(data || []);
    setLoading(false);
  };

  useEffect(() => {
    if (!supabase || !userId) return undefined;
    let active = true;
    const load = async () => {
      const { data, error: loadError } = await supabase
        .from(table)
        .select(selectColumns)
        .eq("employee_id", userId)
        .order(orderField, { ascending: false, nullsFirst: false });
      if (!active) return;
      if (loadError) setError(`Unable to load ${title.toLowerCase()}: ${loadError.message}`);
      else setItems(data || []);
      setLoading(false);
    };
    load();
    return () => { active = false; };
  }, [orderField, refreshKey, selectColumns, table, title, userId]);

  const updateField = (name, value) => {
    setForm((current) => ({ ...current, [name]: value }));
    setError("");
    setSuccess("");
  };

  const openCreate = () => {
    setForm(emptyForm);
    setEditingId("");
    setFormOpen(true);
    setError("");
    setSuccess("");
  };

  const openEdit = (item) => {
    setForm(Object.fromEntries(fields.map(({ name }) => [name, item[name] || ""])));
    setEditingId(item.id);
    setFormOpen(true);
    setError("");
    setSuccess("");
  };

  const closeForm = () => {
    setFormOpen(false);
    setEditingId("");
    setForm(emptyForm);
  };

  const saveItem = async (event) => {
    event.preventDefault();
    if (dateRange) {
      const [start, end] = dateRange;
      if (form[start] && form[end] && form[end] < form[start]) {
        setError("The end or expiry date cannot be before the start or issue date.");
        return;
      }
    }
    setSaving(true);
    setError("");
    setSuccess("");
    const payload = { employee_id: userId };
    fields.forEach(({ name, required }) => {
      const value = form[name].trim();
      payload[name] = required ? value : (value || null);
    });
    const wasEditing = Boolean(editingId);
    const query = wasEditing
      ? supabase.from(table).update(payload).eq("id", editingId).eq("employee_id", userId)
      : supabase.from(table).insert(payload);
    const { error: saveError } = await query;
    if (saveError) setError(`Unable to save ${singular.toLowerCase()}: ${saveError.message}`);
    else {
      closeForm();
      await fetchItems();
      setSuccess(`${singular} ${wasEditing ? "updated" : "added"}.`);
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
      .from(table)
      .delete()
      .eq("id", item.id)
      .eq("employee_id", userId);
    if (deleteError) setError(`Unable to delete ${singular.toLowerCase()}: ${deleteError.message}`);
    else {
      if (editingId === item.id) closeForm();
      await fetchItems();
      setSuccess(`${singular} deleted.`);
    }
  };

  return (
    <Card className="min-w-0 flex-1 gap-0 py-0">
      <CardHeader className="flex-row items-center justify-between gap-3 border-b !py-4">
        <CardTitle className="flex flex-wrap items-center gap-2 text-base">
          {icon && <Icon name={icon} size={15} />} {title}
        </CardTitle>
        <Button type="button" size="sm" onClick={openCreate}>
          <Icon name="plus" size={13} /> Add {singular.toLowerCase()}
        </Button>
      </CardHeader>

      <div className="max-h-[300px] flex-1 overflow-y-auto px-4 pb-2 pt-1">
        {loading && <LoadingState message={`Loading ${title.toLowerCase()}…`} className="my-2" />}
        {!loading && items.length === 0 && (
          <p className="py-2 text-sm font-medium text-muted-foreground">No {title.toLowerCase()} added yet.</p>
        )}
        {items.map((item) => {
          const display = renderItem(item);
          return (
            <article className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1.5 py-2.5" key={item.id}>
              <div className="min-w-0 flex-1">
                {display.meta && <div className="mb-1 text-xs font-semibold text-muted-foreground">{display.meta}</div>}
                <h3 className="text-sm font-semibold">{display.title}</h3>
                {display.subtitle && <h4 className="mt-0.5 text-xs font-medium text-muted-foreground">{display.subtitle}</h4>}
                {display.description && <p className="mt-1 max-w-[760px] whitespace-pre-wrap text-sm leading-relaxed text-muted-foreground">{display.description}</p>}
                {display.link && (
                  <a className="mt-1.5 inline-flex items-center gap-1 text-xs font-semibold underline underline-offset-2 hover:text-primary" href={display.link} target="_blank" rel="noreferrer">
                    <Icon name="external" size={11} /> {display.linkLabel || "View details"}
                  </a>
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
          );
        })}
      </div>

      <DialogContent
        aria-label={`Edit ${singular.toLowerCase()}`}
        isOpen={formOpen}
        onOpenChange={(open) => !open && closeForm()}
      >
        <DialogHeader>
          <DialogTitle>
            {editingId ? `Update ${singular.toLowerCase()}` : `Add ${singular.toLowerCase()}`}
          </DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        <form className="grid gap-3 sm:grid-cols-2" onSubmit={saveItem}>
          {fields.map((field) => (
            <div key={field.name} className={`grid gap-1.5 ${field.wide ? "sm:col-span-2" : ""}`}>
              <Label>{field.label}</Label>
              {field.type === "textarea" ? (
                <Textarea
                  rows={field.rows || 4}
                  value={form[field.name]}
                  onChange={(event) => updateField(field.name, event.target.value)}
                  placeholder={field.placeholder}
                  required={field.required}
                />
              ) : (
                <Input
                  type={field.type || "text"}
                  value={form[field.name]}
                  onChange={(event) => updateField(field.name, event.target.value)}
                  placeholder={field.placeholder}
                  required={field.required}
                />
              )}
            </div>
          ))}
          <div className="flex flex-wrap items-center gap-2 sm:col-span-2">
            <Button type="submit" disabled={saving}>
              {saving ? (
                <span className="inline-flex items-center gap-1.5"><span className="h-2 w-2 animate-pulse rounded-full bg-primary-foreground" /> Saving…</span>
              ) : (
                <><Icon name={editingId ? "check" : "plus"} size={13} /> {editingId ? `Update ${singular.toLowerCase()}` : `Add ${singular.toLowerCase()}`}</>
              )}
            </Button>
            <Button variant="outline" type="button" onClick={closeForm} disabled={saving}>
              <Icon name="close" size={12} /> Cancel
            </Button>
          </div>
        </form>
      </DialogContent>

      <AlertDialogContent
        aria-label={`Confirm ${singular.toLowerCase()} deletion`}
        isOpen={Boolean(pendingDelete)}
        onOpenChange={(open) => !open && setPendingDelete(null)}
      >
        <AlertDialogHeader>
          <AlertDialogTitle>Delete this {singular.toLowerCase()}?</AlertDialogTitle>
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
