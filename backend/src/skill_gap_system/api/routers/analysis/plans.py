"""Learning plans: paths, role plans and the gap analyzer."""
from __future__ import annotations

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field

from skill_gap_system.api.dependencies import get_skill_graph
from skill_gap_system.api.routers.analysis.common import router
from skill_gap_system.skill_analysis.gap_analyzer import analyze_skill_gap
from skill_gap_system.skill_analysis.learning_paths import (
    RolePlan,
    RoleView,
    compute_role_plans,
    compute_tracks,
    sort_plans,
)
from skill_gap_system.skill_analysis.models import (
    EmployeeSkillAssessment,
    ResolvedAlternativeGroup,
    ResolvedAlternativeOption,
    ResolvedRequirement,
    ResolvedRole,
)
from skill_gap_system.skill_analysis.skill_graph import SkillGraphContext



class LearningPathRequest(BaseModel):
    target_skill: str
    employee_levels: dict[str, float] = Field(default_factory=dict)


class TrackStep(BaseModel):
    skill: str
    label: str
    required_level: float = Field(default=1, ge=1, le=5)
    current_level: float = Field(default=0, ge=0, le=5)
    status: str = "missing"


class TrackOut(BaseModel):
    label: str
    ancestors: list[str]
    ordered_steps: list[TrackStep]


class LearningPathResponse(BaseModel):
    target_skill: str
    tracks: list[TrackOut]


class RoleOptionInput(BaseModel):
    label: str
    skills: dict[str, float] = Field(default_factory=dict)


class RoleAlternativeGroupInput(BaseModel):
    group_label: str
    options: list[RoleOptionInput] = Field(default_factory=list)


class RoleInput(BaseModel):
    job_id: str
    title: str = ""
    mandatory: dict[str, float] = Field(default_factory=dict)
    alternative_groups: list[RoleAlternativeGroupInput] = Field(
        default_factory=list
    )


class RolePlansRequest(BaseModel):
    employee_levels: dict[str, float] = Field(default_factory=dict)
    role: RoleInput
    sort_mode: str = "missing"


class PlanRequirementOut(BaseModel):
    skill: str
    label: str
    required_level: float


class PlanPerRequirementOut(BaseModel):
    skill: str
    label: str
    required_level: float
    track: TrackOut
    missing: list[TrackStep]
    missing_count: int
    unlock_score: int


class RolePlanOut(BaseModel):
    label: str
    stack_options: dict[str, str]
    requirements: list[PlanRequirementOut]
    unmet_targets: list[str]
    missing: list[TrackStep]
    missing_count: int
    unlock_score: int
    ready: bool
    per_requirement: list[PlanPerRequirementOut]


class RolePlansResponse(BaseModel):
    plans: list[RolePlanOut]


class GapRequest(BaseModel):
    employee_id: str
    employee_skills: list[EmployeeSkillAssessment] = Field(default_factory=list)
    role: RoleInput


def _role_view_from_input(role: RoleInput) -> RoleView:
    mandatory = dict(role.mandatory)
    groups: dict[str, list[tuple[str, dict[str, int]]]] = {}
    for g in role.alternative_groups:
        opts = [(opt.label, dict(opt.skills)) for opt in g.options]
        groups[g.group_label] = opts
    return RoleView(
        role_id=role.job_id,
        name=role.title,
        mandatory=mandatory,
        alternative_groups=groups,
    )


def _track_to_out(track, graph: SkillGraphContext) -> TrackOut:
    d = track.to_dict(graph)
    return TrackOut(
        label=d["label"],
        ancestors=d["ancestors"],
        ordered_steps=[TrackStep(**s) for s in d["ordered_steps"]],
    )


def _plan_to_out(plan: RolePlan, graph: SkillGraphContext) -> RolePlanOut:
    d = plan.to_dict(graph)
    return RolePlanOut(
        label=d["label"],
        stack_options=d["stack_options"],
        requirements=[PlanRequirementOut(**r) for r in d["requirements"]],
        unmet_targets=d["unmet_targets"],
        missing=[TrackStep(**m) for m in d["missing"]],
        missing_count=d["missing_count"],
        unlock_score=d["unlock_score"],
        ready=d["ready"],
        per_requirement=[
            PlanPerRequirementOut(
                skill=pr["skill"],
                label=pr["label"],
                required_level=pr["required_level"],
                track=TrackOut(
                    label=pr["track"]["label"],
                    ancestors=pr["track"]["ancestors"],
                    ordered_steps=[TrackStep(**s) for s in pr["track"]["ordered_steps"]],
                ),
                missing=[TrackStep(**m) for m in pr["missing"]],
                missing_count=pr["missing_count"],
                unlock_score=pr["unlock_score"],
            )
            for pr in d["per_requirement"]
        ],
    )


@router.post("/learning-path", response_model=LearningPathResponse)
def learning_path_endpoint(
    body: LearningPathRequest,
    graph: SkillGraphContext = Depends(get_skill_graph),
):
    if not graph.known(body.target_skill):
        raise HTTPException(400, f"unknown skill '{body.target_skill}'")

    tracks = compute_tracks(graph, body.target_skill, body.employee_levels)
    return LearningPathResponse(
        target_skill=body.target_skill,
        tracks=[_track_to_out(t, graph) for t in tracks],
    )


@router.post("/role-plans", response_model=RolePlansResponse)
def role_plans_endpoint(
    body: RolePlansRequest,
    graph: SkillGraphContext = Depends(get_skill_graph),
):
    role_view = _role_view_from_input(body.role)
    plans = compute_role_plans(graph, role_view, body.employee_levels)
    if body.sort_mode in ("missing", "unlock", "balanced"):
        plans = sort_plans(plans, body.sort_mode)
    return RolePlansResponse(plans=[_plan_to_out(p, graph) for p in plans])


@router.post("/gap")
def gap_endpoint(
    body: GapRequest,
    graph: SkillGraphContext = Depends(get_skill_graph),
):
    """Compute the deterministic skill gap report."""
    role_view = _role_view_from_input(body.role)
    
    # BUG FIX: Properly instantiate Pydantic models instead of passing raw dicts
    resolved_mandatory = [
        ResolvedRequirement(skill=s, required_level=lvl)
        for s, lvl in role_view.mandatory.items()
    ]
    resolved_groups = []
    for gk, opts in role_view.alternative_groups.items():
        options = []
        for ol, sk in opts:
            reqs = [
                ResolvedRequirement(skill=s, required_level=lvl)
                for s, lvl in sk.items()
            ]
            options.append(ResolvedAlternativeOption(label=ol, skills=reqs))
        resolved_groups.append(
            ResolvedAlternativeGroup(group_label=gk, options=options)
        )
    
    resolved = ResolvedRole(
        job_id=role_view.role_id,
        title=role_view.name,
        mandatory=resolved_mandatory,
        alternative_groups=resolved_groups,
    )
    
    report = analyze_skill_gap(
        employee_id=body.employee_id,
        role=resolved,
        employee_skills=body.employee_skills,
    )
    return report.model_dump()
