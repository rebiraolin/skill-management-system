"""Jev-only parsing pipeline (``JEV_ONLY=true``).

Replaces every generative LLM call in the resume/JD pipeline with typed Jev
judgments over code-owned candidates - the "select instead of generate"
pattern from the TypeSafe docs (see ``skills/typesafe-ai``):

- Code proposes candidates: the skill-graph roster (detection), resume
  sentences (evidence, copied verbatim), regex spans / document lines (PII).
- Jev disposes: one batched Noul per graph skill (demonstrated / required?),
  one batched Score per detected skill (level 0-5 on a fixed rubric).
- Code owns the rest: thresholds, rounding, cascade, persistence.

What this deliberately does NOT do (Jev returns judgments, never text):

- Profile auto-fill (work history, education, bio) is skipped in this mode -
  there is no free-text extractor. The skills pipeline is complete;
  ``parse_resume_text`` returns a skills-only ParsedResume.
- JD alternative-stacks collapse to mandatory requirements - stack structure
  is a generative extraction. All detected requirements stay mandatory.
- Evidence notes are verbatim resume sentences matched in code (grounded by
  construction), not paraphrases.

Reliability properties:

- Typed answers cannot fail JSON validation - the whole
  ``LLMFormatError`` retry class disappears in this mode.
- A total Jev outage degrades to a verbatim-mention sweep (level 1,
  explicitly tagged ``+mention-fallback``) instead of an empty parse; only
  when even that finds nothing does parsing raise.
- ``JEV_ONLY=true`` without ``TYPESAFE_API_KEY`` fails fast - there is no
  silent fallback to the generative LLM path, which would defeat the flag.
"""

from __future__ import annotations

import logging
import re

from skill_gap_system.parsing.errors import ParsingError
from skill_gap_system.parsing.heuristics import guess_seniority_level
from skill_gap_system.parsing.models import (
    ExtractedSkill,
    ParsedJob,
    ParsedResume,
    RequiredSkillSignal,
)
from skill_gap_system.shared import jev as jev_module
from skill_gap_system.skill_analysis.employee_leveler import (
    EmployeeAssessmentOutcome,
)
from skill_gap_system.skill_analysis.job_requirement_leveler import (
    RequirementResolutionOutcome,
)
from skill_gap_system.skill_analysis.models import (
    EmployeeSkillAssessment,
    ResolvedRequirement,
    ResolvedRole,
)

logger = logging.getLogger(__name__)

#: Rubric tag stored on Jev-only assessments (auditable in raw_response).
JEV_ONLY_RUBRIC = "jev-only-v1"
JEV_ONLY_FALLBACK_RUBRIC = "jev-only-v1+mention-fallback"

#: Noul probability at/above which a skill counts as demonstrated/required.
#: Mirrors the 0.55 auto-accept convention used by the Jev Choice helpers.
JEV_DETECT_THRESHOLD = 0.55

#: Minimum Score confidence before the Score sets the level; below it the
#: skill keeps level 1 (presence was already established by detection).
JEV_SCORE_MIN_CONFIDENCE = 0.5

#: Document characters sent per Jev call (matches the grounding cap).
JEV_STATE_CHARS = 8000

#: Questions per batched system_one call. The parallel-questions cookbook
#: batches 200+; 120 stays comfortably inside API/timeout budgets.
JEV_QUESTIONS_PER_CALL = 120

#: Noul probability at/above which a resume line is redacted as personal.
JEV_PII_LINE_THRESHOLD = 0.5

#: Max verbatim evidence sentences stored per skill.
JEV_MAX_EVIDENCE = 2

#: Tokens too generic to match a skill mention on their own.
_MENTION_STOP = frozenset({
    "and", "the", "for", "with", "using", "use", "used", "via",
    "its", "are", "was", "were", "has", "have", "had", "that",
    "this", "from", "into", "over", "under", "between",
})


def _normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").casefold()).strip()


def split_sentences(text: str) -> list[str]:
    """Code-owned evidence candidates: split on sentence/line boundaries."""
    parts = re.split(r"(?<=[.!?\n])\s+", text or "")
    return [p.strip() for p in parts if p and p.strip()]


def _key_variants(key: str, label: str) -> tuple[set[str], set[str]]:
    """(phrase_variants, token_variants) for verbatim mention matching.

    Full phrases match by substring; single tokens match on word boundaries
    so ``design`` does not fire on ``designed``.
    """
    phrases: set[str] = set()
    tokens: set[str] = set()
    for raw in (key, label):
        norm = _normalize(raw.replace("-", " ").replace("_", " "))
        if norm:
            phrases.add(norm)
        norm_raw = _normalize(raw)
        if norm_raw:
            phrases.add(norm_raw)
    for tok in _normalize(f"{key} {label}").split():
        if len(tok) >= 3 and tok not in _MENTION_STOP:
            tokens.add(tok)
    return phrases, tokens


def _sentence_index(sentences: list[str]) -> list[tuple[str, str]]:
    return [(s, _normalize(s)) for s in sentences]


def skill_sentences(
    key: str, label: str, indexed: list[tuple[str, str]]
) -> list[str]:
    """Verbatim sentences mentioning the skill (capped). Grounded by
    construction - code copies them, Jev never rewords them."""
    phrases, tokens = _key_variants(key, label)
    phrase_res = [re.compile(rf"\b{re.escape(p)}\b") for p in phrases]
    token_res = [re.compile(rf"\b{re.escape(t)}\b") for t in tokens]
    hits: list[str] = []
    for original, norm in indexed:
        if not norm:
            continue
        if any(r.search(norm) for r in phrase_res) or any(r.search(norm) for r in token_res):
            hits.append(original[:300])
            if len(hits) >= JEV_MAX_EVIDENCE:
                break
    return hits


def mention_sweep(text: str, graph) -> dict[str, list[str]]:
    """Code-only skill sweep: canonical key -> verbatim evidence sentences.

    Used for the Jev-only skills parse (no model call at all - Jev judges
    these candidates later) and as the outage fallback.
    """
    indexed = _sentence_index(split_sentences(text))
    found: dict[str, list[str]] = {}
    for key in sorted(graph.keys):
        sentences = skill_sentences(key, graph.label(key), indexed)
        if sentences:
            found[key] = sentences
    return found


def _chunks(items: list, size: int):
    for start in range(0, len(items), size):
        yield items[start:start + size]


def _noul_prob(raw: object) -> float | None:
    if not isinstance(raw, dict):
        return None
    try:
        return max(0.0, min(1.0, float(raw.get("noul", 1.0))))
    except (TypeError, ValueError):
        return None


async def _noul_sweep(
    text: str,
    keys: list[str],
    graph,
    question: str,
    id_prefix: str,
) -> dict[str, float]:
    """One batched Noul per key. Returns {key: P(yes)}.

    Raises ParsingError when Jev cannot answer at all (service failure) -
    callers decide between the mention fallback and propagating.
    """
    state = {"document": (text or "")[:JEV_STATE_CHARS]}
    probs: dict[str, float] = {}
    for chunk in _chunks(list(keys), JEV_QUESTIONS_PER_CALL):
        questions = {
            f"{id_prefix}_{i}": {
                "type": "noul",
                "instructions": question.format(label=graph.label(key), key=key),
                "criteria": {
                    "true": "Yes - the document clearly supports this.",
                    "false": "No - absent, passing mention, or keyword coincidence.",
                },
            }
            for i, key in enumerate(chunk)
        }
        answers = await jev_module.system_one(state, questions)
        if not answers:
            raise ParsingError(
                "Jev request failed (no answer) - TYPESAFE_API_KEY valid "
                "but api.typesafe.ai unreachable or rate-limited."
            )
        for i, key in enumerate(chunk):
            prob = _noul_prob(answers.get(f"{id_prefix}_{i}"))
            if prob is not None:
                probs[key] = prob
    return probs


async def detect_resume_skills(text: str, graph) -> dict[str, float]:
    """Noul sweep: does the resume demonstrate each graph skill?"""
    jev_module.require_jev()
    keys = sorted(graph.keys)
    probs = await _noul_sweep(
        text, keys, graph, id_prefix="resume_skill",
        question=(
            "Does `document` (a resume) show the candidate using the skill "
            "'{label}' (`{key}`)? Count explicit mentions, tool use, or "
            "described work that clearly exercises it."
        ),
    )
    return {k: p for k, p in probs.items() if p >= JEV_DETECT_THRESHOLD}


async def detect_jd_skills(text: str, graph) -> dict[str, float]:
    """Noul sweep: does the JD genuinely require each graph skill?"""
    jev_module.require_jev()
    keys = sorted(graph.keys)
    probs = await _noul_sweep(
        text, keys, graph, id_prefix="jd_skill",
        question=(
            "Does `document` (a job description) genuinely require the skill "
            "'{label}' (`{key}`) for the role? A passing mention is not "
            "enough; the role must actually call for it."
        ),
    )
    return {k: p for k, p in probs.items() if p >= JEV_DETECT_THRESHOLD}


_RESUME_LEVEL_CRITERIA = [
    "No real evidence of this skill in the resume.",
    "Familiarity only: mentioned, studied, or basic exposure; no concrete use.",
    "Concrete practical use of the skill on a real task.",
    "Independent delivery: owned work using this skill end to end.",
    "Advanced: owned complex work and the resume describes the approach and outcome.",
    "Expert: multiple distinct advanced examples plus influence on others (standards adopted, guidance given).",
]

_JD_LEVEL_CRITERIA = [
    "Not actually required for the role.",
    "Beginner: familiarity is enough.",
    "Advanced beginner: can contribute with guidance.",
    "Intermediate: works independently (use when the JD demands the skill but states no depth).",
    "Advanced: deep, complex ownership expected.",
    "Expert: leads or sets direction in this skill.",
]


async def score_levels(
    text: str,
    keys: list[str],
    graph,
    contexts: dict[str, list[str]],
    criteria: list[str],
    id_prefix: str,
    what: str,
) -> dict[str, tuple[int, float]]:
    """One batched Score per key on the 0-5 rubric. Returns {key: (score, confidence)}."""
    state = {"document": (text or "")[:JEV_STATE_CHARS]}
    out: dict[str, tuple[int, float]] = {}
    for chunk in _chunks(list(keys), JEV_QUESTIONS_PER_CALL):
        questions = {}
        for i, key in enumerate(chunk):
            evidence = "; ".join(contexts.get(key, [])[:JEV_MAX_EVIDENCE])[:600]
            questions[f"{id_prefix}_{i}"] = {
                "type": "score",
                "instructions": (
                    f"{what} '{graph.label(key)}' (`{key}`)? Judge only what "
                    f"`document` states or directly implies."
                    + (f" Candidate evidence: {evidence}." if evidence else "")
                ),
                "criteria": criteria,
            }
        answers = await jev_module.system_one(state, questions)
        if not answers:
            raise ParsingError(
                "Jev request failed (no answer) - TYPESAFE_API_KEY valid "
                "but api.typesafe.ai unreachable or rate-limited."
            )
        for i, key in enumerate(chunk):
            raw = answers.get(f"{id_prefix}_{i}") or {}
            try:
                score = float(raw.get("score", 0.0))
                conf = float(raw.get("confidence", 0.0))
            except (TypeError, ValueError):
                continue
            out[key] = (max(0, min(5, round(score))), max(0.0, min(1.0, conf)))
    return out


def _level_or_fallback(scored: tuple[int, float] | None) -> tuple[int, str]:
    """Score -> (level, rubric tag). A low-confidence Score cannot place
    depth, so it keeps level 1 (presence was already established by
    detection) rather than guessing higher - same conservative rule as the
    LLM job-leveling prompt."""
    if scored is None:
        return 1, JEV_ONLY_FALLBACK_RUBRIC
    level, conf = scored
    if conf < JEV_SCORE_MIN_CONFIDENCE:
        return 1, JEV_ONLY_FALLBACK_RUBRIC
    return max(1, level), JEV_ONLY_RUBRIC


async def assess_resume_jev_only(
    redacted_text: str,
    employee_id: str,  # kept for signature parity; unused (no I/O here)
    graph,
    source: str = "resume",
) -> EmployeeAssessmentOutcome:
    """Full Jev-only leveling: Noul detect, Score levels, deterministic scores.

    Never returns silently-empty on a service failure when verbatim mentions
    exist - those fall back to level 1 with an explicit rubric tag.
    """
    jev_module.require_jev()
    outcome = EmployeeAssessmentOutcome()
    _ = employee_id
    try:
        detected = await detect_resume_skills(redacted_text, graph)
    except ParsingError as exc:
        logger.warning("Jev detection failed; mention fallback: %s", exc)
        outcome.leveler_warnings.append(str(exc))
        detected = {}
    contexts = {
        key: skill_sentences(key, graph.label(key), _sentence_index(split_sentences(redacted_text)))
        for key in detected
    }
    if detected:
        try:
            scored = await score_levels(
                redacted_text, sorted(detected), graph, contexts,
                _RESUME_LEVEL_CRITERIA, id_prefix="resume_level",
                what="How strong is the resume's evidence for",
            )
        except ParsingError as exc:
            logger.warning("Jev leveling failed; keeping detection at level 1: %s", exc)
            outcome.leveler_warnings.append(str(exc))
            scored = {}
    else:
        scored = {}
    if not detected:
        # Outage fallback: verbatim mentions at level 1 (explicitly tagged).
        for key, sentences in mention_sweep(redacted_text, graph).items():
            outcome.assessments.append(EmployeeSkillAssessment(
                skill=key, level=1, evidence=list(sentences), source=source,
                rubric_version=JEV_ONLY_FALLBACK_RUBRIC,
                assessment_reason="Explicit familiarity or learning (deterministic mention fallback: Jev detection unavailable)",
                rubric_evidence={"skill_key": key, "familiarity": list(sentences)},
            ))
            outcome.fallback_used += 1
        if not outcome.assessments:
            raise ParsingError(
                "Jev request failed and no verbatim skill mentions found - "
                "nothing to assess."
            )
        outcome.matched_map = {graph.label(a.skill): a.skill for a in outcome.assessments}
        return outcome
    for key in sorted(detected):
        level, rubric = _level_or_fallback(scored.get(key))
        if rubric == JEV_ONLY_FALLBACK_RUBRIC:
            outcome.fallback_used += 1
        outcome.assessments.append(EmployeeSkillAssessment(
            skill=key, level=float(level), evidence=list(contexts.get(key, [])),
            source=source, rubric_version=rubric,
            assessment_reason=f"Jev proficiency judgment (P(yes)={detected[key]:.2f})",
            rubric_evidence={"skill_key": key, "jev_detect_prob": detected[key]},
        ))
    outcome.matched_map = {graph.label(a.skill): a.skill for a in outcome.assessments}
    return outcome


async def parse_resume_jev_only(
    text: str,
    employee_id: str,
    graph,
) -> ParsedResume:
    """Code-only skills parse + Jev seniority. No generative call.

    ``text`` should already be the PII-redacted leveling view when called
    from the skills path. Profile sections (experience, education, bio)
    stay empty - Jev supplies judgments, not free-text extraction.
    """
    jev_module.require_jev()
    mentions = mention_sweep(text, graph)
    skills = [
        ExtractedSkill(
            label=graph.label(key),
            evidence=list(sentences),
            mentioned_explicitly=True,
        )
        for key, sentences in sorted(mentions.items())
    ]
    seniority = guess_seniority_level(text)
    try:
        seniority = await jev_module.refine_seniority(seniority, None, None, text)
    except Exception as exc:  # never break parsing for a judgment call
        logger.warning("Jev seniority refinement failed: %s", exc)
    return ParsedResume(
        employee_id=employee_id,
        seniority_level=seniority,
        skills=skills,
        raw_text=text,
    )


async def resolve_jd_jev_only(
    jd_text: str,
    job_id: str,
    graph,
) -> RequirementResolutionOutcome:
    """Full Jev-only JD resolution: Noul detect, Score required levels.

    Everything detected becomes mandatory - stack structure is a generative
    extraction with no Jev equivalent. The support check (already Jev Noul)
    still runs for parity with the LLM path.
    """
    jev_module.require_jev()
    outcome = RequirementResolutionOutcome()
    try:
        detected = await detect_jd_skills(jd_text, graph)
    except ParsingError as exc:
        logger.warning("Jev JD detection failed; mention fallback: %s", exc)
        detected = {}
    contexts = {
        key: skill_sentences(key, graph.label(key), _sentence_index(split_sentences(jd_text)))
        for key in detected
    }
    if detected:
        try:
            scored = await score_levels(
                jd_text, sorted(detected), graph, contexts,
                _JD_LEVEL_CRITERIA, id_prefix="jd_level",
                what="What level does the role require for",
            )
        except ParsingError as exc:
            logger.warning("Jev JD leveling failed; defaulting to level 1: %s", exc)
            scored = {}
    else:
        scored = {}
    if not detected:
        for key, sentences in mention_sweep(jd_text, graph).items():
            detected[key] = JEV_DETECT_THRESHOLD
            contexts[key] = sentences
        scored = {}
        if not detected:
            return outcome  # no mappable skills, same shape as the LLM path
    mandatory = [
        ResolvedRequirement(
            skill=key,
            required_level=float(max(1, scored.get(key, (1, 0.0))[0])),
            evidence=list(contexts.get(key, [])) or ["Jev-only JD detection"],
        )
        for key in sorted(detected)
    ]
    try:
        kept, dropped = await jev_module.check_requirement_support(
            [(r.skill, graph.label(r.skill), r.evidence) for r in mandatory],
            jd_text,
        )
    except Exception as exc:
        logger.warning("Requirement support check skipped: %s", exc)
        kept, dropped = [(r.skill, []) for r in mandatory], []
    drop_set = set(dropped)
    outcome.unsupported_requirements = sorted(drop_set)
    flag_notes = dict(kept)
    mandatory = [r for r in mandatory if r.skill not in drop_set]
    for r in mandatory:
        r.evidence.extend(n for n in flag_notes.get(r.skill, []) if n not in r.evidence)
    title = next((ln.strip() for ln in (jd_text or "").splitlines() if ln.strip()), "Untitled role")[:80]
    outcome.role = ResolvedRole(
        job_id=job_id, title=title, mandatory=mandatory, alternative_groups=[],
    )
    return outcome


async def jev_scrub_lines(text: str) -> tuple[str, int]:
    """Jev-only PII pass over document lines (names, street addresses).

    Runs AFTER the regex pass. Company/school names, job titles, and skill
    terms are explicitly NOT personal. Returns (redacted_text, redacted_count);
    degrades to the input unchanged when Jev cannot answer.
    """
    lines = (text or "").splitlines()
    targets = [i for i, ln in enumerate(lines) if ln.strip()]
    if not targets:
        return text, 0
    state = {"lines": [lines[i] for i in targets]}
    redacted = 0
    for chunk in _chunks(targets, JEV_QUESTIONS_PER_CALL):
        questions = {
            f"pii_{j}": {
                "type": "noul",
                "instructions": (
                    "Does `lines` entry "
                    + str(j)
                    + " contain a PERSON'S full or partial name, or a physical "
                    "street address (home or work location)? Company names, "
                    "school names, job titles, cities alone, and skill keywords "
                    "are NOT personal - answer no for those."
                ),
            }
            for j in range(len(chunk))
        }
        try:
            answers = await jev_module.system_one(state, questions)
        except Exception as exc:
            logger.warning("Jev PII line scan failed; keeping regex-only redaction: %s", exc)
            return text, redacted
        if not answers:
            logger.warning("Jev PII line scan unanswered; keeping regex-only redaction")
            return text, redacted
        for j, line_idx in enumerate(chunk):
            if (_noul_prob(answers.get(f"pii_{j}")) or 0.0) >= JEV_PII_LINE_THRESHOLD:
                lines[line_idx] = "[REDACTED]"
                redacted += 1
    return "\n".join(lines), redacted
