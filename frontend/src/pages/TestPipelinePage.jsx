import { useState } from "react";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardHeader,
  CardTitle,
  CardDescription,
} from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { ScrollArea } from "@/components/ui/scroll-area";
import { useToastMessages } from "../components/common/toast";
import { apiPostForm } from "../api/client";

const PIPELINE_STAGES = ["Parse", "Normalize", "Level", "Cascade", "Analyze"];

const FILE_INPUT_CLASS =
  "mt-auto w-full cursor-pointer rounded-md border border-input bg-card p-1.5 text-xs text-muted-foreground shadow-sm file:mr-2.5 file:rounded-[4px] file:border-0 file:bg-primary file:px-2.5 file:py-1 file:text-xs file:font-semibold file:text-primary-foreground hover:file:bg-primary/90";

export default function TestPipelinePage() {
  const [resumeFile, setResumeFile] = useState(null);
  const [jobFile, setJobFile] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  useToastMessages([
    ["error", error ? String(error.message || error) : ""],
    ["success", ""],
  ]);
  const [result, setResult] = useState(null);

  const runPipeline = async () => {
    if (!resumeFile && !jobFile) {
      setError("Please upload at least one file: a resume or job description.");
      return;
    }
    setLoading(true);
    setError(null);
    setResult(null);
    try {
      const formData = new FormData();
      if (resumeFile) formData.append("resume_file", resumeFile);
      if (jobFile) formData.append("job_file", jobFile);
      // The endpoint is admin-only server-side now; apiPostForm resolves the
      // access token from the current session automatically.
      setResult(await apiPostForm("/analysis/test-pipeline", formData));
    } catch (pipelineError) {
      setError(pipelineError.message);
    } finally {
      setLoading(false);
    }
  };

  const renderJson = (data) =>
    data ? (
      <ScrollArea className="max-h-[430px] whitespace-pre rounded-md border bg-background p-4 font-mono text-xs leading-relaxed text-foreground">
        {JSON.stringify(data, null, 2)}
      </ScrollArea>
    ) : (
      <div className="flex min-h-[92px] flex-col items-center justify-center gap-1.5 rounded-md border border-dashed bg-muted/40 px-4 py-5 text-center text-sm text-muted-foreground">
        Not provided for this run.
      </div>
    );

  const renderCascadeChanges = (changes) => {
    if (!changes?.length) {
      return (
        <div className="flex min-h-[92px] flex-col items-center justify-center gap-1.5 rounded-md border border-dashed bg-muted/40 px-4 py-5 text-center text-sm text-muted-foreground">
          No implicit prerequisites needed filling.
        </div>
      );
    }
    return (
      <ul className="rounded-md border">
        {changes.map((change, index) => (
          <li
            key={`${change.skill}-${index}`}
            className="px-3 py-2.5"
          >
            <div className="flex items-center justify-between gap-3 font-semibold">
              <span>{change.skill}</span>
              <Badge variant="success">Level {change.new_level}</Badge>
            </div>
            <p className="mt-1 text-sm leading-snug text-muted-foreground">
              {change.reason}
            </p>
          </li>
        ))}
      </ul>
    );
  };

  const resultColumn = (title, content) => (
    <article className="flex min-w-0 flex-col gap-2.5 rounded-lg bg-muted p-3.5">
      <h3 className="text-sm font-semibold text-muted-foreground">{title}</h3>
      {content}
    </article>
  );

  const stageHeader = (number, title, subtitle) => (
    <div className="flex items-center gap-3 border-b px-4 py-3">
      <span className="flex h-8 w-9 items-center justify-center rounded-md bg-primary font-mono text-xs font-bold text-primary-foreground">
        {number}
      </span>
      <div className="min-w-0">
        <h2 className="text-base font-semibold">{title}</h2>
        <p className="mt-0.5 text-sm text-muted-foreground">{subtitle}</p>
      </div>
    </div>
  );

  return (
    <main className="h-full w-full overflow-y-auto bg-muted px-5 py-8 pb-16 md:px-10 lg:px-14">
      <div className="mx-auto max-w-[1120px]">
        <header className="mb-10" aria-label="Pipeline stages">
          <div
            className="grid border-b sm:grid-cols-5"
            aria-label="Pipeline stages"
          >
            {PIPELINE_STAGES.map((stage, index) => (
              <div
                key={stage}
                className="flex items-center text-center gap-2 px-2.5 py-3 text-sm font-semibold"
              >
                <span className="font-mono text-primary">
                  {String(index + 1).padStart(2, "0")}
                </span>
                {stage}
              </div>
            ))}
          </div>
        </header>

        <Card>
          <CardHeader className="flex-row items-start justify-between gap-3">
            <div className="min-w-0">
              <CardTitle className="text-base">Test inputs</CardTitle>
              <CardDescription className="mt-1">
                PDF, DOCX, TXT, or Markdown files are accepted.
              </CardDescription>
            </div>
            <Badge variant="warning">Internal testing tool</Badge>
          </CardHeader>

          <div className="grid gap-4 px-6 pb-4 md:grid-cols-2">
            <label className="flex min-h-[200px] cursor-pointer flex-col gap-2.5 rounded-lg border-2 border-dashed bg-muted/40 p-5 transition-colors hover:border-primary hover:bg-accent/50">
              <span className="flex h-8 w-9 items-center justify-center rounded-md bg-primary font-mono text-xs font-bold text-primary-foreground">
                01
              </span>
              <strong className="text-sm font-semibold">Resume</strong>
              <small className="text-xs text-muted-foreground">
                Candidate profile and evidence
              </small>
              <input
                type="file"
                accept=".pdf,.docx,.txt,.md"
                className={FILE_INPUT_CLASS}
                onChange={(event) =>
                  setResumeFile(event.target.files?.[0] || null)
                }
              />
              <span
                className={`truncate text-xs font-semibold ${resumeFile ? "text-chart-2" : "text-muted-foreground"}`}
              >
                {resumeFile ? resumeFile.name : "No resume selected"}
              </span>
            </label>

            <label className="flex min-h-[200px] cursor-pointer flex-col gap-2.5 rounded-lg border-2 border-dashed bg-muted/40 p-5 transition-colors hover:border-primary hover:bg-accent/50">
              <span className="flex h-8 w-9 items-center justify-center rounded-md bg-primary font-mono text-xs font-bold text-primary-foreground">
                02
              </span>
              <strong className="text-sm font-semibold">Job description</strong>
              <small className="text-xs text-muted-foreground">
                Role requirements and alternative stacks
              </small>
              <input
                type="file"
                accept=".pdf,.docx,.txt,.md"
                className={FILE_INPUT_CLASS}
                onChange={(event) =>
                  setJobFile(event.target.files?.[0] || null)
                }
              />
              <span
                className={`truncate text-xs font-semibold ${jobFile ? "text-chart-2" : "text-muted-foreground"}`}
              >
                {jobFile ? jobFile.name : "No job description selected"}
              </span>
            </label>
          </div>

          <div className="flex flex-wrap items-center gap-4 border-t px-6 py-4">
            <Button type="button" onClick={runPipeline} disabled={loading}>
              {loading ? "Running pipeline..." : "Run full pipeline"}
            </Button>
            <p className="text-sm font-medium text-muted-foreground">
              At least one document is required. Results are shown step by step
              below.
            </p>
          </div>
        </Card>

        {loading && (
          <div
            role="status"
            className="mt-4 flex items-center gap-2.5 rounded-lg bg-muted px-4 py-3.5 text-sm"
          >
            <span className="h-3 w-3 animate-pulse rounded-full bg-primary" />
            Parsing documents and evaluating the skill graph...
          </div>
        )}

        {result && (
          <div className="mt-10 flex flex-col gap-5">
            <div>
              <h2 className="text-2xl font-bold tracking-tight">
                Pipeline results
              </h2>
              <p className="mt-2 max-w-[760px] text-sm text-muted-foreground">
                Review the structured output produced at each stage.
              </p>
            </div>

            <Card className="gap-0 py-0">
              {stageHeader("01", "Parsing", "Structured document extraction")}
              <div className="grid gap-4 p-4 md:grid-cols-2">
                {resultColumn(
                  "Parsed resume",
                  renderJson(result.step1_parsed_resume),
                )}
                {resultColumn(
                  "Parsed job",
                  renderJson(result.step1_parsed_job),
                )}
              </div>
            </Card>

            <Card className="gap-0 py-0">
              {stageHeader(
                "02",
                "Normalization",
                "Labels mapped to canonical graph skills",
              )}
              <div className="grid gap-4 p-4 md:grid-cols-2">
                {resultColumn(
                  "Employee skill mapping",
                  renderJson(result.step2_employee_normalization),
                )}
                {resultColumn(
                  "Job skill mapping",
                  renderJson(result.step2_job_normalization),
                )}
              </div>
            </Card>

            <Card className="gap-0 py-0">
              {stageHeader(
                "03",
                "Skill leveling",
                "Employee capability and role demand",
              )}
              <div className="grid gap-4 p-4 md:grid-cols-2">
                {resultColumn(
                  "Employee levels",
                  renderJson(result.step3_employee_leveling),
                )}
                {resultColumn(
                  "Job requirement levels",
                  renderJson(result.step3_job_leveling),
                )}
              </div>
            </Card>

            <Card className="gap-0 py-0">
              {stageHeader(
                "04",
                "Cascade enforcement",
                "Inferred prerequisite adjustments",
              )}
              <div className="grid gap-4 p-4 md:grid-cols-2">
                {resultColumn(
                  "Employee implicit prerequisites",
                  renderCascadeChanges(
                    result.step3_5_cascade?.employee_changes,
                  ),
                )}
                {resultColumn(
                  "Job implicit prerequisites",
                  renderCascadeChanges(result.step3_5_cascade?.job_changes),
                )}
              </div>
            </Card>

            <Card className="gap-0 py-0">
              {stageHeader(
                "05",
                "Gap computation",
                "Final readiness and development report",
              )}
              <div className="p-4">
                {resultColumn(
                  "Gap analysis report",
                  renderJson(result.step4_gap_report),
                )}
              </div>
            </Card>
          </div>
        )}
      </div>
    </main>
  );
}
