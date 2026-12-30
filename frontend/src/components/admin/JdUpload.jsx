import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { Checkbox } from "@/components/ui/checkbox";
import {
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  AlertDialogContent,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogCancel,
  AlertDialogAction,
} from "@/components/ui/alert-dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
} from "@/components/ui/dropdown-menu";
import Icon from "../common/Icon";
import CollapsibleCard from "../common/CollapsibleCard";
import LevelPicker from "../common/LevelPicker";
import { useToastMessages } from "../common/toast";
import { apiGet, apiPost } from "../../api/client";
import { plainText } from "../../lib/text";
import { supabase } from "../../lib/supabaseClient";

const ALLOWED_EXTENSIONS = new Set(["pdf", "docx", "txt"]);
const MIME_BY_EXTENSION = {
  pdf: "application/pdf",
  docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  txt: "text/plain",
};
const FILE_INPUT_CLASS =
  "w-full cursor-pointer rounded-md border border-input bg-card p-1.5 text-xs text-muted-foreground shadow-sm file:mr-2.5 file:rounded-[4px] file:border-0 file:bg-primary file:px-2.5 file:py-1 file:text-xs file:font-semibold file:text-primary-foreground hover:file:bg-primary/90 disabled:cursor-not-allowed disabled:opacity-50";

/* Upload a JD, see WHAT WILL BE CREATED before anything is stored, edit it,
   then publish. Publish writes roles + role_requirements (+ alternative
   groups) in one reviewed step. */
export default function JdUpload({ session, onRolePublished }) {
  const [file, setFile] = useState(null);
  const [stage, setStage] = useState("idle"); // idle|parsing|editing|publishing|published|failed
  const [error, setError] = useState("");
  const [draft, setDraft] = useState(null);
  const [jobRef, setJobRef] = useState(null); // { documentId, jobId }
  const [result, setResult] = useState(null);
  // "Decision model only": parse via the decision model path (like the
  // resume uploader's skills-only), skipping generative LLM leveling.
  const [decisionOnly, setDecisionOnly] = useState(false);
  // Collapsed until there is something to show: the upload box only opens
  // on request, and re-opens itself the moment a draft exists.
  const [open, setOpen] = useState(false);
  // Leaving the review modal (close, click-away, Discard) asks first.
  const [discardPrompt, setDiscardPrompt] = useState(false);
  // Upload cap from the API (platform_settings.max_upload_mb).
  const [maxUploadMb, setMaxUploadMb] = useState(10);
  useToastMessages([
    ["error", error],
    [
      "success",
      result ? `Role “${result.role_name}” was published.` : "",
    ],
  ]);

  const adminId = session?.user?.id;
  const busy = stage === "parsing" || stage === "publishing";

  useEffect(() => {
    let active = true;
    apiGet("/analysis/limits", { accessToken: session?.access_token })
      .then((limits) => {
        if (active && limits?.max_upload_mb > 0) {
          setMaxUploadMb(limits.max_upload_mb);
        }
      })
      .catch(() => {
        // Keep the default; the server still enforces the real cap.
      });
    return () => {
      active = false;
    };
  }, [session?.access_token]);

  const chooseFile = (event) => {
    setFile(event.target.files?.[0] || null);
    setStage("idle");
    setError("");
    setDraft(null);
    setResult(null);
  };

  const reset = () => {
    setFile(null);
    setStage("idle");
    setOpen(false);
    setError("");
    setDraft(null);
    setJobRef(null);
    setResult(null);
  };

  const runPreview = async (event) => {
    event.preventDefault();
    if (!supabase || !adminId || !file) return;

    setError("");
    setResult(null);
    const extension = file.name.split(".").pop()?.toLowerCase() || "";
    if (!ALLOWED_EXTENSIONS.has(extension)) {
      setError("Choose a PDF, DOCX, or TXT job description.");
      return;
    }
    if (file.size > maxUploadMb * 1024 * 1024) {
      setError(`The job description must be ${maxUploadMb} MB or smaller.`);
      return;
    }

    const safeName = file.name.replace(/[^a-zA-Z0-9._-]+/g, "-");
    const storagePath = `${adminId}/jd-${crypto.randomUUID()}-${safeName}`;
    const mimeType = file.type || MIME_BY_EXTENSION[extension];

    try {
      setStage("parsing");
      setOpen(true);
      const { error: uploadError } = await supabase.storage
        .from("documents")
        .upload(storagePath, file, { contentType: mimeType, upsert: false });
      if (uploadError) throw uploadError;

      const { data: document, error: documentError } = await supabase
        .from("documents")
        .insert({
          uploaded_by: adminId,
          file_name: file.name,
          file_type: "job_description",
          storage_path: storagePath,
          mime_type: mimeType,
          file_size: file.size,
        })
        .select("id")
        .single();
      if (documentError) {
        await supabase.storage.from("documents").remove([storagePath]);
        throw documentError;
      }

      const { data: job, error: jobError } = await supabase
        .from("llm_parse_jobs")
        .insert({
          document_id: document.id,
          parse_type: "job_description",
          status: "pending",
        })
        .select("id")
        .single();
      if (jobError) throw jobError;

      const preview = await apiPost(
        "/analysis/jd-preview",
        {
          document_id: document.id,
          llm_parse_job_id: job.id,
          decision_only: decisionOnly,
        },
        { accessToken: session.access_token },
      );
      // Unwrap any {"text": ...} the model left in a string field.
      setDraft({
        ...preview.draft,
        role_name: plainText(preview.draft?.role_name),
        mandatory: (preview.draft?.mandatory || []).map((req) => ({
          ...req,
          label: plainText(req.label),
          evidence: (req.evidence || []).map(plainText),
        })),
        alternative_groups: (preview.draft?.alternative_groups || []).map(
          (group) => ({
            ...group,
            options: (group.options || []).map((option) => ({
              ...option,
              skills: (option.skills || []).map((req) => ({
                ...req,
                label: plainText(req.label),
                evidence: (req.evidence || []).map(plainText),
              })),
            })),
          }),
        ),
      });
      setJobRef({ documentId: document.id, jobId: job.id });
      setStage("editing");
    } catch (uploadError) {
      console.error("JD preview failed:", uploadError);
      setError(uploadError.message || "The job description could not be processed.");
      setStage("failed");
    }
  };

  const publish = async () => {
    if (!draft || !jobRef) return;
    setStage("publishing");
    setError("");
    try {
      const published = await apiPost(
        "/analysis/jd-publish",
        {
          document_id: jobRef.documentId,
          llm_parse_job_id: jobRef.jobId,
          draft,
        },
        { accessToken: session.access_token },
      );
      setResult(published);
      setStage("published");
      onRolePublished?.(published);
    } catch (publishError) {
      setError(publishError.message || "Publishing the role failed.");
      setStage("editing");
    }
  };

  /* Draft edit helpers */
  const setName = (role_name) =>
    setDraft((d) => ({ ...d, role_name }));

  const setMandatoryLevel = (index, required_level) =>
    setDraft((d) => ({
      ...d,
      mandatory: d.mandatory.map((r, i) =>
        i === index ? { ...r, required_level } : r,
      ),
    }));

  const removeMandatory = (index) =>
    setDraft((d) => ({
      ...d,
      mandatory: d.mandatory.filter((_, i) => i !== index),
    }));

  const setOptionLevel = (gi, oi, si, required_level) =>
    setDraft((d) => ({
      ...d,
      alternative_groups: d.alternative_groups.map((g, i) =>
        i !== gi
          ? g
          : {
              ...g,
              options: g.options.map((o, j) =>
                j !== oi
                  ? o
                  : {
                      ...o,
                      skills: o.skills.map((s, k) =>
                        k !== si ? s : { ...s, required_level },
                      ),
                    },
              ),
            },
      ),
    }));

  /* Stack <-> required moves. The model's split between "must have" and
     "one of these stacks" is a PROPOSAL; these buttons are how the admin
     overrules it, all in draft state until Publish. */
  const stackTargets = (draft?.alternative_groups || []).flatMap((group, gi) =>
    group.options.map((option, oi) => ({
      key: `${gi}:${oi}`,
      label: `${group.group_label} · ${option.label}`,
    })),
  );

  const moveToStack = (mandatoryIndex, target) =>
    setDraft((d) => {
      const moved = d.mandatory[mandatoryIndex];
      if (!moved) return d;
      const mandatory = d.mandatory.filter((_, i) => i !== mandatoryIndex);
      let groups;
      if (target === "new") {
        groups = [
          ...d.alternative_groups,
          {
            group_label: "stack choice",
            options: [{ label: moved.label || moved.skill, skills: [moved] }],
          },
        ];
      } else {
        const [gi, oi] = String(target).split(":").map(Number);
        groups = d.alternative_groups.map((g, i) =>
          i !== gi
            ? g
            : {
                ...g,
                options: g.options.map((o, j) =>
                  j !== oi ? o : { ...o, skills: [...o.skills, moved] },
                ),
              },
        );
      }
      return { ...d, mandatory, alternative_groups: groups };
    });

  const makeRequired = (gi, oi, si) =>
    setDraft((d) => {
      const moved = d.alternative_groups[gi]?.options[oi]?.skills[si];
      if (!moved) return d;
      const groups = d.alternative_groups.map((g, i) =>
        i !== gi
          ? g
          : {
              ...g,
              options: g.options.map((o, j) =>
                j !== oi ? o : { ...o, skills: o.skills.filter((_, k) => k !== si) },
              ),
            },
      );
      const mandatory = d.mandatory.some((r) => r.skill === moved.skill)
        ? d.mandatory
        : [...d.mandatory, moved];
      return { ...d, mandatory, alternative_groups: groups };
    });

  const removeOptionSkill = (gi, oi, si) =>
    setDraft((d) => ({
      ...d,
      alternative_groups: d.alternative_groups.map((g, i) =>
        i !== gi
          ? g
          : {
              ...g,
              options: g.options.map((o, j) =>
                j !== oi ? o : { ...o, skills: o.skills.filter((_, k) => k !== si) },
              ),
            },
      ),
    }));

  const canPublish =
    draft &&
    draft.role_name.trim() &&
    (draft.mandatory.length > 0 ||
      draft.alternative_groups.some((g) => g.options.some((o) => o.skills.length)));

  const stageText = {
    parsing: "Extracting requirements from the job description…",
    publishing: "Publishing the reviewed role…",
  }[stage];


  if (stage === "editing" && draft) {
    const requestDiscard = () => {
      if (stage !== "publishing") setDiscardPrompt(true);
    };
    return (
      <>
        <DialogContent
          isOpen
          onOpenChange={(next) => {
            if (!next) requestDiscard();
          }}
          className="max-w-3xl"
        >
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-base">
              <Icon name="sparkles" size={15} /> Review the parsed role
            </DialogTitle>
          </DialogHeader>
            <div className="grid gap-1.5">
              <Label htmlFor="jd-draft-name">Role name</Label>
              <Input
                id="jd-draft-name"
                value={draft.role_name}
                onChange={(event) => setName(event.target.value)}
              />
            </div>

            {/* Mandatory requirements */}
            <div className="overflow-hidden rounded-lg border">
              <div className="flex items-center justify-between bg-muted/50 px-3 py-1.5 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                Required for everyone · {draft.mandatory.length}
              </div>
              {draft.mandatory.length ? (
                <div className="grid grid-cols-1 gap-x-5 px-2 py-1.5 sm:grid-cols-2">
                  {draft.mandatory.map((req, index) => (
                    <div
                      key={req.skill}
                      className="flex min-w-0 items-center gap-2 rounded-md px-1.5 py-1 hover:bg-muted/60"
                    >
                      <span
                        className="min-w-0 flex-1 truncate text-[13px] font-medium"
                        title={
                          req.evidence.length
                            ? `${req.label || req.skill} — ${req.evidence.join(" · ")}`
                            : req.label || req.skill
                        }
                      >
                        {req.label || req.skill}
                      </span>
                      <LevelPicker
                        value={req.required_level}
                        onChange={(level) => setMandatoryLevel(index, level)}
                        ariaLabel={`Required level for ${req.label || req.skill}`}
                      />
                      <DropdownMenu>
                        <Button
                          variant="outline"
                          size="sm"
                          className="h-7 shrink-0 px-2 text-xs"
                          title="Move this skill into a stack choice instead"
                        >
                          <Icon name="link" size={11} /> Stack
                        </Button>
                        <DropdownMenuContent
                          aria-label="Move to a stack choice"
                          className="max-h-72"
                          onAction={(key) => moveToStack(index, String(key))}
                        >
                          {stackTargets.map((target) => (
                            <DropdownMenuItem key={target.key} id={target.key}>
                              {target.label}
                            </DropdownMenuItem>
                          ))}
                          <DropdownMenuItem id="new">
                            + New stack choice
                          </DropdownMenuItem>
                        </DropdownMenuContent>
                      </DropdownMenu>
                      <Button
                        variant="ghost"
                        size="icon"
                        className="size-7 shrink-0 text-muted-foreground hover:text-destructive"
                        onClick={() => removeMandatory(index)}
                        title={`Remove ${req.label || req.skill}`}
                        aria-label={`Remove ${req.label || req.skill}`}
                      >
                        <Icon name="trash" size={13} />
                      </Button>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="px-3 py-3 text-sm text-muted-foreground">
                  No mandatory skills were detected.
                </p>
              )}
            </div>

            {!draft.alternative_groups.length && (
              <p className="rounded-lg border border-dashed px-3 py-2.5 text-xs text-muted-foreground">
                No stack choices — press Stack on a required skill to add
                one.
              </p>
            )}

            {/* Alternative groups */}
            {draft.alternative_groups.map((group, gi) => (
              <div key={gi} className="overflow-hidden rounded-lg border">
                <div className="bg-muted/50 px-3 py-1.5 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                  Alternative group: {group.group_label} — one option is enough
                </div>
                <ul>
                  {group.options.map((option, oi) => (
                    <li
                      key={oi}
                      className="px-3 py-2"
                    >
                      <div className="mb-1.5 flex items-center gap-2">
                        <Badge variant="secondary">{option.label}</Badge>
                      </div>
                      {option.skills.length ? (
                        <ul className="flex flex-col gap-1.5">
                          {option.skills.map((req, si) => (
                            <li key={req.skill} className="flex items-center gap-3">
                              <span className="min-w-0 flex-1 truncate text-sm">
                                {req.label || req.skill}
                              </span>
                              <LevelPicker
                                value={req.required_level}
                                onChange={(level) =>
                                  setOptionLevel(gi, oi, si, level)
                                }
                                ariaLabel={`Required level for ${req.label || req.skill}`}
                              />
                              <Button
                                variant="outline"
                                size="sm"
                                className="h-7 shrink-0 px-2 text-xs"
                                onClick={() => makeRequired(gi, oi, si)}
                                title="Everyone must have this - move it to Required"
                              >
                                Required
                              </Button>
                              <Button
                                variant="outline"
                                size="sm"
                                onClick={() => removeOptionSkill(gi, oi, si)}
                                title={`Remove ${req.label || req.skill}`}
                              >
                                <Icon name="trash" size={11} />
                              </Button>
                            </li>
                          ))}
                        </ul>
                      ) : (
                        <p className="text-xs text-muted-foreground">
                          No mappable skills in this option.
                        </p>
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            ))}

            {(draft.unmatched_labels.length > 0 ||
              draft.unsupported_requirements.length > 0) && (
              <p className="text-xs text-muted-foreground">
                Not mapped to the graph (create these skills first if needed):{" "}
                {[...new Set([...draft.unmatched_labels, ...draft.unsupported_requirements])]
                  .slice(0, 12)
                  .join(", ")}
                {draft.unmatched_labels.length +
                  draft.unsupported_requirements.length >
                  12 && " …"}
              </p>
            )}

            <div className="flex flex-wrap items-center justify-between gap-2 border-t pt-4">
              <Button variant="outline" onClick={() => setDiscardPrompt(true)} disabled={stage === "publishing"}>
                Discard
              </Button>
              <Button onClick={publish} disabled={!canPublish || stage === "publishing"}>
                {stage === "publishing" ? (
                  <span className="inline-flex items-center gap-1.5">
                    <span className="h-2 w-2 animate-pulse rounded-full bg-primary-foreground" />{" "}
                    Publishing…
                  </span>
                ) : (
                  <>
                    <Icon name="check" size={13} /> Publish role
                  </>
                )}
              </Button>
            </div>
        </DialogContent>

        <AlertDialogContent
          aria-label="Discard the parsed role"
          isOpen={discardPrompt}
          onOpenChange={(next) => !next && setDiscardPrompt(false)}
        >
          <AlertDialogHeader>
            <AlertDialogTitle>
              Are you sure you want to discard this draft?
            </AlertDialogTitle>
            <AlertDialogDescription>
              The parsed role and every edit you made to it will be lost. The
              job description file stays in your documents.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Keep editing</AlertDialogCancel>
            <AlertDialogAction
              onPress={() => {
                setDiscardPrompt(false);
                reset();
              }}
            >
              Discard changes
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </>
    );
  }

  return (
    <CollapsibleCard
      title="Upload Job Description"
      icon="file"
      open={open}
      onOpenChange={setOpen}
    >

      {stage !== "editing" && stage !== "published" && (
        <>
          <form
            onSubmit={runPreview}
            className="grid gap-3 px-4 py-4 sm:grid-cols-[1fr_auto]"
          >
            <label className="flex cursor-pointer flex-col gap-2 rounded-lg border-2 border-dashed bg-muted/40 p-4 transition-colors hover:border-primary hover:bg-accent/50">
              <span className="inline-flex items-center gap-1.5 text-sm font-semibold">
                <Icon name="file" size={13} />{" "}
                {file ? file.name : "Choose a job description"}
              </span>
              <small className="text-xs font-medium text-muted-foreground">
                PDF, DOCX, or TXT · maximum {maxUploadMb} MB
              </small>
              <input
                className={FILE_INPUT_CLASS}
                type="file"
                accept=".pdf,.docx,.txt,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,text/plain"
                onChange={chooseFile}
                disabled={busy}
                required
              />
            </label>
            <Button
              type="submit"
              className="self-start full-height"
              disabled={!file || busy}
            >
              <Icon name="sparkles" size={13} />{" "}
              {busy ? "Working…" : "Preview role"}
            </Button>
          </form>
          <div className="px-4 pb-4">
            <Checkbox
              isSelected={decisionOnly}
              onChange={(checked) => {
                setDecisionOnly(checked);
              }}
            >
              Decision model only
            </Checkbox>
          </div>
          {stageText && (
            <div
              className="mx-4 mb-4 flex items-center gap-2.5 rounded-lg bg-muted px-3 py-2.5 text-sm font-medium"
              role="status"
            >
              <span className="h-2.5 w-2.5 animate-pulse rounded-full bg-primary" />
              {stageText}
            </div>
          )}
        </>
      )}

      {stage === "published" && result && (
        <div className="flex flex-col gap-3 px-6 py-6">
          <div className="flex items-center gap-2 text-sm font-semibold text-chart-2">
            <Icon name="checkCircle" size={15} /> Role published
          </div>
          <p className="text-sm text-muted-foreground">
            “{result.role_name}” is live with its requirements. Employees can
            now target it.
          </p>
          <div>
            <Button size="sm" variant="outline" onClick={reset}>
              Upload another job description
            </Button>
          </div>
        </div>
      )}

    </CollapsibleCard>
  );
}
