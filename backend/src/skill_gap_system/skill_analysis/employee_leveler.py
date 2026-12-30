"""Assign a current proficiency level (0-5) to each employee skill.

Stage 3 of the pipeline: input skills are already normalized to canonical
graph keys (with evidence notes from the resume); the LLM extracts a checklist for each one; code assigns levels
from the evidence plus the PII-redacted resume text. Output is validated
against the graph, so unknown keys can never enter an assessment. Batch
failures are isolated with a deterministic familiarity fallback - one bad
batch never fails the whole resume.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from skill_gap_system.skill_analysis.models import EmployeeSkillAssessment, SkillSource
from skill_gap_system.skill_analysis.prompts import (
    EMPLOYEE_LEVELING_SYSTEM_PROMPT,
    EMPLOYEE_LEVELING_USER_TEMPLATE,
)
from skill_gap_system.shared.llm.base import Message
from skill_gap_system.shared.llm.client import LLMClient
from skill_gap_system.shared.llm.json_task import LLMFormatError, complete_validated_json
from skill_gap_system.shared.llm.registry import Task, has_task_route

logger = logging.getLogger(__name__)


def _canon(value: str) -> str:
    """Punctuation/whitespace-insensitive form for key recovery.

    "Business Reporting" -> "businessreporting", "business-reporting" ->
    "businessreporting", "A/B Testing" -> "abtesting". Used ONLY to recover
    a model answer that copied a display label instead of the canonical key
    - never to invent a new skill.
    """
    return re.sub(r"[^a-z0-9]", "", value.casefold().strip())


@dataclass
class EmployeeAssessmentOutcome:
    assessments: list[EmployeeSkillAssessment] = field(default_factory=list)
    unmatched_labels: list[str] = field(default_factory=list)
    matched_map: dict[str, str] = field(default_factory=dict)
    grounded_dropped: int = 0  # evidence notes Jev judged unsupported
    fallback_used: int = 0  # batches/keys rescued without LLM evidence
    leveler_warnings: list[str] = field(default_factory=list)


def _build_leveler(skill_graph, source, expected_keys, resume_text, label_by_key=None):
    """Build the json_task validator for one leveling batch.

    ``label_by_key`` maps canonical key -> original free-text label(s) from
    this batch's normalization step. It is the missing link the old code
    dropped: the model frequently echoes the ``(label: ...)`` text from the
    signals block instead of the canonical key, and without the original
    labels the validator could not recover those answers - every such batch
    raised, retried 3x with the same outcome, and 500'd the whole resume.
    """
    from skill_gap_system.skill_analysis.resume_rubric import EvidenceResponse, RUBRIC_VERSION, score_evidence
    expected = set(expected_keys)
    label_by_key = dict(label_by_key or {})

    # Alias index: exact casefold forms AND punctuation-insensitive forms,
    # from canonical keys, graph display labels, AND the original input
    # labels for this batch. A normalized form only counts when it maps to
    # exactly one expected key (ambiguous forms are left unresolved rather
    # than guessed).
    aliases: dict[str, set[str]] = {}
    norm_aliases: dict[str, set[str]] = {}

    def _add_alias(name, key):
        if not name or not name.strip():
            return
        aliases.setdefault(name.strip().casefold(), set()).add(key)
        norm = _canon(name)
        if norm:
            norm_aliases.setdefault(norm, set()).add(key)

    for key in expected:
        _add_alias(key, key)
        try:
            _add_alias(skill_graph.label(key), key)
        except Exception:
            pass
    for key, labels in label_by_key.items():
        if key not in expected:
            continue
        if isinstance(labels, str):
            labels = [labels]
        for lab in (labels or []):
            _add_alias(lab, key)

    def _resolve(raw_key: str) -> str | None:
        cleaned = (raw_key or "").strip()
        if not cleaned:
            return None
        if cleaned in expected:
            return cleaned
        matches = aliases.get(cleaned.casefold(), set())
        if len(matches) == 1:
            return next(iter(matches))
        norm_matches = norm_aliases.get(_canon(cleaned), set())
        if len(norm_matches) == 1:
            return next(iter(norm_matches))
        return None

    def build(data):
        if isinstance(data, list):
            data = {"assessed": data}
        response = EvidenceResponse.model_validate(data)
        # Tolerant coverage: weak models mirror the per-label signal list
        # (one entry per label -> duplicate keys) and sometimes drop or add
        # skills. Duplicates collapse to the strongest claim, unknown keys
        # are dropped, and a missing key is equivalent to a level-0 one (the
        # DB stores no row below level 1). A batch that maps to nothing is
        # therefore NOT worth a corrective re-prompt - that retry loop is
        # exactly what 500'd every affected resume 3 attempts later. Log it
        # and return the (possibly empty) partial result; the caller fills
        # missing keys with a deterministic familiarity fallback.
        best = {}
        for item in response.assessed:
            resolved = _resolve(item.skill_key)
            if resolved is None:
                continue
            item.skill_key = resolved
            level, reason = score_evidence(item, resume_text)
            existing = best.get(item.skill_key)
            if existing is None or level > existing[0]:
                best[item.skill_key] = (level, reason, item)
        if not best:
            received = sorted({str(getattr(item, "skill_key", "") or "") for item in response.assessed})[:10]
            logger.warning(
                "Leveler batch mapped 0/%d expected skills (expected=%s received=%s); "
                "returning empty partial result instead of retrying",
                len(expected), sorted(expected), received,
            )
            return []
        missing = sorted(expected - set(best))
        if missing:
            logger.info("Leveler returned no assessment for: %s", ", ".join(missing))
        assessments = []
        for key in sorted(best):
            level, reason, item = best[key]
            quotes = list(item.familiarity)
            for example in item.examples:
                quotes.extend(example.practical + example.independent + example.challenge + example.approach + example.outcome)
            quotes.extend(item.influence)
            assessments.append(EmployeeSkillAssessment(skill=key, level=level,
                evidence=list(dict.fromkeys(quotes)), source=source, rubric_version=RUBRIC_VERSION,
                assessment_reason=reason, rubric_evidence=item.model_dump()))
        return assessments
    # Expose resolver for unit tests / debugging without reaching into closure.
    build.resolve_skill_key = _resolve  # type: ignore[attr-defined]
    build.expected_keys = sorted(expected)  # type: ignore[attr-defined]
    return build


async def _fallback_assessments_for_batch(batch, key_to_evidence, resume_text, source):
    """Deterministic rescue when the LLM batch yields nothing usable.

    Uses the extractor's own evidence notes as familiarity claims (Rubric v2
    scores any non-empty familiarity as level 1). Keys with no evidence at
    all stay at level 0 and produce no row - matching the DB contract that
    level 0 means "no stored row". This guarantees a resume never 500s just
    because a weak model echoed labels instead of canonical keys.
    """
    from skill_gap_system.skill_analysis.resume_rubric import (
        RUBRIC_VERSION,
        SkillEvidence,
        score_evidence,
    )

    rescued = []
    for key in batch:
        notes = [n for n in dict.fromkeys(key_to_evidence.get(key, [])) if n and n.strip()][:2]
        if not notes:
            continue
        item = SkillEvidence(skill_key=key, familiarity=notes)
        level, reason = score_evidence(item, resume_text)
        if level <= 0:
            continue
        rescued.append(EmployeeSkillAssessment(
            skill=key, level=level, evidence=list(notes), source=source,
            rubric_version=RUBRIC_VERSION + "+fallback",
            assessment_reason=reason + " (deterministic fallback: LLM evidence extraction failed)",
            rubric_evidence=item.model_dump(),
        ))
    return rescued


async def assess_employee_skills(
    parsed_resume,
    normalizer,
    llm_client: LLMClient,
    source: SkillSource = "resume",
    skills_only: bool | None = None,
) -> EmployeeAssessmentOutcome:
    """Normalize the resume's extracted skill signals onto the graph, then
    extract evidence and deterministically score each mapped skill with Rubric v2.

    ``parsed_resume`` must already be the PII-redacted leveling view
    (pii_scrubber.redact_resume_for_leveling). Batch failures are isolated:
    a batch the LLM cannot evidence falls back to deterministic level-1
    familiarity assessments instead of failing the whole resume.

    With ``skills_only`` (or ``JEV_ONLY=true`` when the caller leaves the
    flag unset) the normalizer and LLM evidence extraction are bypassed
    entirely: Jev Noul detection + Score leveling run straight on the graph
    (see skill_analysis.jev_only).
    """
    from skill_gap_system.shared.jev import is_jev_only

    if skills_only is None:
        skills_only = is_jev_only()

    if skills_only:
        from skill_gap_system.skill_analysis.jev_only import (
            assess_resume_jev_only,
        )

        return await assess_resume_jev_only(
            parsed_resume.raw_text, parsed_resume.employee_id,
            normalizer.skill_graph, source=source,
        )

    from skill_gap_system.shared.jev import is_configured as jev_configured

    # No generative model assigned to leveling: grade the signals with the
    # decision model - the same path skills-only mode uses - instead of
    # failing the parse or silently falling back to the rubric guess.
    if not has_task_route(llm_client, Task.EMPLOYEE_SKILL_LEVELING) and jev_configured():
        from skill_gap_system.skill_analysis.jev_only import assess_resume_jev_only

        logger.warning(
            "No model assigned to employee skill leveling; using the decision model"
        )
        return await assess_resume_jev_only(
            parsed_resume.raw_text, parsed_resume.employee_id,
            normalizer.skill_graph, source=source,
        )

    outcome = EmployeeAssessmentOutcome()
    labels = [s.label for s in parsed_resume.skills]
    # Jev grounding gate (no-op without TYPESAFE_API_KEY): one batched Noul
    # per raw evidence note against the resume text. Unsupported notes are
    # removed BEFORE leveling so invented specifics can't inflate levels.
    from skill_gap_system.shared import jev as jev_module

    try:
        raw_notes = list(dict.fromkeys(
            n.strip() for s in parsed_resume.skills
            for n in (s.evidence or []) if n and n.strip()
        ))
        _kept, dropped = await jev_module.ground_notes(
            raw_notes, parsed_resume.raw_text, about="the candidate's skills"
        )
        if dropped:
            kept_set = set(_kept)
            for s in parsed_resume.skills:
                s.evidence = [n for n in (s.evidence or []) if n.strip() in kept_set]
            outcome.grounded_dropped = dropped
            logger.info("Jev grounding dropped %d unsupported evidence note(s)", dropped)
    except Exception as exc:
        logger.warning("Evidence grounding skipped: %s", exc)
    normalization = await normalizer.normalize_labels(labels)
    outcome.unmatched_labels = list(normalization.unmatched)
    outcome.matched_map = dict(normalization.matched)

    matched_keys = sorted(set(normalization.matched.values()))
    if not matched_keys:
        return outcome

    # Evidence per canonical key (for the prompt AND the fallback path).
    key_to_evidence: dict[str, list[str]] = {}
    key_to_labels: dict[str, list[str]] = {}
    for s in parsed_resume.skills:
        key = normalization.matched.get(s.label)
        if not key:
            continue
        key_to_labels.setdefault(key, [])
        if s.label not in key_to_labels[key]:
            key_to_labels[key].append(s.label)
        key_to_evidence.setdefault(key, []).extend(s.evidence or [])

    # Keep evidence output bounded while retaining the full source for context.
    for offset in range(0, len(matched_keys), 3):
        batch = matched_keys[offset:offset + 3]
        signals_block = "\n".join(
            f"- {normalization.matched[s.label]} (label: {s.label})\n  evidence: "
            + ("; ".join(s.evidence) if s.evidence else "(none captured)")
            for s in parsed_resume.skills
            if normalization.matched.get(s.label) in batch
        )
        batch_labels = {key: key_to_labels.get(key, []) for key in batch}
        expected_keys_block = ", ".join(f'"{k}"' for k in batch)
        try:
            assessments = await complete_validated_json(
                llm_client, task=Task.EMPLOYEE_SKILL_LEVELING,
                messages=[
                    Message(role="system", content=EMPLOYEE_LEVELING_SYSTEM_PROMPT),
                    Message(role="user", content=EMPLOYEE_LEVELING_USER_TEMPLATE.format(
                        signals=signals_block, text=parsed_resume.raw_text,
                        expected_keys=expected_keys_block)),
                ],
                build=_build_leveler(
                    normalizer.skill_graph, source, batch,
                    parsed_resume.raw_text, label_by_key=batch_labels),
                temperature=0.0,
            )
        except (LLMFormatError, Exception) as exc:
            # Fault isolation: one bad batch (invalid JSON after retries,
            # provider outage mid-resume, etc.) must not 500 the whole parse.
            logger.warning(
                "Leveler batch %s failed (%s); using deterministic fallback",
                batch, exc,
            )
            outcome.leveler_warnings.append(f"batch {batch}: {exc}")
            assessments = []
        covered = {a.skill for a in assessments}
        missing = [k for k in batch if k not in covered]
        if missing:
            rescued = await _fallback_assessments_for_batch(
                missing, key_to_evidence, parsed_resume.raw_text, source)
            if rescued:
                logger.info(
                    "Leveler fallback rescued %d/%d missing key(s): %s",
                    len(rescued), len(missing),
                    ", ".join(a.skill for a in rescued),
                )
                outcome.fallback_used += len(rescued)
                assessments.extend(rescued)
            still_missing = sorted(set(missing) - {a.skill for a in rescued})
            if still_missing:
                logger.info(
                    "Leveler batch %s: no evidence for %s (level 0, no row stored)",
                    batch, ", ".join(still_missing),
                )
        outcome.assessments.extend(assessments)
    return outcome
