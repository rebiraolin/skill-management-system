import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import usePageTitle from "../lib/usePageTitle";
import { motion } from "motion/react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import Notice from "../components/common/Notice";
import EmptyState from "../components/common/EmptyState";
import Icon from "../components/common/Icon";
import { PageLoading } from "../components/common/LoadingState";
import SearchInput from "../components/common/SearchInput";
import { pushToast } from "../components/common/toast";
import { apiGet, apiPost } from "../api/client";

/* Experimental interactive skill check: LLM-generated scenario questions,
   Jev-graded answers with adaptive routing, and a concrete level verdict
   that applies straight into the workspace draft (sessionStorage), so the
   employee reviews and saves it next to everything else. */
export default function SkillQuizPage({ session }) {
  const navigate = useNavigate();
  const userId = session?.user?.id || "";
  usePageTitle("Skill quiz");
  const [graphData, setGraphData] = useState(null);
  const [graphError, setGraphError] = useState("");
  const [query, setQuery] = useState("");
  const [startingId, setStartingId] = useState(null);
  const [startError, setStartError] = useState("");
  const [pool, setPool] = useState([]);
  const [skill, setSkill] = useState(null);
  const [aspects, setAspects] = useState([]);
  const [history, setHistory] = useState([]);
  const [currentId, setCurrentId] = useState(null);
  const [picked, setPicked] = useState(null);
  const [textAnswer, setTextAnswer] = useState("");
  const [answering, setAnswering] = useState(false);
  const [feedback, setFeedback] = useState(null);
  const [finishing, setFinishing] = useState(false);
  const [verdict, setVerdict] = useState(null);

  useEffect(() => {
    let active = true;
    apiGet("/analysis/graph")
      .then((data) => {
        if (!active) return;
        const nodeById = Object.create(null);
        data.nodes.forEach((n) => (nodeById[n.id] = n));
        setGraphData({ ...data, nodeById });
      })
      .catch((error) => {
        if (active) setGraphError(error.message || "Unable to load skills.");
      });
    return () => {
      active = false;
    };
  }, []);

  /* Spotlight handoff: a quiz_skill action pre-fills the skill search. */
  useEffect(() => {
    if (!graphData) return undefined;
    const frame = requestAnimationFrame(() => {
      try {
        const key = sessionStorage.getItem(`quiz-skill:${userId}`);
        if (key && graphData.nodeById[key]) {
          sessionStorage.removeItem(`quiz-skill:${userId}`);
          setQuery(graphData.nodeById[key].label);
        }
      } catch {
        /* unavailable storage */
      }
    });
    return () => cancelAnimationFrame(frame);
  }, [graphData, userId]);

  const matches = useMemo(() => {
    if (!graphData) return [];
    const q = query.trim().toLowerCase();
    return graphData.nodes
      .filter((n) => (!q || n.label.toLowerCase().includes(q)))
      .sort((a, b) => a.label.localeCompare(b.label))
      .slice(0, 12);
  }, [graphData, query]);

  const current = pool.find((q) => q.id === currentId) || null;
  const answeredCount = history.length;

  const start = async (skillId) => {
    if (startingId) return;
    setStartingId(skillId);
    setStartError("");
    try {
      const res = await apiPost(
        "/quiz/start",
        { skill: skillId },
        { accessToken: session?.access_token },
      );
      setSkill({ id: res.skill, label: res.label, hasAspects: res.has_aspects });
      setAspects(res.aspects || []);
      setPool(res.questions || []);
      setHistory([]);
      setFeedback(null);
      setVerdict(null);
      setPicked(null);
      setTextAnswer("");
      setCurrentId((res.questions || [])[0]?.id || null);
    } catch (err) {
      setStartError(err.message || "Could not start the quiz.");
    } finally {
      setStartingId(null);
    }
  };

  const submit = async () => {
    if (!current || answering || finishing) return;
    const answer = current.kind === "mcq" ? picked : textAnswer.trim();
    if (current.kind === "mcq" && picked === null) return;
    if (current.kind === "short" && !textAnswer.trim()) return;
    setAnswering(true);
    try {
      const nextHistory = [...history, { qid: current.id, answer }];
      const res = await apiPost(
        "/quiz/respond",
        { skill: skill.id, pool, history: nextHistory },
        { accessToken: session?.access_token },
      );
      const grades = Object.fromEntries(
        (res.graded || []).map((g) => [g.qid, g.correct]),
      );
      setHistory(nextHistory);
      setFeedback({ qid: current.id, correct: grades[current.id] ?? null });
      if (res.finished || !res.next) {
        await finish(nextHistory);
      } else {
        setCurrentId(res.next.id);
        setPicked(null);
        setTextAnswer("");
      }
    } catch (err) {
      pushToast("error", `Answer failed: ${err.message}`);
    } finally {
      setAnswering(false);
    }
  };

  const finish = async (finalHistory) => {
    setFinishing(true);
    try {
      const res = await apiPost(
        "/quiz/finish",
        { skill: skill.id, pool, history: finalHistory },
        { accessToken: session?.access_token },
      );
      setVerdict(res);
    } catch (err) {
      pushToast("error", `Verdict failed: ${err.message}`);
    } finally {
      setFinishing(false);
    }
  };

  const apply = () => {
    if (!verdict) return;
    const draftKey = `skill-draft:${userId}`;
    const aspectKey = `skill-aspect-draft:${userId}`;
    const readDraft = (key) => {
      try {
        return JSON.parse(sessionStorage.getItem(key) || "{}");
      } catch {
        return {};
      }
    };
    const drafts = readDraft(draftKey);
    const aspectDrafts = readDraft(aspectKey);
    if (!verdict.has_aspects) {
      if (Number(verdict.suggested_level) > 0) drafts[skill.id] = verdict.suggested_level;
    } else {
      Object.entries(verdict.aspect_levels || {}).forEach(([aspect, lvl]) => {
        if (Number(lvl) > 0) aspectDrafts[`${skill.id}::${aspect}`] = Number(lvl);
      });
    }
    try {
      sessionStorage.setItem(draftKey, JSON.stringify(drafts));
      sessionStorage.setItem(aspectKey, JSON.stringify(aspectDrafts));
    } catch {
      /* unavailable storage; still navigate */
    }
    pushToast("success", "Recommendation staged, review and save it in your workspace.");
    navigate("/");
  };

  if (graphError) {
    return (
      <main className="flex min-h-screen items-center justify-center p-6">
        <Notice kind="error" className="max-w-[520px]">
          Could not load skills: {graphError}
        </Notice>
      </main>
    );
  }
  if (!graphData) return <PageLoading message="Loading skill catalogue…" />;

  return (
    <main className="h-full w-full relative overflow-y-auto bg-muted px-5 py-8 md:px-10 lg:px-14">
      <div className="mx-auto max-w-[760px] space-y-5 pb-24">
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="text-xl font-semibold tracking-tight">Skill Quiz</h1>
          <Badge variant="warning">Experimental</Badge>
        </div>
        <p className="text-sm text-muted-foreground">
          Answer a few scenario questions about a skill. Short answers are
          judged by Jev, the next question adapts to your misses, and you get
          a concrete level recommendation you can apply to your workspace.
        </p>

        {!pool.length && (
          <Card className="gap-2 py-4">
            <CardHeader>
              <CardTitle className="text-base">Pick a skill to check</CardTitle>
            </CardHeader>
            <CardContent>
              <SearchInput
                value={query}
                onChange={setQuery}
                placeholder="Search skills…"
                ariaLabel="Search skills"
                wrapperClassName="mb-2 max-w-none"
                autoFocus
              />
              {startError && (
                <Notice kind="error" className="mb-2">
                  {startError}
                </Notice>
              )}
              <div className="max-h-[40vh] overflow-y-auto">
                {matches.map((node) => (
                  <div
                    key={node.id}
                    className="flex items-center justify-between gap-2 px-1 py-2"
                  >
                    <span className="min-w-0 flex-1 truncate text-sm font-medium">
                      {node.label}
                    </span>
                    <Button
                      size="sm"
                      onClick={() => start(node.id)}
                      disabled={Boolean(startingId)}
                    >
                      {startingId === node.id ? (
                        "Starting…"
                      ) : (
                        <>
                          <Icon name="sparkles" size={13} /> Start quiz
                        </>
                      )}
                    </Button>
                  </div>
                ))}
                {!matches.length && (
                  <EmptyState>
                    <strong>No skills match</strong>
                  </EmptyState>
                )}
              </div>
            </CardContent>
          </Card>
        )}

        {!!pool.length && !verdict && current && (
          <motion.div
            key={current.id}
            initial={{ opacity: 0, y: 14 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ type: "spring", stiffness: 380, damping: 30 }}
          >
            <Card className="gap-3 py-5">
              <CardHeader>
                <CardTitle className="text-base">
                  {skill.label} · Q{answeredCount + 1}
                </CardTitle>
                <p className="text-sm text-muted-foreground">{current.text}</p>
              </CardHeader>
              <CardContent>
                {current.kind === "mcq" ? (
                  <div className="grid gap-2">
                    {current.options.map((option, i) => (
                      <button
                        key={i}
                        type="button"
                        onClick={() => setPicked(i)}
                        disabled={answering}
                        className={`cursor-pointer rounded-lg px-3 py-2.5 text-left text-sm font-medium transition-colors ${
                          picked === i
                            ? "bg-primary text-primary-foreground"
                            : "bg-muted hover:bg-accent"
                        }`}
                      >
                        {option}
                      </button>
                    ))}
                  </div>
                ) : (
                  <Textarea
                    value={textAnswer}
                    onChange={(e) => setTextAnswer(e.target.value)}
                    placeholder="Explain your approach in a few sentences…"
                    rows={4}
                    disabled={answering}
                  />
                )}
                {feedback?.qid === current.id && (
                  <p
                    role="status"
                    className={`mt-3 text-sm font-semibold ${
                      feedback.correct === true
                        ? "text-chart-2"
                        : feedback.correct === false
                          ? "text-chart-4"
                          : "text-muted-foreground"
                    }`}
                  >
                    {feedback.correct === true
                      ? "Correct."
                      : feedback.correct === false
                        ? "Not quite, the next question adapts."
                        : "Noted, moving on."}
                  </p>
                )}
                <div className="mt-3 flex gap-2">
                  <Button onClick={submit} disabled={answering || finishing}>
                    {answering ? "Checking…" : finishing ? "Scoring…" : "Submit answer"}
                  </Button>
                  <Button
                    variant="outline"
                    onClick={() => finish(history)}
                    disabled={answering || finishing || !history.length}
                  >
                    Finish early
                  </Button>
                </div>
              </CardContent>
            </Card>
          </motion.div>
        )}

        {finishing && !verdict && (
          <PageLoading message="Scoring your quiz…" />
        )}

        {verdict && (
          <motion.div
            initial={{ opacity: 0, y: 14 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ type: "spring", stiffness: 380, damping: 30 }}
          >
            <Card className="gap-3 py-5">
              <CardHeader>
                <CardTitle className="text-base">
                  Recommendation: {skill.label}
                </CardTitle>
              </CardHeader>
              <CardContent>
                <div className="flex items-center gap-3">
                  <strong className="text-3xl tabular-nums">
                    L{verdict.suggested_level}
                  </strong>
                  <div className="text-sm text-muted-foreground">
                    <div>
                      {verdict.correct} of {verdict.answered} graded correct
                    </div>
                    <Badge variant="secondary" className="mt-1">
                      {verdict.level_method === "jev" ? "Jev-graded" : "Heuristic"}
                    </Badge>
                  </div>
                </div>
                {!!(verdict.focus || []).length && (
                  <div className="mt-4">
                    <h3 className="text-sm font-semibold">
                      Focus on these {verdict.has_aspects ? "aspects" : "areas"} first
                    </h3>
                    <ul className="mt-1.5 space-y-1.5">
                      {verdict.focus.slice(0, 3).map((aspect) => {
                        const label =
                          aspects.find((a) => a.key === aspect)?.label || aspect;
                        const lvl = (verdict.aspect_levels || {})[aspect];
                        return (
                          <li
                            key={aspect}
                            className="flex items-center justify-between gap-2 rounded-lg bg-muted px-3 py-2 text-sm"
                          >
                            <span className="font-medium">{label}</span>
                            {lvl !== undefined && (
                              <span className="tabular-nums text-muted-foreground">
                                suggested L{lvl}
                              </span>
                            )}
                          </li>
                        );
                      })}
                    </ul>
                  </div>
                )}
                <div className="mt-4 flex flex-wrap gap-2">
                  <Button onClick={apply}>
                    Apply to my workspace draft
                  </Button>
                  <Button
                    variant="outline"
                    onClick={() => {
                      setPool([]);
                      setHistory([]);
                      setVerdict(null);
                      setCurrentId(null);
                      setFeedback(null);
                    }}
                  >
                    Retake another skill
                  </Button>
                </div>
              </CardContent>
            </Card>
          </motion.div>
        )}
      </div>
    </main>
  );
}
