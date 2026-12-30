"""TypeSafe Jev (System One) judgments for fragile parsing steps.

Code owns the workflow; Jev supplies narrow, typed judgments where ordinary
code needs semantic understanding:

- Seniority: a ``Choice`` over the resume/JD seniority vocabulary replaces
  the crude keyword scan in ``parsing/heuristics.py`` when it is unsure.
- Skill-label mapping: one batched ``Choice`` per unresolved label (options
  shortlisted in code via difflib, plus a ``none`` abstain) replaces the
  free-form JSON mapping prompt in ``skill_analysis/normalizer.py``.

Every entry point degrades gracefully: unconfigured (no ``TYPESAFE_API_KEY``)
or failed calls return ``None``/empty and callers fall through to the
existing LLM/heuristic paths, so nothing here can break parsing.
"""
from __future__ import annotations

import asyncio
import difflib
import hashlib
import json
import logging
import os
import threading
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

DEFAULT_ENDPOINT = "https://api.typesafe.ai"
DEFAULT_MODEL = "jev-latest"
REQUEST_TIMEOUT_SECONDS = 30.0

#: Process-level cache of identical judgments (same model+state+questions).
#: Jev is priced per input token with free outputs, so replaying exact
#: repeats (test-pipeline re-runs, double renders) is pure waste.
_JEV_CACHE: dict[str, dict] = {}
_JEV_CACHE_MAX = 512


def _cache_key(model: str, state: object, questions: dict) -> str:
    payload = json.dumps(
        {"model": model, "state": state, "questions": questions},
        ensure_ascii=False, sort_keys=True, default=str,
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def _cache_get(key: str) -> dict | None:
    return _JEV_CACHE.get(key)


def _cache_put(key: str, answers: dict) -> None:
    if len(_JEV_CACHE) >= _JEV_CACHE_MAX:
        _JEV_CACHE.pop(next(iter(_JEV_CACHE)), None)
    _JEV_CACHE[key] = answers

SENIORITY_LEVELS = (
    "intern",
    "junior",
    "mid",
    "senior",
    "staff",
    "principal",
    "lead",
    "manager",
    "director",
    "executive",
)
UNCLEAR = "unclear"

#: Minimum Choice confidence before a Jev answer overrides a previous value.
AUTO_ACCEPT_CONFIDENCE = 0.55


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def is_configured() -> bool:
    """True when a decision model is callable.

    Resolution order:

    1. A DB-configured provider (TypeSafe Jev / Nace Drex) that the admin
       has enabled wins - see apply_provider_override.
    2. When the admin database holds at least one keyed decision provider,
       it is authoritative: an explicit "everything disabled" state then
       reports False instead of silently resurrecting the key in .env.
    3. Otherwise ``TYPESAFE_API_KEY`` in .env bootstraps a fresh install.

        TYPESAFE_API_KEY=ts-...   (from https://console.typesafe.ai)
    """
    override = active_provider()
    if override is not None:
        return bool(override.api_key)
    if _db_authoritative:
        return False
    return bool(_env("TYPESAFE_API_KEY"))


#: Env values that enable JEV_ONLY mode (case-insensitive).
_JEV_ONLY_TRUTHY = {"1", "true", "yes", "y", "on"}


def is_jev_only() -> bool:
    """True when the parser must use only Jev + code (no generative LLM).

    Enable with ``JEV_ONLY=true`` in backend/.env. In this mode every
    generative LLM call in the resume/JD pipeline is replaced by typed Jev
    judgments (Noul detection, Score leveling) over code-owned candidates
    (graph roster, resume sentences, regex spans) - see
    ``skill_analysis/jev_only.py``. Fails fast when no TYPESAFE_API_KEY is
    set; there is deliberately no silent fallback to the LLM path.
    """
    return _env("JEV_ONLY").casefold() in _JEV_ONLY_TRUTHY


def require_jev() -> None:
    """Raise unless Jev calls can be made. Used by JEV_ONLY branches so a
    missing key surfaces as a configuration error, never an empty parse."""
    from skill_gap_system.parsing.errors import LLMNotConfiguredError

    if not is_configured():
        raise LLMNotConfiguredError(
            "JEV_ONLY=true requires TYPESAFE_API_KEY "
            "(https://console.typesafe.ai); no generative-LLM "
            "fallback is used in this mode."
        )


def _endpoint() -> str:
    return _env("TYPESAFE_ENDPOINT", DEFAULT_ENDPOINT).rstrip("/")


def _model() -> str:
    return _env("TYPESAFE_MODEL", DEFAULT_MODEL)


# --------------------------------------------------------------------------
# Runtime override (DB-driven decision provider)
# --------------------------------------------------------------------------
# When an admin enables a decision provider in the database (TypeSafe Jev or
# Nace Drex - wire-compatible, see shared/llm/providers/system_one_provider.py)
# the dynamic registry applies it here, so settings live in one place instead
# of split between the DB and TYPESAFE_* env vars. Env vars remain the
# fallback when no decision provider is configured in the DB.
_override: dict | None = None
#: True once the admin database holds a keyed decision provider. From that
#: moment the DB (not TYPESAFE_API_KEY) decides whether Jev is callable, so
#: disabling every decision model in the AI settings really disables it.
_db_authoritative: bool = False
_override_lock = threading.Lock()


@dataclass(frozen=True)
class DecisionProviderConfig:
    name: str
    endpoint: str
    model: str
    api_key: str


def apply_provider_override(config: DecisionProviderConfig | None) -> None:
    """Point the jev client at a DB-configured decision provider.

    Pass None to fall back to the TYPESAFE_* environment variables.
    """
    global _override
    with _override_lock:
        _override = config


def set_db_authoritative(flag: bool) -> None:
    """Declare whether the admin database is the source of truth.

    Called by the dynamic registry on every (re)build with True as soon as
    any decision provider in the database has an API key. Never called with
    True for env-only deployments, which keep their env-var bootstrap.
    """
    global _db_authoritative
    with _override_lock:
        _db_authoritative = bool(flag)


def db_authoritative() -> bool:
    """Whether decision-model availability is decided by the admin UI."""
    with _override_lock:
        return _db_authoritative


def active_provider() -> DecisionProviderConfig | None:
    """The DB-configured decision provider, when one is applied."""
    with _override_lock:
        return _override


@dataclass
class ChoiceAnswer:
    choice: str
    probabilities: dict[str, float] = field(default_factory=dict)
    confidence: float = 0.0


@dataclass
class ScoreAnswer:
    score: float
    probabilities: dict[str, float] = field(default_factory=dict)
    confidence: float = 0.0


async def system_one(
    state: object,
    questions: dict[str, dict],
    model: str | None = None,
    timeout: float = REQUEST_TIMEOUT_SECONDS,
) -> dict[str, dict] | None:
    """POST one batched System One request. Returns answers by question id,
    or None when unconfigured / on any transport or API error (429/529 are
    retried once with backoff).

    Credentials resolve from the DB-configured decision provider when one
    is applied (see apply_provider_override), else from TYPESAFE_* env vars.
    is_configured() gates the call first, so a decision model the admin
    disabled in the AI settings is never dialed through the env key.
    """
    if not is_configured():
        return None
    override = active_provider()
    if override is not None:
        api_key = override.api_key
        base_endpoint = override.endpoint
        default_model = override.model
    else:
        api_key = _env("TYPESAFE_API_KEY")
        base_endpoint = _endpoint()
        default_model = _model()
    if not api_key:
        return None
    try:
        import httpx
    except ImportError:  # pragma: no cover - httpx is a declared dependency
        logger.warning("httpx is not installed; skipping Jev judgment")
        return None

    payload = {
        "state": state,
        "model": model or default_model,
        "questions": questions,
    }
    cached = _cache_get(_cache_key(payload["model"], state, questions))
    if cached is not None:
        return cached
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    url = f"{base_endpoint.rstrip('/')}/v1/systemone"
    delays = (0.0, 2.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        for attempt, delay in enumerate(delays):
            if delay:
                await asyncio.sleep(delay)
            try:
                response = await client.post(url, json=payload, headers=headers)
            except Exception as exc:
                logger.warning("Jev request failed (attempt %d): %s", attempt + 1, exc)
                continue
            if response.status_code in (429, 529):
                logger.warning(
                    "Jev rate-limited/overloaded (%s); %s",
                    response.status_code,
                    "retrying" if attempt + 1 < len(delays) else "giving up",
                )
                continue
            if response.status_code != 200:
                logger.warning(
                    "Jev request failed with HTTP %s: %s",
                    response.status_code, response.text[:300],
                )
                return None
            try:
                data = response.json()
            except ValueError:
                logger.warning("Jev returned non-JSON output")
                return None
            answers = data.get("answers")
            if isinstance(answers, dict):
                _cache_put(_cache_key(payload["model"], state, questions), answers)
                return answers
            return None
    return None


def _parse_choice(raw: dict | None) -> ChoiceAnswer | None:
    if not isinstance(raw, dict):
        return None
    choice = raw.get("choice")
    if not isinstance(choice, str) or not choice:
        return None
    probs = raw.get("probabilities") or {}
    try:
        confidence = float(raw.get("confidence", 0.0))
    except (TypeError, ValueError):
        confidence = 0.0
    return ChoiceAnswer(
        choice=choice,
        probabilities={k: float(v) for k, v in probs.items() if isinstance(v, (int, float))},
        confidence=max(0.0, min(1.0, confidence)),
    )


def _parse_score(raw: dict | None) -> ScoreAnswer | None:
    if not isinstance(raw, dict):
        return None
    try:
        score = float(raw.get("score"))
    except (TypeError, ValueError):
        return None
    probs = raw.get("probabilities") or {}
    try:
        confidence = float(raw.get("confidence", 0.0))
    except (TypeError, ValueError):
        confidence = 0.0
    return ScoreAnswer(
        score=score,
        probabilities={k: float(v) for k, v in probs.items() if isinstance(v, (int, float))},
        confidence=max(0.0, min(1.0, confidence)),
    )


# --------------------------------------------------------------------------
# 1. Seniority judgment (replaces/augments parsing/heuristics.py)
# --------------------------------------------------------------------------

_SENIORITY_CRITERIA = {
    "intern": "A student or trainee role, explicitly an internship.",
    "junior": "Entry-level role; needs supervision, ~0-2 years experience.",
    "mid": "Mid-level role; works independently on defined tasks.",
    "senior": "Senior individual contributor; owns complex work end to end.",
    "staff": "Staff-level; sets technical direction across teams.",
    "principal": "Principal-level; organization-wide technical authority.",
    "lead": "Leads people or projects (team/tech lead).",
    "manager": "People manager (hiring, reviews, delivery ownership).",
    "director": "Directs multiple teams or a department.",
    "executive": "VP, C-level, chief, founder-level executive.",
    UNCLEAR: "Genuinely cannot tell from the given text.",
}


async def judge_seniority(
    headline: str | None,
    current_title: str | None,
    head_text: str,
    min_confidence: float = AUTO_ACCEPT_CONFIDENCE,
) -> str | None:
    """One Jev Choice over the seniority vocabulary. Returns the level, or
    None when unconfigured, uncertain (confidence < min_confidence or
    choice == 'unclear'), or on any failure, callers keep their fallback."""
    state = {
        "headline": headline or "",
        "current_title": current_title or "",
        "head_text": (head_text or "")[:1500],
    }
    if not state["headline"] and not state["current_title"] and not state["head_text"].strip():
        return None
    answers = await system_one(
        state,
        {
            "seniority": {
                "type": "choice",
                "instructions": (
                    "What seniority does this person's CURRENT role indicate? "
                    "Judge from `headline` and `current_title` first, using "
                    "`head_text` (the top of the document) for context. Past "
                    "roles further down do not count; abbreviations like "
                    "'jr'/'sr' need corroboration from the surrounding text."
                ),
                "criteria": _SENIORITY_CRITERIA,
            }
        },
    )
    answer = _parse_choice((answers or {}).get("seniority"))
    if answer is None or answer.choice == UNCLEAR or answer.choice not in SENIORITY_LEVELS:
        return None
    if answer.confidence < min_confidence:
        return None
    return answer.choice


async def refine_seniority(
    current: str | None,
    headline: str | None,
    current_title: str | None,
    text: str,
) -> str | None:
    """Let Jev override a missing or regex-guessed seniority when confident.
    Never raises; returns ``current`` unchanged on any doubt."""
    if not is_configured():
        return current
    try:
        judged = await judge_seniority(headline, current_title, text)
    except Exception as exc:  # never break parsing for a judgment call
        logger.warning("Jev seniority refinement failed: %s", exc)
        return current
    return judged or current


# --------------------------------------------------------------------------
# 2. Skill-label mapping (replaces the free-form LLM mapping prompt)
# --------------------------------------------------------------------------

def _shortlist_candidates(
    label: str,
    keys: list[str],
    labels_by_key: dict[str, str],
    limit: int = 8,
) -> list[str]:
    """Recall-tuned shortlist in code: exact/casefold hits plus difflib
    close matches over keys and display labels."""
    seen: list[str] = []
    folded = label.casefold()
    for key in keys:
        if key.casefold() == folded or labels_by_key.get(key, "").casefold() == folded:
            if key not in seen:
                seen.append(key)
    pool: list[str] = []
    texts: dict[str, str] = {}
    for key in keys:
        if key in seen:
            continue
        pool.append(key)
        texts[key] = f"{key} | {labels_by_key.get(key, '')}"
    for match in difflib.get_close_matches(label, pool, n=limit, cutoff=0.55):
        if match not in seen:
            seen.append(match)
    for match in difflib.get_close_matches(
        label, list(texts.values()), n=limit, cutoff=0.55
    ):
        for key, text in texts.items():
            if text == match and key not in seen:
                seen.append(key)
                break
    return seen[:limit]


async def map_labels(
    labels: list[str],
    graph,
    limit_per_label: int = 8,
    min_confidence: float = 0.5,
) -> tuple[dict[str, str], list[str]]:
    """Map free-text labels onto graph skill keys with one batched Jev call.

    Returns (matched, still_unresolved). Options per label are shortlisted
    in code; ``none`` abstains (no forced match, no hallucinated key).
    Empty match on unconfigured/failure so callers fall through to the LLM.
    """
    deduped = list(dict.fromkeys(l.strip() for l in labels if l and l.strip()))
    if not deduped or not is_configured():
        return {}, list(deduped)
    keys = sorted(graph.keys)
    labels_by_key = {k: graph.label(k) for k in keys}
    state = {"labels": deduped}
    questions: dict[str, dict] = {}
    shortlists: dict[str, list[str]] = {}
    for index, label in enumerate(deduped):
        candidates = _shortlist_candidates(label, keys, labels_by_key, limit_per_label)
        if not candidates:
            continue  # nothing plausible in code; leave for the LLM path
        shortlists[label] = candidates
        criteria = {c: labels_by_key.get(c) or None for c in candidates}
        criteria["none"] = "None of these graph skills matches the label."
        questions[f"map_{index}"] = {
            "type": "choice",
            "instructions": (
                f"Which graph skill does the label `labels[{index}]` "
                f"({label!r}) refer to? Pick the closest semantic match, "
                "else none."
            ),
            "criteria": criteria,
        }
    if not questions:
        return {}, deduped
    try:
        answers = await system_one(state, questions)
    except Exception as exc:
        logger.warning("Jev label mapping failed: %s", exc)
        return {}, deduped
    if not answers:
        return {}, deduped
    matched: dict[str, str] = {}
    unresolved: list[str] = []
    for index, label in enumerate(deduped):
        if label not in shortlists:
            unresolved.append(label)
            continue
        answer = _parse_choice(answers.get(f"map_{index}"))
        if (
            answer is None
            or answer.choice == "none"
            or answer.choice not in shortlists[label]
            or answer.confidence < min_confidence
        ):
            unresolved.append(label)
        else:
            matched[label] = answer.choice
    return matched, unresolved


# --------------------------------------------------------------------------
# 3. Evidence grounding (citation-check pattern for resume + JD evidence)
# --------------------------------------------------------------------------

#: Notes scoring below this are treated as ungrounded and dropped.
GROUND_DROP_BELOW = 0.35
#: Max evidence notes judged in one call (bounds cost; extras pass through).
GROUND_MAX_NOTES = 60


async def ground_notes(
    notes: list[str],
    source_text: str,
    about: str = "the document",
    drop_below: float = GROUND_DROP_BELOW,
    max_notes: int = GROUND_MAX_NOTES,
) -> tuple[list[str], int]:
    """One batched Noul per evidence note: is it supported by the source?

    Returns (kept_notes, dropped_count). Unconfigured/failure keeps
    everything (never destroys evidence on doubt).
    """
    cleaned = [n.strip() for n in notes if n and n.strip()]
    if not cleaned or not is_configured():
        return list(notes), 0
    capped = cleaned[:max_notes]
    state = {"source": (source_text or "")[:8000], "notes": capped}
    questions = {
        f"note_{i}": {
            "type": "noul",
            "instructions": (
                f"Is the statement in `notes[{i}]` supported by `source` "
                f"in the context of {about}? Paraphrases count as supported; "
                "invented specifics do not."
            ),
        }
        for i in range(len(capped))
    }
    try:
        answers = await system_one(state, questions)
    except Exception as exc:
        logger.warning("Jev grounding failed: %s", exc)
        return list(notes), 0
    if not answers:
        return list(notes), 0
    kept: list[str] = []
    dropped = 0
    for i, note in enumerate(capped):
        raw = (answers.get(f"note_{i}") or {})
        try:
            prob = float(raw.get("noul", 1.0))
        except (TypeError, ValueError):
            prob = 1.0
        if prob < drop_below:
            dropped += 1
        else:
            kept.append(note)
    kept.extend(cleaned[max_notes:])  # over-cap notes pass through untouched
    return kept, dropped


# --------------------------------------------------------------------------
# 4. Aspect proficiency profiler (auto-fills parent-scoped radar levels)
# --------------------------------------------------------------------------

_ASPECT_LEVEL_CRITERIA = [
    "No evidence of this aspect in the resume.",
    "Mentioned in passing; no demonstrated use.",
    "Basic use on simple tasks.",
    "Independent use on real work.",
    "Advanced use: owns complex work end to end.",
    "Expert: leads others or sets direction in this area.",
]

#: Max parents profiled per resume and max Score questions per call.
PROFILE_MAX_PARENTS = 8
PROFILE_MAX_QUESTIONS = 48
PROFILE_MIN_CONFIDENCE = 0.5


async def profile_aspects(
    resume_text: str,
    graph,
    max_parents: int = PROFILE_MAX_PARENTS,
    max_questions: int = PROFILE_MAX_QUESTIONS,
    min_confidence: float = PROFILE_MIN_CONFIDENCE,
) -> dict[tuple[str, str], float]:
    """Score parent-scoped aspect proficiency straight from resume text.

    Only parents with aspects that the resume plausibly touches (parent or
    aspect label mentioned, case-insensitive) are judged, in ONE batched
    call. Returns {(parent_key, aspect_key): level} for accepted Scores.
    Empty on unconfigured/failure, callers fall back to global levels.
    """
    if not resume_text or not resume_text.strip() or not is_configured():
        return {}
    aspects_by_parent: dict[str, list] = {}
    for entry in getattr(graph, "aspects", []) or []:
        aspects_by_parent.setdefault(entry.parent, []).append(entry)
    if not aspects_by_parent:
        return {}
    folded = resume_text.casefold()

    def mentions(key: str) -> bool:
        return key.casefold() in folded or graph.label(key).casefold() in folded

    scored_parents = []
    for parent, entries in aspects_by_parent.items():
        hits = sum(1 for e in entries if mentions(e.aspect)) + (2 if mentions(parent) else 0)
        if hits:
            scored_parents.append((hits, parent))
    scored_parents.sort(reverse=True)
    chosen = [p for _, p in scored_parents]
    # Honor the question budget: drop lowest-hit parents first.
    while sum(len(aspects_by_parent[p]) for p in chosen) > max_questions and len(chosen) > 1:
        chosen.pop()
    chosen = chosen[:max_parents]
    if not chosen:
        return {}

    state = {"resume": resume_text[:6000]}
    questions: dict[str, dict] = {}
    qid_for: dict[str, tuple[str, str]] = {}
    for parent in chosen:
        parent_label = graph.label(parent)
        for entry in aspects_by_parent[parent]:
            aspect_label = graph.label(entry.aspect)
            qid = f"asp_{len(questions)}"
            qid_for[qid] = (parent, entry.aspect)
            questions[qid] = {
                "type": "score",
                "instructions": (
                    f"When working with {parent_label}, how strong is the "
                    f"resume's evidence for {aspect_label}? Judge only what "
                    "`resume` states or directly implies."
                ),
                "criteria": _ASPECT_LEVEL_CRITERIA,
            }
    try:
        answers = await system_one(state, questions)
    except Exception as exc:
        logger.warning("Jev aspect profiling failed: %s", exc)
        return {}
    if not answers:
        return {}
    out: dict[tuple[str, str], float] = {}
    for qid, (parent, aspect) in qid_for.items():
        answer = _parse_score(answers.get(qid))
        if answer is None or answer.confidence < min_confidence:
            continue
        level = round(max(0.0, min(5.0, answer.score)), 2)
        if level > 0:
            out[(parent, aspect)] = level
    return out


# --------------------------------------------------------------------------
# 5. Requirement support check (JD roles: drop invented requirements)
# --------------------------------------------------------------------------

#: Requirements scoring below this are dropped as unsupported by the JD.
SUPPORT_DROP_BELOW = 0.30
#: Requirements in this band are kept but flagged in their evidence.
SUPPORT_FLAG_BELOW = 0.60


async def check_requirement_support(
    requirements: list[tuple[str, str, list[str]]],
    jd_text: str,
    drop_below: float = SUPPORT_DROP_BELOW,
    flag_below: float = SUPPORT_FLAG_BELOW,
) -> tuple[list[tuple[str, list[str]]], list[str]]:
    """One batched Noul per requirement: does the JD support demanding it?

    ``requirements`` are (skill_key, label, evidence_notes). Returns
    (kept[(skill_key, extra_evidence_notes)], dropped_skill_keys).
    Unconfigured/failure keeps everything.
    """
    if not requirements or not is_configured():
        return [ (skill, []) for skill, _label, _ev in requirements ], []
    state = {"job_description": (jd_text or "")[:8000]}
    questions = {
        f"req_{i}": {
            "type": "noul",
            "instructions": (
                f"Does `job_description` support requiring {label!r} "
                f"(`requirements[{i}]`)? A passing mention is not enough; "
                "the role must genuinely call for it."
            ),
        }
        for i, (_skill, label, _ev) in enumerate(requirements)
    }
    # state carries the requirement labels for the instructions to point at
    state["requirements"] = [label for _skill, label, _ev in requirements]
    try:
        answers = await system_one(state, questions)
    except Exception as exc:
        logger.warning("Jev requirement check failed: %s", exc)
        return [(skill, []) for skill, _label, _ev in requirements], []
    if not answers:
        return [(skill, []) for skill, _label, _ev in requirements], []
    kept: list[tuple[str, list[str]]] = []
    dropped: list[str] = []
    for i, (skill, _label, _ev) in enumerate(requirements):
        raw = answers.get(f"req_{i}") or {}
        try:
            prob = float(raw.get("noul", 1.0))
        except (TypeError, ValueError):
            prob = 1.0
        if prob < drop_below:
            dropped.append(skill)
        else:
            extra = (
                [f"Support uncertain (Jev p={prob:.2f}); verify before training hires."]
                if prob < flag_below else []
            )
            kept.append((skill, extra))
    return kept, dropped


# --------------------------------------------------------------------------
# 6. Aspect importance weights (admin assist: suggest, human saves)
# --------------------------------------------------------------------------

_IMPORTANCE_CRITERIA = [
    "Irrelevant to this skill.",
    "Nice to have; rarely matters.",
    "Important; regularly matters.",
    "Core; central to competence.",
    "Defining; the skill is mostly this.",
]


async def suggest_weights(
    parent_label: str,
    aspect_labels: list[str],
    min_confidence: float = 0.0,
) -> dict[str, float]:
    """Score each aspect's importance to the parent, normalized to sum 1.

    Code owns the normalization (Jev only judges importance). Returns {}
    on unconfigured/failure so callers keep manual weights.
    """
    labels = [a for a in aspect_labels if a]
    if not labels or not is_configured():
        return {}
    state = {"parent": parent_label, "aspects": labels}
    questions = {
        f"w_{i}": {
            "type": "score",
            "instructions": (
                f"How important is `{label}` to overall competence in "
                f"`parent`? Judge the typical professional use of the parent."
            ),
            "criteria": _IMPORTANCE_CRITERIA,
        }
        for i, label in enumerate(labels)
    }
    try:
        answers = await system_one(state, questions)
    except Exception as exc:
        logger.warning("Jev weight suggestion failed: %s", exc)
        return {}
    if not answers:
        return {}
    scores = []
    for i, label in enumerate(labels):
        answer = _parse_score(answers.get(f"w_{i}"))
        if answer is None or answer.confidence < min_confidence:
            scores.append(1.0)  # abstain-ish answers split evenly
        else:
            scores.append(max(0.0, answer.score))
    total = sum(scores)
    if total <= 0:
        even = round(1.0 / len(labels), 4)
        return {label: even for label in labels}
    return {label: round(s / total, 4) for label, s in zip(labels, scores)}


# --------------------------------------------------------------------------
# 7. Similar-skill check (admin curation: catch near-duplicates at create)
# --------------------------------------------------------------------------

#: Candidates at/above this same-as probability are reported.
SIMILAR_MIN_PROB = 0.55


async def similar_skills(
    label: str,
    graph,
    limit: int = 6,
    min_prob: float = SIMILAR_MIN_PROB,
) -> list[tuple[str, float]]:
    """Batched Noul per catalogue candidate: same skill as `label`?

    Candidates shortlisted in code (difflib); returns [(skill_key, p)]
    sorted by probability desc. Empty on unconfigured/failure.
    """
    import difflib

    text = (label or "").strip()
    if not text or not is_configured():
        return []
    keys = sorted(graph.keys)
    pool = [f"{k} | {graph.label(k)}" for k in keys]
    hits = difflib.get_close_matches(text, pool, n=limit, cutoff=0.5)
    candidates: list[str] = []
    for hit in hits:
        key = hit.split(" | ", 1)[0]
        if key in keys and key not in candidates:
            candidates.append(key)
    if not candidates:
        return []
    state = {"label": text}
    questions = {
        f"same_{i}": {
            "type": "noul",
            "instructions": (
                f"Do the skill name `{text}` and the catalogue skill "
                f"`candidate_{i}` describe the same skill (allowing for "
                "abbreviations, version suffixes, and rewordings)?"
            ),
        }
        for i, key in enumerate(candidates)
    }
    state["candidates"] = [graph.label(k) for k in candidates]
    try:
        answers = await system_one(state, questions)
    except Exception as exc:
        logger.warning("Jev similarity check failed: %s", exc)
        return []
    if not answers:
        return []
    out: list[tuple[str, float]] = []
    for i, key in enumerate(candidates):
        raw = answers.get(f"same_{i}") or {}
        try:
            prob = float(raw.get("noul", 0.0))
        except (TypeError, ValueError):
            continue
        if prob >= min_prob:
            out.append((key, round(prob, 3)))
    out.sort(key=lambda t: -t[1])
    return out


# --------------------------------------------------------------------------
# 8. Next-skill ranking (value vs effort composite, code owns the formula)
# --------------------------------------------------------------------------

_VALUE_CRITERIA = [
    "No progress toward roles.",
    "Minor progress; peripheral skill.",
    "Solid progress on one role path.",
    "Major progress; unlocks much downstream work.",
]

_EFFORT_CRITERIA = [
    "Trivial; days of casual learning.",
    "Small; a few focused weeks.",
    "Medium; a month or more of practice.",
    "Large; a multi-month undertaking.",
]


async def rank_candidates(
    employee_summary: str,
    candidates: list[dict],
) -> list[dict]:
    """Value/effort Scores per learning candidate, composed in code.

    Each candidate: {skill, label, gap, unlock}. Returns the list ordered
    by rank desc with value/effort/rank attached. Empty on
    unconfigured/failure so callers keep their heuristic order.
    """
    if not candidates or not is_configured():
        return []
    state = {
        "employee": employee_summary,
        "candidates": [
            {"skill": c["skill"], "label": c.get("label", c["skill"]),
             "gap": c.get("gap", 1), "unlocks": c.get("unlock", 0)}
            for c in candidates
        ],
    }
    questions: dict[str, dict] = {}
    for i, c in enumerate(candidates):
        label = c.get("label", c["skill"])
        questions[f"value_{i}"] = {
            "type": "score",
            "instructions": (
                f"How much progress toward suitable roles would learning "
                f"`candidates[{i}]` ({label}, needs +{c.get('gap', 1)} levels, "
                f"unlocks {c.get('unlock', 0)} downstream skills) give `employee`?"
            ),
            "criteria": _VALUE_CRITERIA,
        }
        questions[f"effort_{i}"] = {
            "type": "score",
            "instructions": (
                f"How much effort for `employee` to close the "
                f"+{c.get('gap', 1)} level gap on `candidates[{i}]` ({label})?"
            ),
            "criteria": _EFFORT_CRITERIA,
        }
    try:
        answers = await system_one(state, questions)
    except Exception as exc:
        logger.warning("Jev ranking failed: %s", exc)
        return []
    if not answers:
        return []
    ranked = []
    for i, c in enumerate(candidates):
        value = _parse_score(answers.get(f"value_{i}"))
        effort = _parse_score(answers.get(f"effort_{i}"))
        if value is None or effort is None:
            continue
        v = max(0.0, min(3.0, value.score))
        e = max(0.0, min(3.0, effort.score))
        rank = round((v + 1) / (e + 1) * (1 + c.get("unlock", 0) / 10), 3)
        ranked.append({**c, "value": round(v, 2), "effort": round(e, 2), "rank": rank})
    ranked.sort(key=lambda r: -r["rank"])
    return ranked
