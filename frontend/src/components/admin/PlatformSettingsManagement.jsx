import { useCallback, useEffect, useMemo, useState } from "react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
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
import LoadingState from "../common/LoadingState";
import { apiGet, apiPost, apiDelete } from "../../api/client";

/* Settings grouped into named sections so the page reads like a settings
   app instead of a flat key/value dump. Keys not listed here (admin-added
   rows) land in "Other", last. */
const CATEGORIES = [
  {
    label: "Limits & uploads",
    keys: [
      "max_upload_mb",
      "parse_rate_limit_per_hour",
      "quiz_rate_limit_per_min",
    ],
  },
  {
    label: "AI",
    keys: ["jev_enabled"],
  },
  {
    label: "Signups",
    keys: [
      "signup_open",
      "signup_allowed_domains",
      "signup_domain_enforcement",
    ],
  },
  {
    label: "Demo",
    keys: ["demo_mode"],
  },
];
const OTHER_CATEGORY = "Other";

/** Known enum settings, rendered as a dropdown instead of free text. */
const SETTING_OPTIONS = {
  signup_domain_enforcement: [
    ["enforce", "Enforce — reject signups outside the list"],
    ["report", "Report — allow, but log a notice"],
    ["off", "Off — no domain check"],
  ],
};
const CATEGORY_BY_KEY = new Map(
  CATEGORIES.flatMap((category) =>
    category.keys.map((key) => [key, category.label]),
  ),
);

/* Platform settings editor. All rows save together with one button pinned
   to the bottom of the list; the description of each setting is a hover
   tooltip on its label instead of permanent help text. Built-in settings
   (seeded by the migration) can be edited but not deleted; only
   admin-created rows show the delete button. There is deliberately no
   "add setting" form: new knobs belong in the migration where they get a
   default, a type, and documentation. */
export default function PlatformSettingsManagement({ session }) {
  const accessToken = session?.access_token;
  const [settings, setSettings] = useState([]);
  const [drafts, setDrafts] = useState({});
  const [loading, setLoading] = useState(true);
  const [busyKey, setBusyKey] = useState("");
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [pendingDelete, setPendingDelete] = useState(null);

  useToastMessages([
    ["error", error],
    ["success", success],
  ]);

  const flash = (message) => {
    setSuccess(message);
    setTimeout(() => setSuccess(""), 4000);
  };

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const result = await apiGet("/admin/settings", { accessToken });
      const rows = result.settings || [];
      setSettings(rows);
      setDrafts(Object.fromEntries(rows.map((row) => [row.key, row.value])));
    } catch (loadError) {
      setError(loadError.message);
    } finally {
      setLoading(false);
    }
  }, [accessToken]);

  useEffect(() => {
    const timer = setTimeout(() => {
      load();
    }, 0);
    return () => clearTimeout(timer);
  }, [load]);

  const dirtyKeys = settings
    .filter((row) => String(drafts[row.key] ?? row.value) !== String(row.value))
    .map((row) => row.key);

  /* Declared categories in order, then everything else under "Other". */
  const groups = useMemo(() => {
    const byLabel = new Map();
    for (const row of settings) {
      const label = CATEGORY_BY_KEY.get(row.key) || OTHER_CATEGORY;
      if (!byLabel.has(label)) byLabel.set(label, []);
      byLabel.get(label).push(row);
    }
    return [...CATEGORIES.map((c) => c.label), OTHER_CATEGORY]
      .filter((label) => byLabel.has(label))
      .map((label) => ({ label, rows: byLabel.get(label) }));
  }, [settings]);

  const saveAll = async () => {
    if (!dirtyKeys.length) return;
    setBusyKey("all");
    setError("");
    try {
      // Sequential on purpose: each row is validated server-side and a
      // failure should name exactly which setting was rejected.
      for (const key of dirtyKeys) {
        const row = settings.find((r) => r.key === key);
        await apiPost(
          "/admin/settings",
          {
            key,
            value: String(drafts[key] ?? row.value),
            value_type: row.value_type,
            label: row.label,
            description: row.description,
          },
          { accessToken },
        );
      }
      flash(
        dirtyKeys.length === 1
          ? "Setting saved."
          : `${dirtyKeys.length} settings saved.`,
      );
      await load();
      // Let the app re-read the demo state right away: with demo mode off,
      // anyone viewing as another role is automatically themselves again.
      window.dispatchEvent(new CustomEvent("skillgraph:demo-state-changed"));
    } catch (saveError) {
      setError(saveError.message);
    } finally {
      setBusyKey("");
    }
  };

  const remove = async (row) => {
    setBusyKey(row.key);
    setError("");
    try {
      await apiDelete(`/admin/settings/${encodeURIComponent(row.key)}`, {
        accessToken,
      });
      flash(`Deleted ${row.key}.`);
      await load();
    } catch (deleteError) {
      setError(deleteError.message);
    } finally {
      setBusyKey("");
    }
  };

  return (
    <Card className="gap-0 py-0">
      <CardHeader className="flex flex-row items-center justify-between border-b !py-3.5">
        <CardTitle className="flex items-center gap-2 text-base">
          <Icon name="admin" size={15} /> Platform Settings
        </CardTitle>
        {!loading && settings.length > 0 && (
          <span className="text-xs text-muted-foreground">
            {settings.length} setting{settings.length === 1 ? "" : "s"}
          </span>
        )}
      </CardHeader>
      <CardContent className="flex flex-col gap-3 px-6 py-4 pb-4">
        {loading ? (
          <LoadingState message="Loading settings…" className="my-2" />
        ) : (
          <>
            {/* CATEGORIES are the grid: each category is one compact card
                with its settings stacked inside, so the page reads like a
                settings app instead of a flat two-column dump. */}
            <div className="grid gap-4 sm:grid-cols-2">
              {groups.map(({ label, rows }) => (
                <section
                  key={label}
                  aria-label={label}
                  className="overflow-hidden rounded-lg border"
                >
                  <div className="flex items-center gap-2 border-b bg-muted/50 px-3 py-1.5">
                    <span className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                      {label}
                    </span>
                    <span className="ml-auto text-[11px] tabular-nums text-muted-foreground">
                      {rows.length}
                    </span>
                  </div>
                  <ul>
                    {rows.map((row) => (
                      <li
                        key={row.key}
                        className="flex items-center justify-between gap-3 px-3 py-2"
                      >
                        <div className="flex min-w-0 items-center gap-1.5">
                          <span
                            className="truncate text-sm font-medium decoration-muted-foreground/40 underline-offset-4"
                            title={row.description || row.key}
                          >
                            {row.label || row.key}
                          </span>
                          <Badge
                            variant="outline"
                            className="shrink-0 text-[9px]"
                          >
                            {row.value_type}
                          </Badge>
                        </div>
                        <div className="flex shrink-0 items-center gap-1.5">
                          {row.value_type === "boolean" ? (
                            <Switch
                              isSelected={
                                String(drafts[row.key] ?? row.value) === "true"
                              }
                              onChange={(checked) =>
                                setDrafts((current) => ({
                                  ...current,
                                  [row.key]: String(checked),
                                }))
                              }
                              aria-label={row.label || row.key}
                            />
                          ) : SETTING_OPTIONS[row.key] ? (
                            <Select
                              selectedKey={String(drafts[row.key] ?? row.value)}
                              onSelectionChange={(key) =>
                                setDrafts((current) => ({
                                  ...current,
                                  [row.key]: String(key),
                                }))
                              }
                              aria-label={row.label || row.key}
                            >
                              <SelectTrigger className="h-8 w-[280px]">
                                <SelectValue />
                              </SelectTrigger>
                              <SelectContent>
                                {SETTING_OPTIONS[row.key].map(
                                  ([value, label]) => (
                                    <SelectItem key={value} id={value}>
                                      {label}
                                    </SelectItem>
                                  ),
                                )}
                              </SelectContent>
                            </Select>
                          ) : (
                            <Input
                              className="h-8 w-40 font-mono text-xs"
                              type={
                                row.value_type === "number" ? "number" : "text"
                              }
                              value={String(drafts[row.key] ?? row.value)}
                              onChange={(event) =>
                                setDrafts((current) => ({
                                  ...current,
                                  [row.key]: event.target.value,
                                }))
                              }
                              aria-label={row.label || row.key}
                            />
                          )}
                          {!row.is_builtin && (
                            <Button
                              size="sm"
                              variant="outline"
                              disabled={busyKey === row.key}
                              onClick={() => setPendingDelete(row)}
                              title="Delete this setting"
                            >
                              <Icon name="trash" size={11} />
                            </Button>
                          )}
                        </div>
                      </li>
                    ))}
                  </ul>
                </section>
              ))}
            </div>

            <div className="flex justify-end border-t pt-3">
              <Button
                size="sm"
                disabled={!dirtyKeys.length || busyKey === "all"}
                onClick={saveAll}
              >
                {busyKey === "all" ? (
                  "Saving…"
                ) : (
                  <>
                    <Icon name="save" size={13} /> Save all
                    {dirtyKeys.length > 0 && ` (${dirtyKeys.length})`}
                  </>
                )}
              </Button>
            </div>
          </>
        )}

        <AlertDialogContent
          aria-label="Confirm setting deletion"
          isOpen={Boolean(pendingDelete)}
          onOpenChange={(open) => !open && setPendingDelete(null)}
        >
          <AlertDialogHeader>
            <AlertDialogTitle>
              Delete setting “{pendingDelete?.key}”?
            </AlertDialogTitle>
            <AlertDialogDescription>
              Anything relying on this setting falls back to its code default.
              This cannot be undone.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              slot="close"
              onPress={() => pendingDelete && remove(pendingDelete)}
            >
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </CardContent>
    </Card>
  );
}
