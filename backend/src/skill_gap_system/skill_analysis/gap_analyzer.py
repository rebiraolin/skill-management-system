"""Compare employee skill assessments against a resolved role.

Deliberately deterministic - NO LLM here. Gap rules are policy (HR-facing),
change frequently, and must be cheap, reproducible, and unit-testable.

Readiness rule per the platform spec: every mandatory requirement met AND at
least one complete option in each alternative group satisfied. Per-skill:
status is "below" / "met" / "exceeds"; gap = required - current (>0 shortfall).
"""
from __future__ import annotations

from skill_gap_system.skill_analysis.models import (
    EmployeeSkillAssessment,
    GroupEvaluation,
    OptionEvaluation,
    ResolvedRole,
    SkillGapItem,
    SkillGapReport,
)


def _item(skill: str, required_level: int, current: int, evidence: list[str]) -> SkillGapItem:
    return SkillGapItem(
        skill=skill,
        current_level=max(current, 0),
        required_level=required_level,
        gap=required_level - current,
        status="below" if current < required_level else ("exceeds" if current > required_level else "met"),
        evidence=evidence,
    )


def _evaluate_option(option, level_by_key: dict[str, int]) -> OptionEvaluation:
    missing: list[str] = []
    deficit = 0
    for req in option.skills:
        shortfall = req.required_level - level_by_key.get(req.skill, 0)
        if shortfall > 0:
            missing.append(req.skill)
            deficit += shortfall
    return OptionEvaluation(
        option_label=option.label,
        missing_skills=missing,
        total_deficit=deficit,
        satisfied=not missing and bool(option.skills),
    )


def analyze_skill_gap(
    employee_id: str,
    role: ResolvedRole,
    employee_skills: list[EmployeeSkillAssessment],
) -> SkillGapReport:
    """Build the gap report for one employee vs one resolved role.

    An employee skill absent from the graph or below any requirement simply
    counts as level 0 for that requirement; extra employee skills that the
    role doesn't require are ignored here (they surface elsewhere, e.g.
    profile views).
    """
    level_by_key: dict[str, int] = {}
    evidence_by_key: dict[str, list[str]] = {}
    for assessment in employee_skills:
        if assessment.level > level_by_key.get(assessment.skill, 0):
            level_by_key[assessment.skill] = assessment.level
            evidence_by_key[assessment.skill] = assessment.evidence

    mandatory_gaps = sorted(
        (
            _item(r.skill, r.required_level, level_by_key.get(r.skill, 0), evidence_by_key.get(r.skill, []))
            for r in role.mandatory
        ),
        key=lambda g: (-g.gap, g.skill),
    )

    groups = [
        GroupEvaluation(
            group_label=g.group_label,
            options=sorted(
                (_evaluate_option(o, level_by_key) for o in g.options),
                key=lambda ev: (len(ev.missing_skills), ev.total_deficit),
            ),
        )
        for g in role.alternative_groups
    ]
    for group in groups:
        group.satisfied_by_any_option = any(o.satisfied for o in group.options)
        group.best_option_label = group.options[0].option_label if group.options else None

    unmet_mandatory = sum(1 for g in mandatory_gaps if g.status == "below")
    unmet_groups = sum(1 for g in groups if not g.satisfied_by_any_option)

    parts: list[str] = []
    if unmet_mandatory == 0 and unmet_groups == 0:
        parts.append("Meets all role requirements.")
    else:
        if unmet_mandatory:
            worst = mandatory_gaps[0]
            parts.append(f"{unmet_mandatory} mandatory requirement(s) unmet (largest: {worst.skill}).")
        if unmet_groups:
            parts.append(f"{unmet_groups} alternative group(s) with no satisfied stack.")
    if not (role.mandatory or role.alternative_groups):
        parts.append("Role has no requirements to compare against.")

    return SkillGapReport(
        employee_id=employee_id,
        job_id=role.job_id,
        mandatory_gaps=mandatory_gaps,
        groups=groups,
        unmet_mandatory_count=unmet_mandatory,
        unmet_group_count=unmet_groups,
        ready=unmet_mandatory == 0 and unmet_groups == 0 and bool(role.mandatory or role.alternative_groups),
        summary=" ".join(parts),
    )
