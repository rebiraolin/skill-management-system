"""Normalize JD requirement labels onto the graph, then assign required levels.

Stage 3 of the pipeline on the job side: ParsedJob's free-text mandatory /
alternative-stack skills are mapped to canonical keys (unmatched labels are
skipped and reported back), and the LLM assigns each surviving requirement a
required_level on the platform 0-5 scale per the platform's role model. LLM
failures propagate - falling back to default levels would silently publish a
wrongly-leveled role.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

from skill_gap_system.skill_analysis.models import (
    MIN_LEVEL,
    ResolvedAlternativeGroup,
    ResolvedAlternativeOption,
    ResolvedRequirement,
    ResolvedRole,
)
from skill_gap_system.skill_analysis.prompts import (
    JOB_REQUIREMENT_LEVELING_SYSTEM_PROMPT,
    JOB_REQUIREMENT_LEVELING_USER_TEMPLATE,
)
from skill_gap_system.skill_analysis.skill_graph import SkillGraphContext
from skill_gap_system.shared.json_utils import coerce_list
from skill_gap_system.shared.llm.base import Message
from skill_gap_system.shared.llm.client import LLMClient
from skill_gap_system.shared.llm.json_task import complete_validated_json
from skill_gap_system.shared.llm.registry import Task, has_task_route

logger = logging.getLogger(__name__)


@dataclass
class RequirementResolutionOutcome:
    role: ResolvedRole | None = None
    unmatched_labels: list[str] = field(default_factory=list)
    unsupported_requirements: list[str] = field(default_factory=list)


def _build_leveled_lookup(graph: SkillGraphContext, data: object) -> dict[str, tuple[int, list[str]]]:
    if not isinstance(data, dict):
        raise TypeError(f"expected JSON object, got {type(data).__name__}")
        
    lower_to_actual = {k.lower(): k for k in graph.keys}
    lookup: dict[str, tuple[int, list[str]]] = {}
    
    for item in coerce_list(data.get("leveled")):
        if not isinstance(item, dict):
            continue
        key = str(item.get("skill_key") or "").strip()
        raw = item.get("required_level")
        if not key:
            continue
            
        if not graph.known(key):
            key = lower_to_actual.get(key.lower(), "")
        if not key or not graph.known(key):
            continue
            
        try:
            level = int(raw)
        except (TypeError, ValueError):
            raise ValueError(f"required_level for '{key}' must be an integer 0-5, got {raw!r}") from None
        if not (0 <= level <= 5):
            raise ValueError(f"required_level for '{key}' must be within 0-5, got {level}")
        lookup[key] = (
            level,
            [str(e) for e in coerce_list(item.get("evidence")) if str(e).strip()],
        )
    return lookup


def _requirement_block(requirements: list[ResolvedRequirement]) -> str:
    return "\n".join(
        f"- {r.skill}: evidence: " + ("; ".join(r.evidence) if r.evidence else "(none captured)")
        for r in requirements
    )


async def resolve_job_requirements(
    parsed_job,
    normalizer,
    llm_client: LLMClient,
    decision_only: bool | None = None,
) -> RequirementResolutionOutcome:
    """Map every JD skill label onto the graph, then grade required levels.

    With ``decision_only`` (or the ``JEV_ONLY=true`` env flag when the
    caller leaves it unset) the normalizer and LLM leveling are bypassed:
    Jev Noul detection + Score required-levels run straight on the graph
    (everything detected becomes mandatory - stack structure has no Jev
    equivalent; see skill_analysis.jev_only).
    """
    from skill_gap_system.shared.jev import is_jev_only

    if decision_only is None:
        decision_only = is_jev_only()

    if decision_only:
        from skill_gap_system.skill_analysis.jev_only import resolve_jd_jev_only

        return await resolve_jd_jev_only(
            parsed_job.raw_text, parsed_job.job_id, normalizer.skill_graph,
        )

    # No generative model assigned to leveling: the decision model grades the
    # requirements (its decision-only shape) rather than failing the parse.
    if not has_task_route(llm_client, Task.JOB_REQUIREMENT_LEVELING):
        from skill_gap_system.shared.jev import is_configured as jev_configured

        if jev_configured():
            from skill_gap_system.skill_analysis.jev_only import resolve_jd_jev_only

            logger.warning(
                "No model assigned to job requirement leveling; using the "
                "decision model"
            )
            return await resolve_jd_jev_only(
                parsed_job.raw_text, parsed_job.job_id, normalizer.skill_graph,
            )

    outcome = RequirementResolutionOutcome()

    mandatory_signals = parsed_job.mandatory_skills
    labels: list[str] = [s.label for s in mandatory_signals]
    for group in parsed_job.alternative_groups:
        for option in group.options:
            labels.extend(s.label for s in option.skills)

    deduped = list(dict.fromkeys(labels))
    normalization = await normalizer.normalize_labels(deduped)
    outcome.unmatched_labels = list(normalization.unmatched)
    if not normalization.matched:
        return outcome

    def resolve(reqs) -> list[ResolvedRequirement]:
        resolved_map: dict[str, ResolvedRequirement] = {}
        for r in reqs:
            key = normalization.matched.get(r.label)
            if key:
                if key in resolved_map:
                    resolved_map[key].evidence.extend(r.evidence)
                else:
                    resolved_map[key] = ResolvedRequirement(
                        skill=key, required_level=MIN_LEVEL, evidence=list(r.evidence)
                    )
        return list(resolved_map.values())

    resolved_mandatory = resolve(mandatory_signals)
    resolved_groups = [
        ResolvedAlternativeGroup(
            group_label=group.group_label,
            options=[
                ResolvedAlternativeOption(label=option.label, skills=resolve(option.skills))
                for option in group.options
            ],
        )
        for group in parsed_job.alternative_groups
    ]

    all_resolved: list[ResolvedRequirement] = list(resolved_mandatory)
    for group in resolved_groups:
        for option in group.options:
            all_resolved.extend(option.skills)
            
    all_resolved_map: dict[str, ResolvedRequirement] = {}
    for r in all_resolved:
        if r.skill in all_resolved_map:
            all_resolved_map[r.skill].evidence.extend(r.evidence)
        else:
            all_resolved_map[r.skill] = r
    all_resolved = list(all_resolved_map.values())
    
    if not all_resolved:
        return outcome

    leveled = await complete_validated_json(
        llm_client,
        task=Task.JOB_REQUIREMENT_LEVELING,
        messages=[
            Message(role="system", content=JOB_REQUIREMENT_LEVELING_SYSTEM_PROMPT),
            Message(
                role="user",
                content=JOB_REQUIREMENT_LEVELING_USER_TEMPLATE.format(
                    requirements=_requirement_block(all_resolved), text=parsed_job.raw_text
                ),
            ),
        ],
        build=lambda d: _build_leveled_lookup(normalizer.skill_graph, d),
        temperature=0.1,
    )

    def apply_levels(reqs: list[ResolvedRequirement]) -> list[ResolvedRequirement]:
        out = []
        for r in reqs:
            level, extra_evidence = leveled.get(r.skill, (r.required_level, []))
            out.append(
                ResolvedRequirement(
                    skill=r.skill,
                    required_level=level,
                    evidence=list(dict.fromkeys([*r.evidence, *extra_evidence])),
                )
            )
        return out

    leveled_mandatory = apply_levels(resolved_mandatory)
    leveled_groups = [
        ResolvedAlternativeGroup(
            group_label=g.group_label,
            options=[ResolvedAlternativeOption(label=o.label, skills=apply_levels(o.skills)) for o in g.options],
        )
        for g in resolved_groups
    ]

    # Jev support check (no-op without TYPESAFE_API_KEY): one batched Noul
    # per requirement against the JD text. Near-certain inventions are
    # dropped before publish; uncertain ones are flagged in evidence.
    import logging as _logging
    from skill_gap_system.shared import jev as jev_module

    _logger = _logging.getLogger(__name__)
    try:
        support_reqs: list[tuple[str, str, list[str]]] = []
        seen_support: set[str] = set()
        for r in leveled_mandatory:
            if r.skill not in seen_support:
                seen_support.add(r.skill)
                support_reqs.append((r.skill, normalizer.skill_graph.label(r.skill), r.evidence))
        for g in leveled_groups:
            for o in g.options:
                for r in o.skills:
                    if r.skill not in seen_support:
                        seen_support.add(r.skill)
                        support_reqs.append((r.skill, normalizer.skill_graph.label(r.skill), r.evidence))
        kept, dropped = await jev_module.check_requirement_support(
            support_reqs, parsed_job.raw_text
        )
        if dropped:
            outcome.unsupported_requirements = sorted(dropped)
            dropped_set = set(dropped)
            leveled_mandatory = [r for r in leveled_mandatory if r.skill not in dropped_set]
            for g in leveled_groups:
                for o in g.options:
                    o.skills = [r for r in o.skills if r.skill not in dropped_set]
            _logger.info("Jev dropped %d unsupported requirement(s): %s",
                         len(dropped), ", ".join(sorted(dropped)))
        flag_notes = dict(kept)
        if any(flag_notes.values()):
            for r in leveled_mandatory:
                r.evidence.extend(n for n in flag_notes.get(r.skill, []) if n not in r.evidence)
            for g in leveled_groups:
                for o in g.options:
                    for r in o.skills:
                        r.evidence.extend(n for n in flag_notes.get(r.skill, []) if n not in r.evidence)
    except Exception as exc:
        _logger.warning("Requirement support check skipped: %s", exc)

    outcome.role = ResolvedRole(
        job_id=parsed_job.job_id,
        title=parsed_job.title,
        mandatory=leveled_mandatory,
        alternative_groups=leveled_groups,
    )
    return outcome