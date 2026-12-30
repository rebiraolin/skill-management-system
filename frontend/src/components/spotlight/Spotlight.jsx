import { isPublicDemo } from "@/lib/publicDemo";
import { useCallback, useEffect, useRef, useState } from "react";
import { motion } from "motion/react";
import { Badge } from "@/components/ui/badge";
import SearchInput from "../common/SearchInput";
import { apiPost } from "../../api/client";

/* ⌘K skill spotlight (keystroke-oracle pattern): describe what you want to
   do and Jev maps the intent onto catalogue skills + roles, streaming back
   live probabilities, plus one confident ACTION row (start a quiz, jump to
   a tab…) that runs on Enter. Debounced, one in-flight request, and fully
   working as plain substring search when Jev is off. */
const ACTION_VERBS = {
  answer: "",
  quiz_skill: "Start quiz",
  open_skill: "Open",
  edit_skills: "Edit my skills",
  view_plan: "My learning plan",
  browse_roles: "Browse roles",
  open_role: "Open role",
  open_profile: "Open profile",
  open_quiz: "Open skill quiz",
  lnd_section: "View",
  admin_tab: "Open",
};

export default function Spotlight({ session, userType = "employee", isOpen, onClose, onPickSkill, onPickRole, onRunAction }) {
  const [query, setQuery] = useState("");
  const [result, setResult] = useState(null);
  const [pending, setPending] = useState(false);
  const [failed, setFailed] = useState(false);
  const [cursor, setCursor] = useState(0);
  /* Expanded-result rows: long titles/details truncate to one line; the
     chevron on a row expands its text to wrap WITHOUT running the row's
     action (the expander stops propagation). One row open at a time. */
  const [expandedKey, setExpandedKey] = useState(null);
  const seq = useRef(0);
  const inputRef = useRef(null);
  const flatRef = useRef([]);
  const cursorRef = useRef(0);
  const abortRef = useRef(null);
  const cacheRef = useRef(new Map());

  useEffect(() => {
    if (isOpen) {
      requestAnimationFrame(() => inputRef.current?.focus());
      // Fresh data per open; the cache below only dedupes within one
      // typing session (type/delete/retype the same query).
      cacheRef.current.clear();
    } else {
      abortRef.current?.abort();
      abortRef.current = null;
    }
  }, [isOpen]);

  const close = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    setQuery("");
    setResult(null);
    setPending(false);
    setFailed(false);
    setExpandedKey(null);
    cursorRef.current = 0;
    setCursor(0);
    onClose();
  }, [onClose]);

  useEffect(() => {
    if (!isOpen) return undefined;
    const q = query.trim();
    if (q.length < 3) return undefined;
    // Exact-repeat queries (backspace/retype) reuse the last answer with
    // zero requests. Bumping seq + aborting first so a late response from
    // the previous query can never overwrite this one.
    if (cacheRef.current.has(q)) {
      ++seq.current;
      abortRef.current?.abort();
      setResult(cacheRef.current.get(q));
      setPending(false);
      setFailed(false);
      setExpandedKey(null);
      cursorRef.current = 0;
      setCursor(0);
      return undefined;
    }
    const id = ++seq.current;
    let cancelled = false;
    // Cancel the previous in-flight request: without this every keystroke
    // pause leaves a live Jev/LLM call running on the server.
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    const timer = setTimeout(async () => {
      setPending(true);
      setFailed(false);
      try {
        const res = await apiPost(
          "/analysis/intend",
          { text: q, limit: 5, user_type: userType },
          { accessToken: session?.access_token, signal: controller.signal },
        );
        if (!cancelled && seq.current === id) {
          if (cacheRef.current.size > 30) {
            cacheRef.current.delete(cacheRef.current.keys().next().value);
          }
          cacheRef.current.set(q, res);
          setResult(res);
          setExpandedKey(null);
          cursorRef.current = 0;
          setCursor(0);
        }
      } catch (err) {
        // Aborts are routine (newer keystroke won); never surface them.
        if (err?.name === "AbortError") return;
        if (!cancelled && seq.current === id) {
          setResult(null);
          setFailed(true);
        }
      } finally {
        if (!cancelled && seq.current === id) setPending(false);
      }
    }, 450);
    return () => {
      cancelled = true;
      clearTimeout(timer);
      controller.abort();
    };
  }, [query, isOpen, userType, session?.access_token]);

  useEffect(() => {
    if (!isOpen) return undefined;
    const onKey = (event) => {
      if (event.key === "Escape") {
        close();
        return;
      }
      const flat = flatRef.current;
      if (!flat.length) return;
      if (event.key === "ArrowDown") {
        event.preventDefault();
        const next = (cursorRef.current + 1) % flat.length;
        cursorRef.current = next;
        setCursor(next);
      } else if (event.key === "ArrowUp") {
        event.preventDefault();
        const next = (cursorRef.current - 1 + flat.length) % flat.length;
        cursorRef.current = next;
        setCursor(next);
      } else if (event.key === "Enter") {
        const item = flatRef.current[cursorRef.current];
        if (item) {
          const picked = item;
          close();
          if (picked.kind === "action") onRunAction(picked);
          else if (picked.kind === "skill") onPickSkill(picked.skill_key);
          else onPickRole(picked.role_id, picked.name);
        }
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [isOpen, close, onPickSkill, onPickRole, onRunAction]);

  const flat = [
    ...(result?.action ? [{ kind: "action", ...result.action }] : []),
    ...(result?.skills || []).map((s) => ({ kind: "skill", ...s })),
    ...(result?.roles || []).map((r) => ({ kind: "role", ...r })),
  ];
  useEffect(() => {
    flatRef.current = flat;
  });

  /* Every place that swaps results below also calls setExpandedKey(null)
     so an expanded row never survives into a different answer. */

  if (!isOpen) return null;

  const actionLabel = (action) => {
    if (action.type === "answer") return action.label || "Answer";
    const verb = ACTION_VERBS[action.type] || "Open";
    return action.label ? `${verb}: ${action.label}` : verb;
  };
  const go = (item) => {
    if (!item) return;
    close();
    if (item.kind === "action") onRunAction(item);
    else if (item.kind === "skill") onPickSkill(item.skill_key);
    else onPickRole(item.role_id, item.name);
  };

  return (
    <div
      className="fixed inset-0 z-[80] flex items-start justify-center bg-black/50 px-4 pt-[14vh]"
      onClick={(event) => {
        if (event.target === event.currentTarget) close();
      }}
    >
      <motion.div
        initial={{ opacity: 0, y: -10, scale: 0.99 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        transition={{ type: "spring", stiffness: 500, damping: 36 }}
        className="w-full max-w-xl overflow-hidden rounded-xl bg-card shadow-xl"
        role="dialog"
        aria-label="Find skills by intent"
      >
        <div className="border-b px-4 py-3">
          <SearchInput
            value={query}
            onChange={setQuery}
            placeholder={
              isPublicDemo
                ? "Search skills and roles, for example Python"
                : 'Try "how many skills will Python unlock?"…'
            }
            ariaLabel="Describe what you want to do"
            wrapperClassName="max-w-none"
            autoFocus
          />
          {/* Always-visible processing signal: a sweep under the input runs
              for the whole request, even while stale results stay listed. */}
          {pending && (
            <div
              aria-hidden="true"
              className="mt-2.5 h-0.5 overflow-hidden rounded-full bg-muted"
            >
              <motion.span
                className="block h-full w-1/3 rounded-full bg-primary"
                initial={{ x: "-120%" }}
                animate={{ x: "340%" }}
                transition={{ repeat: Infinity, duration: 1.1, ease: "linear" }}
              />
            </div>
          )}
        </div>
        <div
          className="max-h-[46vh] overflow-y-auto p-2"
          aria-busy={pending || undefined}
        >
          {pending && !result && (
            <p className="px-3 py-6 text-center text-sm text-muted-foreground">
              Reading intent…
            </p>
          )}
          {/* A previous answer is on screen: ghost rows announce the new
              work without wiping what the user is looking at. */}
          {pending && result && (
            <div className="mb-1 space-y-1" aria-hidden="true">
              {[0, 1].map((i) => (
                <div
                  key={i}
                  className="animate-pulse rounded-lg bg-muted/70 px-3 py-2.5"
                >
                  <div className="h-3 w-2/3 rounded bg-muted-foreground/20" />
                  <div className="mt-2 h-1 w-1/3 rounded bg-muted-foreground/15" />
                </div>
              ))}
            </div>
          )}
          <div
            className={`transition-opacity ${
              pending && result ? "opacity-40" : ""
            }`}
          >
          {!pending && query.trim().length >= 3 && !flat.length && (
            <p className="px-3 py-6 text-center text-sm text-muted-foreground">
              {failed
                ? "Search failed, check your connection and try again."
                : "Nothing matches, try different words."}
            </p>
          )}
          {query.trim().length < 3 && (
            <p className="px-3 py-6 text-center text-sm text-muted-foreground">
              {isPublicDemo
                ? "Type a skill or role name to open it."
                : "Describe a goal or ask a question; answers compute live as you type."}
            </p>
          )}
          {flat.map((item, i) => {
            if (item.kind === "action") {
              const actionKey = `action:${i}`;
              const title = actionLabel(item);
              const showDetail =
                !Array.isArray(item.bullets) || item.bullets.length === 0;
              const canExpand =
                title.length > 60 ||
                (showDetail && (item.detail || "").length > 70);
              const isOpen = expandedKey === actionKey;
              const toggleExpand = (event) => {
                // Expand/collapse only — never trigger the row's action.
                event.stopPropagation();
                setExpandedKey(isOpen ? null : actionKey);
              };
              return (
                <button
                  key="action"
                  type="button"
                  onClick={() => go(item)}
                  onMouseEnter={() => {
                    cursorRef.current = i;
                    setCursor(i);
                  }}
                  className={`flex w-full cursor-pointer items-center gap-3 rounded-lg px-3 py-2.5 text-left transition-colors ${
                    cursor === i ? "bg-primary text-primary-foreground" : "bg-primary/10"
                  }`}
                >
                  <span className="flex min-w-0 flex-1 items-center gap-2">
                    <span aria-hidden="true">▶</span>
                  <span className="min-w-0 flex-1">
                    <span
                      className={`block text-sm font-semibold ${
                        isOpen ? "whitespace-pre-line break-words" : "truncate"
                      }`}
                    >
                      {title}
                    </span>
                    {Array.isArray(item.bullets) && item.bullets.length > 0 ? (
                      <span className="mt-1 block space-y-1">
                        {item.bullets.slice(0, 5).map((bullet, bi) => (
                          <span
                            key={bi}
                            className={`flex items-start gap-1.5 text-xs font-normal ${
                              cursor === i ? "text-primary-foreground/90" : "text-muted-foreground"
                            }`}
                          >
                            <span aria-hidden="true" className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-current" />
                            <span className="min-w-0 flex-1 break-words">{bullet}</span>
                          </span>
                        ))}
                      </span>
                    ) : (
                      item.detail && (
                        <span
                          className={`block text-xs font-normal ${
                            isOpen
                              ? "whitespace-pre-line break-words"
                              : "truncate"
                          } ${
                            cursor === i ? "text-primary-foreground/90" : "text-muted-foreground"
                          }`}
                        >
                          {item.detail}
                        </span>
                      )
                    )}
                  </span>
                  </span>
                  {canExpand && (
                    <span
                      role="button"
                      tabIndex={0}
                      aria-expanded={isOpen}
                      aria-label={isOpen ? "Collapse full text" : "Expand full text"}
                      title={isOpen ? "Collapse" : "Show full text"}
                      onClick={toggleExpand}
                      onKeyDown={(event) => {
                        if (event.key === "Enter" || event.key === " ") {
                          event.preventDefault();
                          toggleExpand(event);
                        }
                      }}
                      className={`shrink-0 cursor-pointer rounded px-1 text-xs leading-none transition-colors ${
                        cursor === i
                          ? "text-primary-foreground/80 hover:text-primary-foreground"
                          : "text-muted-foreground hover:text-foreground"
                      }`}
                    >
                      {isOpen ? "▾" : "▸"}
                    </span>
                  )}
                  <span
                    className={`shrink-0 text-xs font-bold tabular-nums ${
                      cursor === i ? "text-primary-foreground" : "text-primary"
                    }`}
                  >
                    {Math.round((item.confidence || 0) * 100)}%
                  </span>
                </button>
              );
            }
            const rowKey = `${item.kind}:${item.skill_key || item.role_id}:${i}`;
            const rowTitle = item.kind === "skill" ? item.label : item.name;
            const canExpand = (rowTitle || "").length > 40;
            const isOpen = expandedKey === rowKey;
            const toggleExpand = (event) => {
              event.stopPropagation();
              setExpandedKey(isOpen ? null : rowKey);
            };
            return (
            <button
              key={`${item.kind}:${item.skill_key || item.role_id}`}
              type="button"
              onClick={() => go(item)}
              onMouseEnter={() => {
                cursorRef.current = i;
                setCursor(i);
              }}
              className={`flex w-full cursor-pointer items-center gap-3 rounded-lg px-3 py-2 text-left transition-colors ${
                cursor === i ? "bg-accent" : ""
              }`}
            >
              <span className="min-w-0 flex-1">
                <span
                  className={`block text-sm font-medium ${
                    isOpen ? "whitespace-pre-line break-words" : "truncate"
                  }`}
                >
                  {rowTitle}
                </span>
                <span className="mt-0.5 block h-1 overflow-hidden rounded-full bg-muted">
                  <span
                    className="block h-full rounded-full bg-primary transition-all"
                    style={{ width: `${Math.round((item.probability || 0) * 100)}%` }}
                  />
                </span>
              </span>
              <span className="flex shrink-0 items-center gap-1.5">
                {canExpand && (
                  <span
                    role="button"
                    tabIndex={0}
                    aria-expanded={isOpen}
                    aria-label={isOpen ? "Collapse full text" : "Expand full text"}
                    title={isOpen ? "Collapse" : "Show full text"}
                    onClick={toggleExpand}
                    onKeyDown={(event) => {
                      if (event.key === "Enter" || event.key === " ") {
                        event.preventDefault();
                        toggleExpand(event);
                      }
                    }}
                    className="cursor-pointer rounded px-1 text-xs leading-none text-muted-foreground transition-colors hover:text-foreground"
                  >
                    {isOpen ? "▾" : "▸"}
                  </span>
                )}
                <span className="text-xs tabular-nums text-muted-foreground">
                  {Math.round((item.probability || 0) * 100)}%
                </span>
                <Badge variant={item.kind === "skill" ? "secondary" : "warning"}>
                  {item.kind === "skill" ? "skill" : "role"}
                </Badge>
              </span>
            </button>
            );
          })}
          </div>
        </div>
        <div className="flex items-center justify-between border-t px-4 py-2 text-[11px] text-muted-foreground">
          <span className="flex items-center gap-1.5">
            {pending ? (
              <>
                <span
                  aria-hidden="true"
                  className="h-2.5 w-2.5 animate-spin rounded-full border border-current border-t-transparent"
                />
                Working on your answer…
              </>
            ) : !result ? (
              isPublicDemo
                ? "This demo runs without AI, so Spotlight matches names only"
                : "Ask anything: skills, roles, team stats, people, actions"
            ) : result.method === "jev"
              ? `Jev · confidence ${Math.round((result.confidence || 0) * 100)}%`
              : result.method === "deterministic"
              ? "Instant answer · computed from live data"
              : result.method === "llm"
              ? "AI answer · every figure checked against live data"
              : "Local match"}
          </span>
          <span>↑↓ navigate · Enter open · Esc close</span>
        </div>
      </motion.div>
    </div>
  );
}
