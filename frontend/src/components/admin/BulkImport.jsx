import { useState } from "react";
import { Button } from "@/components/ui/button";
import Notice from "../common/Notice";
import CollapsibleCard from "../common/CollapsibleCard";
import { useToastMessages } from "../common/toast";
import { apiPost } from "../../api/client";
import { supabase } from "../../lib/supabaseClient";

const ACCEPTED_TYPES = ".csv,.json,application/json,text/csv";
const BATCH_SIZE = 200;
const FILE_INPUT_CLASS =
  "w-full cursor-pointer rounded-md border border-input bg-card p-1.5 text-xs text-muted-foreground shadow-sm file:mr-2.5 file:rounded-[4px] file:border-0 file:bg-primary file:px-2.5 file:py-1 file:text-xs file:font-semibold file:text-primary-foreground hover:file:bg-primary/90";

function normalizeKey(value) {
  return String(value || "")
    .trim()
    .toLowerCase()
    .replace(/\s+/g, "-");
}

function parseCsv(text) {
  const rows = [];
  let row = [];
  let cell = "";
  let quoted = false;
  for (let index = 0; index < text.length; index += 1) {
    const character = text[index];
    if (character === '"') {
      if (quoted && text[index + 1] === '"') {
        cell += '"';
        index += 1;
      } else quoted = !quoted;
    } else if (character === "," && !quoted) {
      row.push(cell.trim());
      cell = "";
    } else if ((character === "\n" || character === "\r") && !quoted) {
      if (character === "\r" && text[index + 1] === "\n") index += 1;
      row.push(cell.trim());
      if (row.some(Boolean)) rows.push(row);
      row = [];
      cell = "";
    } else cell += character;
  }
  row.push(cell.trim());
  if (row.some(Boolean)) rows.push(row);
  if (quoted) throw new Error("CSV contains an unclosed quoted value.");
  if (rows.length < 2)
    throw new Error("CSV must contain a header and at least one data row.");
  const headers = rows[0].map((header) => header.trim().toLowerCase());
  return rows.slice(1).map((values, index) => ({
    rowNumber: index + 2,
    value: Object.fromEntries(
      headers.map((header, column) => [header, values[column] || ""]),
    ),
  }));
}

function normalizePayload(fileName, text) {
  if (fileName.toLowerCase().endsWith(".json")) {
    const parsed = JSON.parse(text);
    const source = Array.isArray(parsed)
      ? parsed
      : [
          ...(parsed.skills || []),
          ...(parsed.edges || []),
          ...(parsed.aspects || []),
        ];
    if (!Array.isArray(source))
      throw new Error(
        "JSON must be an array or an object with skills, edges and aspects arrays.",
      );
    return source.map((value, index) => ({ value, rowNumber: index + 1 }));
  }
  return parseCsv(text);
}

function validateRows(rows) {
  const skills = [];
  const edges = [];
  const aspects = [];
  const errors = [];
  const skillKeys = new Set();
  const edgeKeys = new Set();
  const aspectKeys = new Set();

  rows.forEach(({ value: raw, rowNumber }) => {
    const recordType = String(raw.type || raw.record_type || "")
      .trim()
      .toLowerCase();
    // Aspect rows: {type: aspect, parent: <key>, aspect: <key>, weight: 0..1}
    // or {parent_skill_key, aspect_skill_key, weight}.
    const parent = normalizeKey(raw.parent_skill_key ?? raw.parent);
    const aspect = normalizeKey(raw.aspect_skill_key ?? raw.aspect);
    if (
      recordType === "aspect" ||
      (parent && aspect && recordType !== "edge")
    ) {
      const weight = Number(raw.weight);
      if (!parent) errors.push(`Row ${rowNumber}: Missing parent_skill_key.`);
      if (!aspect) errors.push(`Row ${rowNumber}: Missing aspect_skill_key.`);
      if (parent && parent === aspect)
        errors.push(`Row ${rowNumber}: Parent and aspect must differ.`);
      if (!Number.isFinite(weight) || weight <= 0 || weight > 1)
        errors.push(`Row ${rowNumber}: Weight must be a number in (0, 1].`);
      const key = `${parent}::${aspect}`;
      if (parent && aspect && aspectKeys.has(key))
        errors.push(`Row ${rowNumber}: Duplicate aspect ${key}.`);
      aspectKeys.add(key);
      aspects.push({ parent, aspect, weight, rowNumber });
      return;
    }
    const source = normalizeKey(raw.source_skill_key ?? raw.source);
    const target = normalizeKey(raw.target_skill_key ?? raw.target);
    const isEdge =
      raw.type === "edge" || raw.record_type === "edge" || source || target;
    if (isEdge) {
      const kind = String(raw.kind || "requires")
        .trim()
        .toLowerCase();
      const requiredLevel = Number(raw.required_level || 1);
      if (!source) errors.push(`Row ${rowNumber}: Missing source_skill_key.`);
      if (!target) errors.push(`Row ${rowNumber}: Missing target_skill_key.`);
      if (source && source === target)
        errors.push(`Row ${rowNumber}: Source and target must differ.`);
      if (!["requires", "related"].includes(kind))
        errors.push(`Row ${rowNumber}: Kind must be requires or related.`);
      if (
        !Number.isInteger(requiredLevel) ||
        requiredLevel < 1 ||
        requiredLevel > 5
      )
        errors.push(
          `Row ${rowNumber}: Required level must be an integer from 1 to 5.`,
        );
      const key = `${source}->${target}`;
      if (source && target && edgeKeys.has(key))
        errors.push(`Row ${rowNumber}: Duplicate edge ${key}.`);
      edgeKeys.add(key);
      edges.push({
        source,
        target,
        kind,
        required_level: requiredLevel,
        rowNumber,
      });
      return;
    }

    const skillKey = normalizeKey(raw.skill_key ?? raw.key);
    const label = String(raw.label || "").trim();
    const category = String(raw.category || "Uncategorized").trim();
    if (!skillKey) errors.push(`Row ${rowNumber}: Missing skill_key.`);
    if (!label) errors.push(`Row ${rowNumber}: Missing label.`);
    if (skillKey && skillKeys.has(skillKey))
      errors.push(`Row ${rowNumber}: Duplicate skill key ${skillKey}.`);
    skillKeys.add(skillKey);
    skills.push({ skill_key: skillKey, label, category });
  });
  // Aspect weights per parent must sum to 1.
  const weightByParent = {};
  aspects.forEach((a) => {
    weightByParent[a.parent] = (weightByParent[a.parent] || 0) + a.weight;
  });
  Object.entries(weightByParent).forEach(([parent, total]) => {
    if (Math.abs(total - 1) > 1e-4) {
      errors.push(
        `Aspects for ${parent} sum to ${total.toFixed(3)}, they must sum to 1.`,
      );
    }
  });
  return { skills, edges, aspects, errors };
}

async function upsertBatches(table, rows, options) {
  for (let index = 0; index < rows.length; index += BATCH_SIZE) {
    const { error } = await supabase
      .from(table)
      .upsert(rows.slice(index, index + BATCH_SIZE), options);
    if (error) throw error;
  }
}

function PreviewStat({ value, label }) {
  return (
    <div className="rounded-lg bg-muted p-3">
      <strong className="block text-2xl font-bold tabular-nums leading-none">
        {value}
      </strong>
      <span className="mt-1.5 block text-xs font-medium text-muted-foreground">
        {label}
      </span>
    </div>
  );
}

export default function BulkImport({ session }) {
  const [file, setFile] = useState(null);
  const [preview, setPreview] = useState(null);
  const [errors, setErrors] = useState([]);
  const [busy, setBusy] = useState(false);
  const [success, setSuccess] = useState("");
  useToastMessages([["success", success]]);

  /* The backend caches the skill graph for the life of the process; without
     this nudge a fresh import would not be visible to parsing/analytics
     until the next backend restart. Best-effort: the import itself already
     succeeded. */
  const refreshBackendGraph = async (session) => {
    if (!session?.access_token) return;
    try {
      await apiPost("/admin/reload-graph", {}, {
        accessToken: session.access_token,
      });
    } catch {
      /* non-fatal: backend picks the graph up on next restart */
    }
  };

  const inspectFile = async (nextFile) => {
    setFile(nextFile || null);
    setPreview(null);
    setErrors([]);
    setSuccess("");
    if (!nextFile) return;
    try {
      if (!/\.(csv|json)$/i.test(nextFile.name))
        throw new Error("Choose a CSV or JSON file.");
      const result = validateRows(
        normalizePayload(nextFile.name, await nextFile.text()),
      );
      setPreview(result);
      setErrors(result.errors);
    } catch (error) {
      setErrors([
        error instanceof SyntaxError
          ? `Invalid JSON: ${error.message}`
          : error.message,
      ]);
    }
  };

  const runImport = async () => {
    if (!preview || preview.errors.length) return;
    setBusy(true);
    setErrors([]);
    setSuccess("");
    try {
      if (preview.skills.length) {
        await upsertBatches("skills", preview.skills, {
          onConflict: "skill_key",
        });
      }
      const { data: databaseSkills, error: skillError } = await supabase
        .from("skills")
        .select("id,skill_key");
      if (skillError) throw skillError;
      const skillIdByKey = Object.fromEntries(
        (databaseSkills || []).map((skill) => [skill.skill_key, skill.id]),
      );
      const missingReferences = [];
      const edgeRows = preview.edges.flatMap((edge) => {
        const sourceId = skillIdByKey[edge.source];
        const targetId = skillIdByKey[edge.target];
        if (!sourceId || !targetId) {
          missingReferences.push(
            `Row ${edge.rowNumber}: Unknown skill key ${!sourceId ? edge.source : edge.target}.`,
          );
          return [];
        }
        return [
          {
            source_skill_id: sourceId,
            target_skill_id: targetId,
            kind: edge.kind,
            required_level: edge.required_level,
          },
        ];
      });
      if (missingReferences.length) {
        setErrors(missingReferences);
        return;
      }
      if (edgeRows.length) {
        await upsertBatches("skill_links", edgeRows, {
          onConflict: "source_skill_id,target_skill_id",
        });
      }
      const aspectRows = (preview.aspects || []).flatMap((entry) => {
        const parentId = skillIdByKey[entry.parent];
        const aspectId = skillIdByKey[entry.aspect];
        if (!parentId || !aspectId) {
          missingReferences.push(
            `Row ${entry.rowNumber}: Unknown skill key ${!parentId ? entry.parent : entry.aspect}.`,
          );
          return [];
        }
        return [
          {
            parent_skill_id: parentId,
            aspect_skill_id: aspectId,
            weight: entry.weight,
          },
        ];
      });
      if (missingReferences.length) {
        setErrors(missingReferences);
        return;
      }
      if (aspectRows.length) {
        try {
          await upsertBatches("skill_aspects", aspectRows, {
            onConflict: "parent_skill_id,aspect_skill_id",
          });
        } catch (aspectError) {
          throw new Error(
            `Aspects could not be saved (${aspectError.message}). If the database predates the aspects migration, run supabase_aspects.sql first.`,
            { cause: aspectError },
          );
        }
      }
      await refreshBackendGraph(session);
      setSuccess(
        `Imported ${preview.skills.length} skill${preview.skills.length === 1 ? "" : "s"}, ${edgeRows.length} edge${edgeRows.length === 1 ? "" : "s"} and ${aspectRows.length} aspect${aspectRows.length === 1 ? "" : "s"}.`,
      );
    } catch (error) {
      setErrors([`Import failed: ${error.message}`]);
    } finally {
      setBusy(false);
    }
  };

  return (
    <CollapsibleCard
      title="Bulk import"
      icon="upload"
      meta={success ? "· last import OK" : ""}
    >
      <div className="flex flex-col gap-4 px-6 pb-6">
        <label className="flex cursor-pointer flex-col gap-2.5 rounded-lg border-2 border-dashed bg-muted/40 p-5 transition-colors hover:border-primary hover:bg-accent/50">
          <span className="text-sm font-semibold">
            Choose a CSV or JSON file
          </span>
          <small className="text-xs font-medium text-muted-foreground">
            Skills require skill_key and label. Edges require source_skill_key
            and target_skill_key. Aspects require type=aspect (or
            parent_skill_key + aspect_skill_key) with weight 0-1; weights per
            parent must sum to 1.
          </small>
          <input
            className={FILE_INPUT_CLASS}
            type="file"
            accept={ACCEPTED_TYPES}
            onChange={(event) => inspectFile(event.target.files?.[0])}
          />
        </label>
        {file && (
          <div className="text-sm text-muted-foreground">
            Selected:{" "}
            <strong className="font-semibold text-foreground">
              {file.name}
            </strong>
          </div>
        )}
        {preview && (
          <div className="grid grid-cols-4 gap-3">
            <PreviewStat value={preview.skills.length} label="Skills ready" />
            <PreviewStat value={preview.edges.length} label="Edges ready" />
            <PreviewStat
              value={(preview.aspects || []).length}
              label="Aspects ready"
            />
            <PreviewStat
              value={preview.errors.length}
              label="Validation errors"
            />
          </div>
        )}
        {errors.length > 0 && (
          <Notice kind="error">
            <strong>Resolve these issues before importing:</strong>
            <ul className="mt-1.5 list-disc space-y-1 pl-4 font-normal">
              {errors.map((error) => (
                <li key={error}>{error}</li>
              ))}
            </ul>
          </Notice>
        )}
        <Button
          className="w-full"
          type="button"
          disabled={busy || !preview || errors.length > 0}
          onClick={runImport}
        >
          {busy ? (
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2 w-2 animate-pulse rounded-full bg-primary-foreground" />{" "}
              Importing…
            </span>
          ) : (
            "Validate and Import data"
          )}
        </Button>
        {busy && (
          <div
            className="flex items-center gap-2.5 rounded-lg border bg-muted/40 px-3 py-2.5 text-sm font-medium"
            role="status"
          >
            <span className="h-2.5 w-2.5 shrink-0 animate-pulse rounded-full bg-primary" />
            Importing data…
          </div>
        )}
        <details className="rounded-lg border bg-muted/40">
          <summary className="cursor-pointer select-none px-3.5 py-2.5 text-sm font-semibold text-muted-foreground hover:text-foreground">
            Accepted format examples
          </summary>
          <pre className="overflow-x-auto whitespace-pre-wrap border-t p-3.5 text-xs leading-relaxed">{`JSON: {"skills":[{"skill_key":"python","label":"Python","category":"Engineering"}],"edges":[{"source_skill_key":"python","target_skill_key":"fastapi","kind":"requires","required_level":2}]}\n\nCSV headers: type,skill_key,label,category,source_skill_key,target_skill_key,kind,required_level`}</pre>
        </details>
      </div>
    </CollapsibleCard>
  );
}
