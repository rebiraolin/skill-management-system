import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardHeader, CardTitle } from "@/components/ui/card";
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
  Select,
  SelectTrigger,
  SelectValue,
  SelectContent,
  SelectItem,
} from "@/components/ui/select";
import { Badge } from "@/components/ui/badge";
import Icon from "../common/Icon";
import { useToastMessages } from "../common/toast";
import { apiGet, apiPost } from "../../api/client";
import { readFlag, writeFlag } from "../../lib/flags";
import { supabase } from "../../lib/supabaseClient";
import { plainText } from "../../lib/text";

const ALLOWED_EXTENSIONS = new Set(["pdf", "docx", "txt"]);
const MIME_BY_EXTENSION = {
  pdf: "application/pdf",
  docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  txt: "text/plain",
};
const FILE_INPUT_CLASS =
  "mt-auto w-full cursor-pointer rounded-md border border-input bg-card p-1.5 text-xs text-muted-foreground shadow-sm file:mr-2.5 file:rounded-[4px] file:border-0 file:bg-primary file:px-2.5 file:py-1 file:text-xs file:font-semibold file:text-primary-foreground hover:file:bg-primary/90";

function skillLevelsFromRows(rows) {
  const levels = {};
  (rows || []).forEach((row) => {
    const skill = Array.isArray(row.skills) ? row.skills[0] : row.skills;
    if (skill?.skill_key) levels[skill.skill_key] = row.level;
  });
  return levels;
}

/* The user's "Skills only" choice, remembered per account so the parse mode
   is theirs to decide - not an env flag the operator sets. localStorage via
   lib/flags.js so it survives a new browser session like theme does. */
function readSkillsOnly(userId) {
  if (!userId) return false;
  return readFlag(`skills-only:${userId}`);
}

/* Upload a resume, see the PROPOSED skills + levels before anything is
   saved, adjust or drop them, then apply. Nothing touches employee_skills
   until "Save these skills". */
export default function ResumeUpload({
  session,
  onSkillsUpdated,
  onProfileFilled,
  currentLevels = {}, // { skillKey: level } for the new/updated diff
}) {
  const [file, setFile] = useState(null);
  const [stage, setStage] = useState("idle"); // idle|parsing|reviewing|applying|completed|failed
  const [error, setError] = useState("");
  const [draft, setDraft] = useState(null); // { skills, unmatched_labels, skills_only, jobRef }
  const [result, setResult] = useState(null);
  const [, setLastFailure] = useState(null); // polled failure also drives error toasts
  const [skillsOnly, setSkillsOnly] = useState(() =>
    readSkillsOnly(session?.user?.id),
  );
  // skill_key -> category, loaded with the review screen so the changes can
  // be browsed one category at a time.
  const [skillCategories, setSkillCategories] = useState(null);
  const [selectedCategory, setSelectedCategory] = useState("");
  // Leaving the confirm screen (click-away, close, Esc, Discard) asks first:
  // unconfirmed skill changes are easy to lose by reflexively pressing Esc.
  const [discardPrompt, setDiscardPrompt] = useState(false);
  // Upload cap, fetched from the API so the copy can never drift from what
  // the server enforces (Admin -> AI settings, max_upload_mb).
  const [maxUploadMb, setMaxUploadMb] = useState(10);
  useToastMessages([
    ["error", error],
    [
      "success",
      result
        ? `${result.skills_added} skill${result.skills_added === 1 ? "" : "s"} saved to your profile.`
        : "",
    ],
  ]);

  const userId = session?.user?.id;
  const busy = stage === "parsing" || stage === "applying";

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

  useEffect(() => {
    if (stage !== "reviewing" || !supabase) return undefined;
    let active = true;
    supabase
      .from("skills")
      .select("skill_key, category")
      .then(({ data }) => {
        if (!active) return;
        setSkillCategories(
          Object.fromEntries(
            (data || []).map((row) => [row.skill_key, row.category || "Other"]),
          ),
        );
      })
      .catch(() => {
        // No categories: everything lands in "Other" and the screen still works.
        if (active) setSkillCategories({});
      });
    return () => {
      active = false;
    };
  }, [stage]);

  const toggleSkillsOnly = (checked) => {
    setSkillsOnly(checked);
    if (!userId) return;
    writeFlag(`skills-only:${userId}`, checked);
  };

  // Surface the outcome of a parse job whose tab was closed mid-flight (the
  // one-shot path persists immediately; the preview path leaves the draft on
  // the job row, which is picked up below when the user returns).
  const ownJobIdRef = useRef(null);
  const handledJobIdRef = useRef(null);
  const notifySkillsUpdatedRef = useRef(onSkillsUpdated);
  useEffect(() => {
    notifySkillsUpdatedRef.current = onSkillsUpdated;
  });

  useEffect(() => {
    if (!supabase || !userId) return undefined;
    let active = true;
    let attempts = 0;
    let timer = null;

    const checkLastJob = async () => {
      const { data } = await supabase
        .from("llm_parse_jobs")
        .select("id, status, error_message, created_at, parsed_employee_id, document_id, raw_response")
        .eq("parse_type", "resume")
        .order("created_at", { ascending: false })
        .limit(1);
      if (!active) return;
      const job = data?.[0];
      if (!job) {
        setLastFailure(null);
        return;
      }

      if (job.status === "pending" || job.status === "processing") {
        if (attempts < 75) {
          attempts += 1;
          timer = setTimeout(checkLastJob, 4000);
        }
        return;
      }

      if (job.status === "failed") {
        setLastFailure(job.error_message || "The last resume parse failed.");
        return;
      }
      setLastFailure(null);

      if (job.id === ownJobIdRef.current || job.id === handledJobIdRef.current) {
        return;
      }
      const age = Date.now() - Date.parse(job.created_at || "");
      const recent = Number.isFinite(age) && age < 30 * 60 * 1000;
      if (!recent) return;

      const raw = job.raw_response || {};
      handledJobIdRef.current = job.id;

      if (raw.skill_preview && !job.parsed_employee_id) {
        // A preview finished while we were away: offer it for confirmation.
        setDraft({
          skills: (raw.skill_preview || []).map((s) => ({ ...s, keep: true })),
          unmatched_labels: raw.unmatched_labels || [],
          skills_only: raw.parser_mode === "jev-only",
          jobRef: { documentId: job.document_id, jobId: job.id },
        });
        setStage("reviewing");
        return;
      }

      if (raw.skill_preview) {
        // This job was already reviewed and applied (by us or a previous
        // session). The preview payload has no `skill_levels`, so announcing
        // it here would push a second "0 skills saved" toast next to the
        // real one. The apply already refreshed the parent's skill map.
        return;
      }

      // One-shot style completed job (older flow / derived-from-profile).
      setResult({
        job_id: job.id,
        status: "completed",
        skills_added: Object.keys(raw.skill_levels || {}).length,
        skill_levels: raw.skill_levels || {},
        unmatched_labels: raw.unmatched_labels || [],
      });
      notifySkillsUpdatedRef.current?.();
    };

    checkLastJob();
    return () => {
      active = false;
      if (timer) clearTimeout(timer);
    };
  }, [userId, stage]);

  const chooseFile = (event) => {
    const selected = event.target.files?.[0] || null;
    setFile(selected);
    setStage("idle");
    setError("");
    setResult(null);
    setDraft(null);
  };

  const reset = () => {
    setFile(null);
    setStage("idle");
    setError("");
    setResult(null);
    setDraft(null);
  };

  const runPreview = async (event) => {
    event.preventDefault();
    if (!supabase || !userId || !file) return;

    setError("");
    setResult(null);
    const extension = file.name.split(".").pop()?.toLowerCase() || "";
    if (!ALLOWED_EXTENSIONS.has(extension)) {
      setError("Choose a PDF, DOCX, or TXT resume.");
      return;
    }
    if (file.size > maxUploadMb * 1024 * 1024) {
      setError(`The resume must be ${maxUploadMb} MB or smaller.`);
      return;
    }

    const safeName = file.name.replace(/[^a-zA-Z0-9._-]+/g, "-");
    const storagePath = `${userId}/${crypto.randomUUID()}-${safeName}`;
    const mimeType = file.type || MIME_BY_EXTENSION[extension];

    try {
      setStage("parsing");
      const { error: uploadError } = await supabase.storage
        .from("documents")
        .upload(storagePath, file, {
          contentType: mimeType,
          upsert: false,
        });
      if (uploadError) throw uploadError;

      const { data: document, error: documentError } = await supabase
        .from("documents")
        .insert({
          uploaded_by: userId,
          file_name: file.name,
          file_type: "resume",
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
          parse_type: "resume",
          status: "pending",
        })
        .select("id")
        .single();
      if (jobError) throw jobError;
      ownJobIdRef.current = job.id;

      const preview = await apiPost(
        "/analysis/resume-preview",
        {
          document_id: document.id,
          llm_parse_job_id: job.id,
          skills_only: skillsOnly,
        },
        { accessToken: session.access_token },
      );
      // `keep` marks inclusion on the confirm screen: everything the AI
      // found starts selected, unchecking simply leaves it out.
      setDraft({
        skills: (preview.skills || []).map((s) => ({ ...s, keep: true })),
        unmatched_labels: preview.unmatched_labels || [],
        skills_only: preview.skills_only,
        jobRef: { documentId: document.id, jobId: job.id },
      });
      setStage("reviewing");
    } catch (uploadError) {
      console.error("Resume preview failed:", uploadError);
      setError(uploadError.message || "The resume could not be processed.");
      setStage("failed");
    }
  };

  const toggleKeep = (skillKey, keep) =>
    setDraft((d) => ({
      ...d,
      skills: d.skills.map((s) =>
        s.skill === skillKey ? { ...s, keep } : s,
      ),
    }));

  const apply = async () => {
    if (!draft) return;
    setStage("applying");
    setError("");
    try {
      const applied = await apiPost(
        "/analysis/resume-apply",
        {
          document_id: draft.jobRef.documentId,
          llm_parse_job_id: draft.jobRef.jobId,
          skills: draft.skills.filter((s) => s.keep !== false),
        },
        { accessToken: session.access_token },
      );
      setResult(applied);
      setStage("completed");

      // Refresh the parent's skill map (same as the one-shot path did).
      const { data: skillRows, error: skillsError } = await supabase
        .from("employee_skills")
        .select("level, skills(skill_key)")
        .eq("employee_id", userId);
      if (!skillsError && skillRows) {
        onSkillsUpdated?.(skillLevelsFromRows(skillRows));
      }
      onProfileFilled?.();
    } catch (applyError) {
      console.error("Resume apply failed:", applyError);
      setError(applyError.message || "Saving your skills failed.");
      setStage("reviewing");
    }
  };

  const stageText = {
    parsing: skillsOnly
      ? "Extracting skills with the decision model…"
      : "Extracting skills with the LLM…",
    applying: "Saving your reviewed skills…",
  }[stage];

  /* ---------- Confirm screen ----------
     ONE category at a time: the list is grouped by skill category and only
     the selected group renders, so 100 changes stay navigable. Counts are
     global (header badges), All/None act on what is on screen. Evidence
     lives on hover - printing it per row was a wall of muted text. */
  if (stage === "reviewing" && draft) {
    const existing = currentLevels || {};
    const changes = draft.skills.map((s) => ({
      ...s,
      // Stored previews can predate the backend's text unwrapping.
      label: plainText(s.label) || s.skill,
      evidence: (s.evidence || []).map(plainText).filter(Boolean),
      change:
        existing[s.skill] == null
          ? "new"
          : Number(existing[s.skill]) !== Number(s.level)
            ? "update"
            : "same",
    }));
    const isOn = (skill) => skill.keep !== false;
    const newItems = changes.filter((c) => c.change === "new");
    const updateItems = changes.filter((c) => c.change === "update");
    const unchanged = changes.length - newItems.length - updateItems.length;
    const newCount = newItems.filter(isOn).length;
    const updateCount = updateItems.filter(isOn).length;
    const excluded =
      newItems.filter((c) => !isOn(c)).length +
      updateItems.filter((c) => !isOn(c)).length;
    const nothingToDo = !newItems.length && !updateItems.length;

    // Group the skills that actually change by category, "Other" last.
    const categoryOf = (skill) => skillCategories?.[skill.skill] || "Other";
    const byCategory = new Map();
    for (const skill of [...newItems, ...updateItems]) {
      const key = categoryOf(skill);
      if (!byCategory.has(key)) byCategory.set(key, []);
      byCategory.get(key).push(skill);
    }
    const categoryNames = [...byCategory.keys()].sort((a, b) =>
      a === "Other" ? 1 : b === "Other" ? -1 : a.localeCompare(b),
    );
    const activeCategory = categoryNames.includes(selectedCategory)
      ? selectedCategory
      : categoryNames[0] || "";
    const visible = byCategory.get(activeCategory) || [];

    // All/None apply to the visible category only: changing one group at a
    // time is the whole point of this layout.
    const setVisible = (keep) =>
      setDraft((d) => ({
        ...d,
        skills: d.skills.map((skill) =>
          visible.some((v) => v.skill === skill.skill) ? { ...skill, keep } : skill,
        ),
      }));

    const renderRow = (skill) => (
      <div
        key={skill.skill}
        className={`flex min-w-0 items-center gap-2 rounded-md px-1.5 py-1 hover:bg-muted/60 ${
          isOn(skill) ? "" : "opacity-40"
        }`}
      >
        <Checkbox
          className="shrink-0"
          isSelected={isOn(skill)}
          onChange={(checked) => toggleKeep(skill.skill, checked)}
          aria-label={`Include ${skill.label}`}
        />
        <span
          className="min-w-0 flex-1 truncate text-[13px] font-medium"
          title={
            skill.evidence.length
              ? `${skill.label} — ${skill.evidence.join(" · ")}`
              : skill.label
          }
        >
          {skill.label}
        </span>
        {skill.source === "cascade" && (
          <Badge variant="outline" className="shrink-0 px-1 text-[9px]">
            auto
          </Badge>
        )}
        {skill.change === "update" ? (
          <span
            className="shrink-0 font-mono text-[11px] tabular-nums text-muted-foreground"
            title="Your current level → the level this resume supports"
          >
            L{Number(existing[skill.skill])}→
            <span className="font-semibold text-foreground">
              L{Number(skill.level)}
            </span>
          </span>
        ) : (
          <Badge variant="success" className="shrink-0 px-1.5">
            L{Number(skill.level)}
          </Badge>
        )}
      </div>
    );

    const requestDiscard = () => {
      if (!busy) setDiscardPrompt(true);
    };

    return (
      <>
        <DialogContent
          isOpen
          onOpenChange={(open) => {
            if (!open) requestDiscard();
          }}
          className="max-w-2xl"
        >
          <DialogHeader>
            <div className="flex flex-wrap items-center justify-between gap-2 pr-7">
              <DialogTitle className="flex items-center gap-2 text-base">
                <Icon name="sparkles" size={15} /> Confirm changes
              </DialogTitle>
            <div className="flex flex-wrap items-center gap-1.5">
              <Badge variant="success" className="text-[10px]">
                +{newCount}
              </Badge>
              <Badge variant="secondary" className="text-[10px]">
                {updateCount} updated
              </Badge>
              {unchanged > 0 && (
                <Badge variant="outline" className="text-[10px]">
                  {unchanged} unchanged
                </Badge>
              )}
              {excluded > 0 && (
                <Badge variant="warning" className="text-[10px]">
                  {excluded} off
                </Badge>
              )}
            </div>
            </div>
          </DialogHeader>

        {nothingToDo ? (
          <div className="py-6 text-center text-sm text-muted-foreground">
            Nothing to change — your profile already covers these skills.
          </div>
        ) : (
          <>
            {/* One category at a time. */}
            <div className="flex flex-wrap items-center justify-between gap-2 border-b py-2">
              <Select
                selectedKey={activeCategory || null}
                onSelectionChange={(key) => setSelectedCategory(String(key))}
                aria-label="Skill category"
              >
                <SelectTrigger className="h-8 w-[260px]">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {categoryNames.map((name) => (
                    <SelectItem key={name} id={name}>
                      {`${name} · ${byCategory.get(name).length}`}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <span className="flex items-center gap-1 text-[11px] font-medium">
                <button
                  type="button"
                  className="cursor-pointer text-primary hover:underline"
                  title={`Include every skill in ${activeCategory}`}
                  onClick={() => setVisible(true)}
                >
                  All
                </button>
                <span className="text-muted-foreground">/</span>
                <button
                  type="button"
                  className="cursor-pointer text-muted-foreground hover:text-foreground hover:underline"
                  title={`Skip every skill in ${activeCategory}`}
                  onClick={() => setVisible(false)}
                >
                  None
                </button>
              </span>
            </div>

            <div
              key={activeCategory}
              className="max-h-[320px] overflow-y-auto overscroll-contain px-2 py-2"
            >
              <div className="grid grid-cols-1 gap-x-5 sm:grid-cols-2">
                {visible.map(renderRow)}
              </div>
            </div>
          </>
        )}

          <div className="flex items-center justify-between gap-2 border-t pt-3">
            <Button
              variant="ghost"
              size="sm"
              onClick={requestDiscard}
              disabled={busy}
              className="text-muted-foreground hover:text-destructive"
            >
              Discard
            </Button>
          <div className="flex items-center gap-2">
            <span className="text-xs tabular-nums text-muted-foreground">
              {newCount + updateCount} selected
            </span>
            <Button
              size="sm"
              onClick={apply}
              disabled={busy || nothingToDo || (!newCount && !updateCount)}
            >
              {stage === "applying" ? (
                "Saving…"
              ) : (
                <>
                  <Icon name="check" size={13} />
                  Save {newCount + updateCount}
                </>
              )}
            </Button>
            </div>
          </div>
        </DialogContent>

        <AlertDialogContent
          aria-label="Discard changes"
          isOpen={discardPrompt}
          onOpenChange={(open) => !open && setDiscardPrompt(false)}
        >
          <AlertDialogHeader>
            <AlertDialogTitle>
              Are you sure you want to discard these changes?
            </AlertDialogTitle>
            <AlertDialogDescription>
              {newCount + updateCount} selected skill change
              {newCount + updateCount === 1 ? "" : "s"} will be lost. Your
              profile keeps its current levels.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Keep reviewing</AlertDialogCancel>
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

  /* ---------- Upload screen ---------- */
  return (
    <Card className="min-w-0 flex-1 gap-0 py-0 lg:col-span-2">
      <CardHeader className="border-b !py-4">
        <CardTitle className="flex flex-wrap items-center gap-2 text-base">
          <Icon name="resume" size={15} /> Upload Resume
        </CardTitle>
      </CardHeader>

      <form
        className="grid gap-3 p-4 sm:grid-cols-[1fr_auto]"
        onSubmit={runPreview}
      >
        <label className="flex cursor-pointer flex-col gap-2 rounded-lg border-2 border-dashed bg-muted/40 p-4 transition-colors hover:border-primary hover:bg-accent/50">
          <span className="inline-flex items-center gap-1.5 text-sm font-semibold">
            <Icon name="file" size={13} />{" "}
            {file ? file.name : "Choose a resume"}
          </span>
          <small className="text-xs font-medium text-muted-foreground">
            PDF, DOCX, or TXT · maximum {maxUploadMb} MB · you review everything before
            it's saved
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
          {busy ? "Working…" : "Preview skills"}
        </Button>
      </form>

      <div className="px-4 pb-4">
        <Checkbox isSelected={skillsOnly} onChange={toggleSkillsOnly}>
          Skills only
        </Checkbox>
        <p className="ml-6 mt-1 text-xs text-muted-foreground">
          Extract skills with a fast model and skip profile auto-fill (work
          history, education, bio).
        </p>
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
    </Card>
  );
}
