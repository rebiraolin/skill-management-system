import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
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
  Table,
  TableHeader,
  TableBody,
  TableRow,
  TableHead,
  TableCell,
} from "@/components/ui/table";
import { Checkbox } from "@/components/ui/checkbox";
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
import CollapsibleCard from "../common/CollapsibleCard";
import LoadingState from "../common/LoadingState";
import { useToastMessages } from "../common/toast";
import {
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from "@/components/ui/dialog";
import { apiGet, apiPost, apiDelete } from "../../api/client";

const VALID_TASKS = [
  ["resume_parsing", "Resume parsing"],
  ["jd_parsing", "JD parsing"],
  ["pii_verification", "PII verification"],
  ["employee_skill_leveling", "Employee skill leveling"],
  ["job_requirement_leveling", "Job requirement leveling"],
  ["skill_normalization", "Skill normalization"],
  ["quiz_generation", "Quiz generation"],
  ["spotlight_answer", "Spotlight answers"],
];

const TASK_LABELS = Object.fromEntries(VALID_TASKS);

/* What happens when a task has NO generative model assigned (mirrors the
   backend): these four degrade to the active decision model, and Spotlight
   falls back to keyword search - so their row should say that instead of a
   bare red "no model assigned". Resume/JD parsing and quiz generation truly
   require an LLM and keep the error text. */
const DECISION_FALLBACK_TASKS = new Set([
  "pii_verification",
  "employee_skill_leveling",
  "job_requirement_leveling",
  "skill_normalization",
]);
const HEURISTIC_FALLBACK_TASKS = new Set(["spotlight_answer"]);

const ADAPTERS = [
  ["openai_compatible", "OpenAI-compatible"],
  ["anthropic", "Anthropic (Messages API)"],
  ["cohere", "Cohere (v2 chat)"],
  ["system_one", "System One (Jev / Drex)"],
];

/** One-click starting points for Add provider: name, kind, wire format and
    base URL are filled in, only the key is left to paste. New vendors
    (Liquid, an OpenAI decision endpoint, ...) are added the same way -
    pick Custom, choose the adapter, paste the URL. */
const PROVIDER_PRESETS = [
  ["openai", "OpenAI", "llm", "openai_compatible", "https://api.openai.com/v1"],
  [
    "anthropic",
    "Anthropic",
    "llm",
    "anthropic",
    "https://api.anthropic.com/v1",
  ],
  [
    "mistral",
    "Mistral",
    "llm",
    "openai_compatible",
    "https://api.mistral.ai/v1",
  ],
  ["cohere", "Cohere", "llm", "cohere", "https://api.cohere.ai/v2"],
  [
    "liquid",
    "Liquid AI (decision)",
    "decision",
    "system_one",
    "https://api.liquid.ai/decisions",
  ],
  [
    "typesafe",
    "TypeSafe Jev (decision)",
    "decision",
    "system_one",
    "https://api.typesafe.ai",
  ],
  [
    "nace",
    "Nace Drex (decision)",
    "decision",
    "system_one",
    "https://drex.nace.ai",
  ],
  ["custom", "Custom", "llm", "openai_compatible", ""],
];

const STATUS_META = {
  ok: { variant: "success", label: "OK" },
  error: { variant: "destructive", label: "Error" },
  bad_key: { variant: "warning", label: "Bad key" },
  no_key: { variant: "secondary", label: "No API key" },
  empty: { variant: "secondary", label: "Empty response" },
  disabled: { variant: "secondary", label: "Off" },
};

function statusVariant(meta) {
  if (!meta) return "secondary";
  return meta.variant;
}

export default function LlmConfigManagement({ session }) {
  const accessToken = session?.access_token;
  const [providers, setProviders] = useState([]);
  const [models, setModels] = useState([]);
  const [status, setStatus] = useState(null);
  const [loading, setLoading] = useState(true);
  const [probing, setProbing] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  // Per-model check results: { [modelId]: { status, latency_ms, detail } }
  const [singleProbes, setSingleProbes] = useState({});

  const [providerDialog, setProviderDialog] = useState(null);
  const [modelDialog, setModelDialog] = useState(null);
  const [busy, setBusy] = useState("");
  // Expanded provider rows (models are nested under their provider).
  const [expanded, setExpanded] = useState(() => new Set());
  // Pending deletion target: { type: "provider" | "model", ...row }
  const [pendingDelete, setPendingDelete] = useState(null);

  // Same toast bus as every other admin card: a save is confirmed in the
  // corner even when the banner is scrolled out of view.
  useToastMessages([
    ["error", error],
    ["success", success],
  ]);

  const flash = (message) => {
    setSuccess(message);
    setTimeout(() => setSuccess(""), 4000);
  };

  /* Routing/Jev snapshot from config alone - no tokens spent. */
  const loadStatus = useCallback(
    async ({ probe = false } = {}) => {
      try {
        const result = await apiGet(
          `/admin/llm/status?probe=${probe ? "true" : "false"}`,
          { accessToken },
        );
        setStatus(result);
        if (probe) {
          // Fold the batch results into the per-model map so model rows
          // show live badges immediately.
          setSingleProbes((current) => ({
            ...current,
            ...Object.fromEntries(
              (result.models || []).map((m) => [m.model_id, m]),
            ),
          }));
        }
        return result;
      } catch (probeError) {
        setError(probeError.message);
        return null;
      }
    },
    [accessToken],
  );

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [providerResult, modelResult] = await Promise.all([
        apiGet("/admin/llm/providers", { accessToken }),
        apiGet("/admin/llm/models", { accessToken }),
      ]);
      setProviders(providerResult.providers || []);
      setModels(modelResult.models || []);
      // Refresh the routing panel alongside the rows so a save is visible
      // the moment the dialog closes.
      await loadStatus();
    } catch (loadError) {
      setError(loadError.message);
    } finally {
      setLoading(false);
    }
  }, [accessToken, loadStatus]);

  useEffect(() => {
    const timer = setTimeout(() => {
      load();
    }, 0);
    return () => clearTimeout(timer);
  }, [load]);

  const runProbe = async () => {
    setProbing(true);
    setError("");
    try {
      await loadStatus({ probe: true });
    } finally {
      setProbing(false);
    }
  };

  // The per-model "Check" button — one live probe, one row updates.
  const checkModel = async (model) => {
    const probeKey = model.model_id;
    setSingleProbes((current) => ({
      ...current,
      [probeKey]: { status: "checking" },
    }));
    try {
      const { result } = await apiPost(
        `/admin/llm/models/${model.id}/check`,
        {},
        { accessToken },
      );
      setSingleProbes((current) => ({ ...current, [probeKey]: result }));
    } catch (probeError) {
      setSingleProbes((current) => ({
        ...current,
        [probeKey]: { status: "error", detail: probeError.message },
      }));
    }
  };

  const modelsByProvider = useMemo(() => {
    const grouped = new Map();
    for (const model of models) {
      if (!grouped.has(model.provider_id)) grouped.set(model.provider_id, []);
      grouped.get(model.provider_id).push(model);
    }
    return grouped;
  }, [models]);

  const probeByModel = useMemo(
    () =>
      Object.fromEntries(
        (status?.models || []).map((m) => [`${m.provider}/${m.model_id}`, m]),
      ),
    [status],
  );

  const toggleExpanded = (providerId) => {
    setExpanded((current) => {
      const next = new Set(current);
      if (next.has(providerId)) next.delete(providerId);
      else next.add(providerId);
      return next;
    });
  };

  const deleteProvider = async (provider) => {
    setBusy(`del:${provider.id}`);
    try {
      await apiDelete(`/admin/llm/providers/${provider.id}`, { accessToken });
      flash("Provider deleted.");
      await load();
    } catch (deleteError) {
      setError(deleteError.message);
    } finally {
      setBusy("");
    }
  };

  const deleteModel = async (model) => {
    setBusy(`delm:${model.id}`);
    try {
      await apiDelete(`/admin/llm/models/${model.id}`, { accessToken });
      flash("Model deleted.");
      await load();
    } catch (deleteError) {
      setError(deleteError.message);
    } finally {
      setBusy("");
    }
  };

  return (
    <div className="flex flex-col gap-4">
      <Card className="gap-0 py-0">
        <CardHeader className="flex flex-row items-center justify-between border-b py-3.5">
          <CardTitle className="flex items-center gap-2 text-base">
            <Icon name="gauge" size={15} /> AI Providers
          </CardTitle>
          <div className="flex gap-2">
            <Button
              size="sm"
              variant="outline"
              onClick={runProbe}
              disabled={probing}
            >
              {probing ? (
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-2 w-2 animate-pulse rounded-full bg-foreground" />{" "}
                  Checking…
                </span>
              ) : (
                <>
                  <Icon name="play" size={12} /> Check all
                </>
              )}
            </Button>
            <Button
              size="sm"
              onClick={() =>
                setProviderDialog({
                  name: "",
                  display_name: "",
                  kind: "llm",
                  adapter: "openai_compatible",
                  base_url: "",
                  api_key: "",
                  notes: "",
                  sort_order: 100,
                })
              }
            >
              <Icon name="plus" size={12} /> Add provider
            </Button>
          </div>
        </CardHeader>
        <CardContent className="px-6 pb-4 pt-3">
          {loading ? (
            <LoadingState
              message="Loading AI configuration…"
              className="my-4"
            />
          ) : (
            <Table className="table-fixed">
              {/* Column widths come from the header, so the model rows that
                  appear on expand can never reflow it. */}
              <TableHeader>
                <TableRow>
                  <TableHead className="w-10" />
                  <TableHead className="w-[34%]">Provider</TableHead>
                  <TableHead className="w-24">Type</TableHead>
                  <TableHead className="w-[236px]">Details</TableHead>
                  <TableHead className="w-32">Status</TableHead>
                  <TableHead className="w-[200px] text-right">
                    Actions
                  </TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {providers.map((provider) => {
                  const providerModels =
                    modelsByProvider.get(provider.id) || [];
                  const routedModels = providerModels.filter(
                    (m) => m.enabled && (m.tasks || []).length,
                  ).length;
                  const enabledModels = providerModels.filter(
                    (m) => m.enabled,
                  ).length;
                  // Decision providers are never "routed" by task: they are
                  // reachable through the decision client when their model is
                  // on. Active = the one the pipeline is using right now.
                  const decisionActive =
                    provider.kind === "decision" &&
                    Boolean(status?.jev?.configured) &&
                    status?.jev?.provider === provider.name;
                  const isOpen = expanded.has(provider.id);
                  return (
                    <Fragment key={provider.id}>
                      <TableRow
                        className="cursor-pointer"
                        onClick={() => toggleExpanded(provider.id)}
                      >
                        <TableCell>
                          <Icon
                            name="chevronDown"
                            size={13}
                            className={`text-muted-foreground transition-transform ${isOpen ? "" : "-rotate-90"}`}
                          />
                        </TableCell>
                        <TableCell>
                          <div className="truncate font-medium">
                            {provider.display_name}
                          </div>
                          <div className="truncate text-xs text-muted-foreground">
                            {provider.name}
                          </div>
                        </TableCell>
                        <TableCell>
                          <Badge
                            variant={
                              provider.kind === "decision"
                                ? "warning"
                                : "outline"
                            }
                          >
                            {provider.kind === "decision" ? "Decision" : "LLM"}
                          </Badge>
                        </TableCell>
                        <TableCell>
                          {provider.has_key ? (
                            <Badge variant="success">
                              •••• {provider.api_key_last4}
                            </Badge>
                          ) : (
                            <Badge variant="secondary">No key</Badge>
                          )}
                        </TableCell>
                        <TableCell>
                          {provider.kind === "decision" ? (
                            !provider.has_key ? (
                              <Badge variant="warning" title="Add an API key">
                                Needs key
                              </Badge>
                            ) : decisionActive ? (
                              <Badge
                                variant="success"
                                title="This is the decision model the pipeline is calling"
                              >
                                Active
                              </Badge>
                            ) : enabledModels ? (
                              <Badge
                                variant="outline"
                                title="Key saved and model on, but another decision provider is active"
                              >
                                Standby
                              </Badge>
                            ) : (
                              <Badge
                                variant="warning"
                                title="Its model is switched off in the list below"
                              >
                                Idle
                              </Badge>
                            )
                          ) : !provider.has_key ? (
                            <Badge variant="warning" title="Add an API key">
                              Needs key
                            </Badge>
                          ) : !routedModels ? (
                            <Badge
                              variant="warning"
                              title="Key saved, but no model here has a task assigned"
                            >
                              Idle
                            </Badge>
                          ) : (
                            <Badge variant="success">
                              Ready · {routedModels}
                            </Badge>
                          )}
                        </TableCell>
                        <TableCell className="text-right">
                          <span
                            className="inline-flex flex-nowrap justify-end gap-1.5"
                            onClick={(event) => event.stopPropagation()}
                          >
                            <Button
                              size="sm"
                              variant="outline"
                              onClick={() =>
                                setProviderDialog({
                                  id: provider.id,
                                  name: provider.name,
                                  display_name: provider.display_name,
                                  kind: provider.kind,
                                  adapter: provider.adapter,
                                  base_url: provider.base_url,
                                  api_key: "",
                                  notes: provider.notes,
                                  sort_order: provider.sort_order ?? 100,
                                  has_key: provider.has_key,
                                  api_key_last4: provider.api_key_last4,
                                })
                              }
                            >
                              <Icon name="edit" size={11} /> Edit
                            </Button>
                            <Button
                              size="sm"
                              variant="outline"
                              disabled={busy === `del:${provider.id}`}
                              onClick={() =>
                                setPendingDelete({
                                  type: "provider",
                                  row: provider,
                                })
                              }
                              title={`Delete ${provider.display_name}`}
                            >
                              <Icon name="trash" size={11} />
                            </Button>
                          </span>
                        </TableCell>
                      </TableRow>
                      {isOpen &&
                        providerModels.map((model) => {
                          const probe =
                            singleProbes[model.model_id] ||
                            probeByModel[
                              `${model.provider_name}/${model.model_id}`
                            ];
                          const meta = STATUS_META[probe?.status];
                          const checking = probe?.status === "checking";
                          return (
                            <TableRow key={model.id} className="bg-muted/30">
                              <TableCell />
                              <TableCell>
                                <div className="min-w-0 pl-4">
                                  <div className="flex items-center gap-1.5 text-sm font-medium">
                                    <span className="min-w-0 truncate">
                                      {model.display_name}
                                    </span>
                                    {!model.enabled && (
                                      <Badge
                                        variant="secondary"
                                        className="shrink-0 text-[10px]"
                                      >
                                        off
                                      </Badge>
                                    )}
                                  </div>
                                  <div className="truncate font-mono text-xs text-muted-foreground">
                                    {model.model_id} · temp {model.temperature}{" "}
                                    · {model.max_tokens} tok
                                  </div>
                                </div>
                              </TableCell>
                              <TableCell className="text-xs text-muted-foreground">
                                {model.kind === "decision" ? "Decision" : "LLM"}
                              </TableCell>
                              <TableCell>
                                {model.kind === "decision" ? (
                                  <span className="text-xs text-muted-foreground">
                                    decision client
                                  </span>
                                ) : (model.tasks || []).length ? (
                                  <div className="flex flex-wrap gap-1">
                                    {model.tasks.slice(0, 3).map((task) => (
                                      <Badge
                                        key={task.task}
                                        variant="outline"
                                        className="text-[10px]"
                                      >
                                        {TASK_LABELS[task.task] || task.task}
                                      </Badge>
                                    ))}
                                    {model.tasks.length > 3 && (
                                      <Badge
                                        variant="outline"
                                        className="text-[10px]"
                                      >
                                        +{model.tasks.length - 3}
                                      </Badge>
                                    )}
                                  </div>
                                ) : (
                                  <span className="text-xs text-muted-foreground">
                                    no tasks
                                  </span>
                                )}
                              </TableCell>
                              <TableCell>
                                {probe ? (
                                  <span title={probe.detail}>
                                    <Badge variant={statusVariant(meta)}>
                                      {meta?.label || probe.status}
                                      {probe.latency_ms != null
                                        ? ` · ${probe.latency_ms}ms`
                                        : ""}
                                    </Badge>
                                  </span>
                                ) : (
                                  <span className="text-xs text-muted-foreground">
                                    —
                                  </span>
                                )}
                              </TableCell>
                              <TableCell className="text-right">
                                <span className="inline-flex flex-nowrap justify-end gap-1.5">
                                  <Button
                                    size="sm"
                                    variant="outline"
                                    disabled={checking}
                                    onClick={() => checkModel(model)}
                                    title="Send a tiny test request to this model"
                                  >
                                    {checking ? (
                                      <span className="inline-flex items-center gap-1.5">
                                        <span className="h-2 w-2 animate-pulse rounded-full bg-foreground" />{" "}
                                        …
                                      </span>
                                    ) : (
                                      <>
                                        <Icon name="play" size={11} /> Check
                                      </>
                                    )}
                                  </Button>
                                  <Button
                                    size="sm"
                                    variant="outline"
                                    onClick={() =>
                                      setModelDialog({
                                        id: model.id,
                                        provider_id: model.provider_id,
                                        model_id: model.model_id,
                                        display_name: model.display_name,
                                        kind: model.kind,
                                        max_tokens: model.max_tokens,
                                        temperature: model.temperature,
                                        priority: model.priority,
                                        enabled: model.enabled,
                                        tasks: (model.tasks || []).map(
                                          (t) => t.task,
                                        ),
                                      })
                                    }
                                  >
                                    <Icon name="edit" size={11} /> Edit
                                  </Button>
                                  <Button
                                    size="sm"
                                    variant="outline"
                                    disabled={busy === `delm:${model.id}`}
                                    onClick={() =>
                                      setPendingDelete({
                                        type: "model",
                                        row: model,
                                      })
                                    }
                                    title={`Delete ${model.display_name}`}
                                  >
                                    <Icon name="trash" size={11} />
                                  </Button>
                                </span>
                              </TableCell>
                            </TableRow>
                          );
                        })}
                      {isOpen && (
                        <TableRow
                          key={`${provider.id}-add`}
                          className="bg-muted/30"
                        >
                          <TableCell />
                          <TableCell colSpan={5}>
                            <Button
                              size="sm"
                              variant="ghost"
                              className="ml-4"
                              onClick={() =>
                                setModelDialog({
                                  provider_id: provider.id,
                                  model_id: "",
                                  display_name: "",
                                  kind: provider.kind,
                                  max_tokens: 4096,
                                  temperature: 0.2,
                                  priority: 100,
                                  enabled: true,
                                  tasks: [],
                                })
                              }
                            >
                              <Icon name="plus" size={11} /> Add model to{" "}
                              {provider.display_name}
                            </Button>
                          </TableCell>
                        </TableRow>
                      )}
                    </Fragment>
                  );
                })}
                {!providers.length && (
                  <TableRow>
                    <TableCell
                      colSpan={6}
                      className="py-8 text-center text-sm text-muted-foreground"
                    >
                      No providers configured yet.
                    </TableCell>
                  </TableRow>
                )}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      {status && (
        <CollapsibleCard
          title="Effective routing"
          icon="chart"
          defaultOpen={false}
          meta={
            status.jev ? (
              <Badge
                variant={status.jev.configured ? "success" : "secondary"}
                className="text-[10px]"
              >
                Decision:{" "}
                {status.jev.configured
                  ? `${status.jev.provider} · ${status.jev.model} · in use`
                  : "off"}
              </Badge>
            ) : null
          }
        >
          <div className="flex flex-col gap-3 px-6 py-4">
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-muted-foreground">
              <span>Config source:</span>
              <Badge
                variant={
                  status.config_source === "database" ? "outline" : "warning"
                }
              >
                {status.config_source === "database"
                  ? "admin database"
                  : "yaml bootstrap"}
              </Badge>
              <span className="ml-4">Decision model:</span>
              <Badge variant={status.jev?.configured ? "success" : "secondary"}>
                {status.jev?.configured
                  ? `${status.jev.provider} · ${status.jev.model} · in use${
                      status.jev.priority != null
                        ? ` (priority ${status.jev.priority})`
                        : ""
                    }${status.jev.source === "env" ? " · from .env" : ""}`
                  : "disabled"}
              </Badge>
            </div>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Task</TableHead>
                  <TableHead>Models in order</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {Object.entries(status.task_routes || {}).map(
                  ([task, routes]) => (
                    <TableRow key={task}>
                      <TableCell className="text-sm font-medium">
                        {TASK_LABELS[task] || task}
                      </TableCell>
                      <TableCell>
                        {routes.length ? (
                          <div className="flex flex-wrap gap-1">
                            {routes.map((route, index) => (
                              <Badge
                                key={`${route.provider}-${route.model_id}`}
                                variant="outline"
                                className="text-[10px]"
                              >
                                {index + 1}. {route.provider}/{route.model_id}
                              </Badge>
                            ))}
                          </div>
                        ) : DECISION_FALLBACK_TASKS.has(task) &&
                          status.jev?.configured ? (
                          <span className="text-xs font-medium text-muted-foreground">
                            no LLM, default: ({status.jev.provider}·
                            {status.jev.model})
                          </span>
                        ) : HEURISTIC_FALLBACK_TASKS.has(task) ? (
                          <span className="text-xs font-medium text-muted-foreground">
                            no LLM — default: keyword search
                          </span>
                        ) : (
                          <span className="text-xs font-medium text-destructive">
                            no model assigned
                          </span>
                        )}
                      </TableCell>
                    </TableRow>
                  ),
                )}
              </TableBody>
            </Table>
          </div>
        </CollapsibleCard>
      )}

      {providerDialog && (
        <ProviderDialog
          draft={providerDialog}
          onClose={() => setProviderDialog(null)}
          onSaved={async () => {
            setProviderDialog(null);
            flash("Provider saved.");
            await load();
          }}
          accessToken={accessToken}
        />
      )}
      {modelDialog && (
        <ModelDialog
          draft={modelDialog}
          providers={providers}
          onClose={() => setModelDialog(null)}
          onSaved={async () => {
            setModelDialog(null);
            flash("Model saved.");
            await load();
          }}
          accessToken={accessToken}
        />
      )}

      <AlertDialogContent
        aria-label="Confirm deletion"
        isOpen={Boolean(pendingDelete)}
        onOpenChange={(open) => !open && setPendingDelete(null)}
      >
        <AlertDialogHeader>
          <AlertDialogTitle>
            {pendingDelete?.type === "provider"
              ? `Delete provider “${pendingDelete?.row?.display_name}”?`
              : `Delete model “${pendingDelete?.row?.display_name || pendingDelete?.row?.model_id}”?`}
          </AlertDialogTitle>
          <AlertDialogDescription>
            {pendingDelete?.type === "provider"
              ? "All of its models are removed with it, and the pipeline falls back to the remaining providers. This cannot be undone."
              : "Tasks it served fall back to the next model in their routing order. This cannot be undone."}
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Cancel</AlertDialogCancel>
          <AlertDialogAction
            slot="close"
            onPress={() => {
              if (!pendingDelete) return;
              if (pendingDelete.type === "provider")
                deleteProvider(pendingDelete.row);
              else deleteModel(pendingDelete.row);
            }}
          >
            Delete
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </div>
  );
}

function ProviderDialog({ draft, onClose, onSaved, accessToken }) {
  const [form, setForm] = useState(draft);
  const [saving, setSaving] = useState(false);
  const [localError, setLocalError] = useState("");
  const set = (patch) => setForm((current) => ({ ...current, ...patch }));

  const save = async () => {
    if (!form.name.trim() || !form.base_url.trim()) {
      setLocalError("Name and base URL are required.");
      return;
    }
    setSaving(true);
    setLocalError("");
    try {
      const key = form.api_key.trim();
      await apiPost(
        "/admin/llm/providers",
        {
          name: form.name.trim(),
          display_name: form.display_name.trim(),
          kind: form.kind,
          adapter: form.adapter,
          base_url: form.base_url.trim(),
          // Empty = keep the stored key; the backend handles this.
          api_key: key,
          notes: form.notes,
          sort_order: Number(form.sort_order) || 100,
        },
        { accessToken },
      );
      await onSaved();
    } catch (saveError) {
      setLocalError(saveError.message);
      setSaving(false);
    }
  };

  return (
    <DialogContent
      isOpen
      onOpenChange={(open) => !open && onClose()}
      className="max-w-[520px]"
    >
      <DialogHeader>
        <DialogTitle>
          {draft.id
            ? `Edit ${draft.display_name || draft.name}`
            : "Add provider"}
        </DialogTitle>
      </DialogHeader>
      <div className="grid gap-3">
        {!draft.id && (
          <div className="grid gap-1.5">
            <Label>Template</Label>
            <Select
              selectedKey={form.preset || null}
              onSelectionChange={(key) => {
                const preset = PROVIDER_PRESETS.find(
                  ([id]) => id === String(key),
                );
                if (!preset) return;
                const [, label, kind, adapter, baseUrl] = preset;
                set({
                  preset: String(key),
                  name: String(key),
                  display_name: label.replace(/ \(decision\)$/, ""),
                  kind,
                  adapter,
                  base_url: baseUrl,
                });
              }}
              aria-label="Provider template"
            >
              <SelectTrigger>
                <SelectValue placeholder="Start from a template…" />
              </SelectTrigger>
              <SelectContent>
                {PROVIDER_PRESETS.map(([id, label]) => (
                  <SelectItem key={id} id={id}>
                    {label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        )}
        <div className="grid grid-cols-2 gap-3">
          <div className="grid gap-1.5">
            <Label htmlFor="provider-name">Name</Label>
            <Input
              id="provider-name"
              value={form.name}
              disabled={Boolean(draft.id)}
              onChange={(event) => set({ name: event.target.value })}
              placeholder="openai"
            />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="provider-display">Display name</Label>
            <Input
              id="provider-display"
              value={form.display_name}
              onChange={(event) => set({ display_name: event.target.value })}
              placeholder="OpenAI"
            />
          </div>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <div className="grid gap-1.5">
            <Label>Type</Label>
            <Select
              selectedKey={form.kind}
              onSelectionChange={(key) =>
                set({
                  kind: key,
                  adapter:
                    key === "decision"
                      ? "system_one"
                      : form.adapter === "system_one"
                        ? "openai_compatible"
                        : form.adapter,
                })
              }
              aria-label="Provider type"
            >
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem id="llm">LLM</SelectItem>
                <SelectItem id="decision">Decision</SelectItem>
              </SelectContent>
            </Select>
          </div>
          <div className="grid gap-1.5">
            <Label>Adapter</Label>
            <Select
              selectedKey={form.adapter}
              onSelectionChange={(key) => set({ adapter: key })}
              aria-label="Adapter"
            >
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {ADAPTERS.filter(([value]) =>
                  form.kind === "decision"
                    ? value === "system_one"
                    : value !== "system_one",
                ).map(([value, label]) => (
                  <SelectItem key={value} id={value}>
                    {label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor="provider-url">Base URL</Label>
          <Input
            id="provider-url"
            value={form.base_url}
            onChange={(event) => set({ base_url: event.target.value })}
            placeholder="https://api.openai.com/v1"
          />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor="provider-key">
            API key{" "}
            {draft.id && (
              <span className="text-xs text-muted-foreground">
                (leave blank to keep)
              </span>
            )}
          </Label>
          <Input
            id="provider-key"
            type="password"
            value={form.api_key}
            onChange={(event) => set({ api_key: event.target.value })}
            autoComplete="off"
            placeholder={
              draft.has_key
                ? `•••••••••••• ${draft.api_key_last4} — stored`
                : "No API key stored"
            }
          />
          {draft.has_key && (
            <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <Icon name="checkCircle" size={12} className="text-chart-2" />
              Key ending in {draft.api_key_last4} is saved. Typing replaces it.
            </p>
          )}
        </div>
        {localError && <p className="text-sm text-destructive">{localError}</p>}
      </div>
      <DialogFooter>
        <Button variant="outline" onClick={onClose} disabled={saving}>
          Cancel
        </Button>
        <Button onClick={save} disabled={saving}>
          {saving ? "Saving…" : "Save provider"}
        </Button>
      </DialogFooter>
    </DialogContent>
  );
}

function ModelDialog({ draft, providers, onClose, onSaved, accessToken }) {
  const [form, setForm] = useState(draft);
  const [saving, setSaving] = useState(false);
  const [localError, setLocalError] = useState("");
  const set = (patch) => setForm((current) => ({ ...current, ...patch }));
  const isDecision = form.kind === "decision";

  const toggleTask = (task) => {
    const next = form.tasks.includes(task)
      ? form.tasks.filter((t) => t !== task)
      : [...form.tasks, task];
    // Routing work to a model implies it should serve traffic; unchecking
    // the last task leaves `enabled` alone so an explicit On/Off wins.
    set(
      next.length > form.tasks.length
        ? { tasks: next, enabled: true }
        : { tasks: next },
    );
  };

  const save = async () => {
    if (!form.provider_id || !form.model_id.trim()) {
      setLocalError("Provider and model id are required.");
      return;
    }
    setSaving(true);
    setLocalError("");
    try {
      await apiPost(
        "/admin/llm/models",
        {
          provider_id: form.provider_id,
          model_id: form.model_id.trim(),
          display_name: form.display_name.trim(),
          kind: form.kind,
          max_tokens: Number(form.max_tokens) || 4096,
          temperature: Number(form.temperature),
          priority: Number(form.priority) || 100,
          enabled: Boolean(form.enabled),
          // Decision models are reached through the decision client, not
          // the task router, so they never carry assignments.
          tasks: isDecision ? [] : form.tasks,
        },
        { accessToken },
      );
      await onSaved();
    } catch (saveError) {
      setLocalError(saveError.message);
      setSaving(false);
    }
  };

  return (
    <DialogContent
      isOpen
      onOpenChange={(open) => !open && onClose()}
      className="max-w-[560px]"
    >
      <DialogHeader>
        <DialogTitle>
          {draft.id
            ? `Edit ${draft.display_name || draft.model_id}`
            : "Add model"}
        </DialogTitle>
      </DialogHeader>
      <div className="grid gap-3">
        <div className="grid grid-cols-2 gap-3">
          <div className="grid gap-1.5">
            <Label>Provider</Label>
            <Select
              selectedKey={form.provider_id}
              onSelectionChange={(key) => set({ provider_id: key })}
              aria-label="Provider"
            >
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {providers.map((provider) => (
                  <SelectItem key={provider.id} id={provider.id}>
                    {provider.display_name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="model-kind">Kind</Label>
            <Select
              selectedKey={form.kind}
              onSelectionChange={(key) => set({ kind: key, tasks: [] })}
              aria-label="Model kind"
            >
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem id="llm">LLM</SelectItem>
                <SelectItem id="decision">Decision</SelectItem>
              </SelectContent>
            </Select>
          </div>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <div className="grid gap-1.5">
            <Label htmlFor="model-id">Model id</Label>
            <Input
              id="model-id"
              value={form.model_id}
              onChange={(event) => set({ model_id: event.target.value })}
              placeholder="gpt-4.1-mini"
            />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="model-display">Display name</Label>
            <Input
              id="model-display"
              value={form.display_name}
              onChange={(event) => set({ display_name: event.target.value })}
              placeholder="GPT-4.1 mini"
            />
          </div>
        </div>
        <div className="grid grid-cols-3 gap-3">
          <div className="grid gap-1.5">
            <Label htmlFor="model-tokens">Max tokens</Label>
            <Input
              id="model-tokens"
              type="number"
              min="64"
              value={form.max_tokens}
              onChange={(event) => set({ max_tokens: event.target.value })}
            />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="model-temp">Temp</Label>
            <Input
              id="model-temp"
              type="number"
              step="0.1"
              min="0"
              max="2"
              value={form.temperature}
              onChange={(event) => set({ temperature: event.target.value })}
            />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="model-priority">Priority</Label>
            <Input
              id="model-priority"
              type="number"
              min="0"
              value={form.priority}
              onChange={(event) => set({ priority: event.target.value })}
              title="Lower number = higher priority: models are tried in ascending order."
            />
            <span className="text-[11px] text-muted-foreground">
              Lower runs first
            </span>
          </div>
        </div>

        <div className="flex items-center justify-between gap-3 rounded-lg border px-3 py-2.5">
          <p className="text-sm font-medium">Enabled</p>
          <Switch
            isSelected={Boolean(form.enabled)}
            onChange={(next) => set({ enabled: next })}
            aria-label="Model enabled"
            className="shrink-0"
          />
        </div>

        {isDecision ? null : (
          <div className="grid gap-1.5">
            <div className="flex items-baseline justify-between">
              <Label htmlFor="model-tasks">Tasks</Label>
              <span className="text-xs tabular-nums text-muted-foreground">
                {form.tasks.length} of {VALID_TASKS.length} assigned
              </span>
            </div>
            <div
              id="model-tasks"
              className="grid grid-cols-2 gap-x-3 gap-y-0.5 rounded-lg border p-2"
            >
              {VALID_TASKS.map(([value, label]) => (
                <Checkbox
                  key={value}
                  isSelected={form.tasks.includes(value)}
                  onChange={() => toggleTask(value)}
                  className="rounded-md px-1.5 py-1 hover:bg-muted/60"
                >
                  <span className="truncate text-sm">{label}</span>
                </Checkbox>
              ))}
            </div>
          </div>
        )}
        {localError && <p className="text-sm text-destructive">{localError}</p>}
      </div>
      <DialogFooter>
        <Button variant="outline" onClick={onClose} disabled={saving}>
          Cancel
        </Button>
        <Button onClick={save} disabled={saving}>
          {saving ? "Saving…" : "Save model"}
        </Button>
      </DialogFooter>
    </DialogContent>
  );
}
