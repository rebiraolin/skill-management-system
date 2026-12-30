"""Skill-level endpoints: the graph, cascade edits and next-skill ranking."""
from __future__ import annotations

import logging

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field

from skill_gap_system.api.dependencies import (
    get_current_user_id,
    get_required_supabase_client,
    get_skill_graph,
)
from skill_gap_system.api.routers.analysis.common import router
from skill_gap_system.skill_analysis.cascade import apply_cascade, apply_batch_cascade
from skill_gap_system.skill_analysis.skill_graph import SkillGraphContext
from skill_gap_system.supabase_store import (
    load_employee_skill_levels,
    persist_employee_skill_changes,
)


logger = logging.getLogger(__name__)



class SetSkillLevelRequest(BaseModel):
    skill: str
    level: float = Field(ge=0, le=5)


class BatchSkillLevelRequest(BaseModel):
    changes: list[SetSkillLevelRequest] = Field(min_length=1, max_length=1000)
    expected_levels: dict[str, float]


class CascadeChangeOut(BaseModel):
    skill: str
    new_level: float
    old_level: float
    is_direct: bool
    reason: str


class CascadeResponse(BaseModel):
    employee_id: str
    changes: list[CascadeChangeOut]
    final_levels: dict[str, float]


class RankCandidateIn(BaseModel):
    skill: str
    label: str = ""
    gap: float = Field(default=1, ge=0)
    unlock: int = Field(default=0, ge=0)


class RankNextRequest(BaseModel):
    employee_summary: str = ""
    candidates: list[RankCandidateIn] = Field(min_length=1, max_length=24)


class RankNextItemOut(BaseModel):
    skill: str
    rank: float
    value: float
    effort: float


class RankNextResponse(BaseModel):
    ordered: list[RankNextItemOut]
    method: str  # 'jev' or 'heuristic'


@router.get("/graph")
def get_graph(graph: SkillGraphContext = Depends(get_skill_graph)):
    return graph.to_dict()


@router.post("/cascade", response_model=CascadeResponse)
def cascade_endpoint(
    body: SetSkillLevelRequest,
    graph: SkillGraphContext = Depends(get_skill_graph),
    employee_id: str = Depends(get_current_user_id),
    supabase=Depends(get_required_supabase_client),
):
    if not graph.known(body.skill):
        raise HTTPException(400, f"unknown skill '{body.skill}'")

    current_levels = load_employee_skill_levels(supabase, employee_id)
    result = apply_cascade(graph, current_levels, body.skill, body.level)
    persist_employee_skill_changes(supabase, employee_id, result.changes)
    return CascadeResponse(
        employee_id=employee_id,
        changes=[
            CascadeChangeOut(
                skill=c.skill, new_level=c.new_level, old_level=c.old_level,
                is_direct=c.is_direct, reason=c.reason,
            ) for c in result.changes
        ],
        final_levels=result.final_levels,
    )


@router.post("/cascade-batch", response_model=CascadeResponse)
def batch_cascade_endpoint(
    body: BatchSkillLevelRequest,
    graph: SkillGraphContext = Depends(get_skill_graph),
    employee_id: str = Depends(get_current_user_id),
    supabase=Depends(get_required_supabase_client),
):
    edits = {change.skill: round(float(change.level), 2) for change in body.changes}
    if len(edits) != len(body.changes):
        raise HTTPException(400, "Each skill may appear only once in a draft")
    current = load_employee_skill_levels(supabase, employee_id)
    expected = {key: round(float(value), 2) for key, value in body.expected_levels.items() if float(value or 0) > 0}
    norm_current = {k: round(float(v), 2) for k, v in current.items()}
    if norm_current != expected:
        raise HTTPException(409, "Your saved skills changed in another session. The latest levels will be loaded; review your draft and save again.")
    try:
        result = apply_batch_cascade(graph, current, edits)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    try:
        persist_employee_skill_changes(supabase, employee_id, result.changes)
    except Exception as exc:
        logger.exception("Unable to finish saving skill draft")
        raise HTTPException(503, "Saving could not finish. Review the refreshed saved levels and retry your draft.") from exc
    return CascadeResponse(
        employee_id=employee_id,
        changes=[CascadeChangeOut(**vars(change)) for change in result.changes],
        final_levels=result.final_levels,
    )


@router.post("/rank-next", response_model=RankNextResponse)
async def rank_next_endpoint(
    body: RankNextRequest,
    graph: SkillGraphContext = Depends(get_skill_graph),
    _user: str = Depends(get_current_user_id),
):
    """Rank 'what to learn next' candidates.

    Jev Scores each candidate's role-progress value and learning effort in
    ONE batched call; code composes rank = (value+1)/(effort+1) tilted by
    unlock count. Without Jev, the same heuristic the frontend used
    (smallest gap, then unlocks) runs server-side so behavior is identical.
    """
    from skill_gap_system.shared import jev as jev_module

    candidates = [
        {
            "skill": c.skill,
            "label": c.label or graph.label(c.skill),
            "gap": c.gap,
            "unlock": c.unlock,
        }
        for c in body.candidates
        if graph.known(c.skill)
    ]
    if not candidates:
        raise HTTPException(400, "no known candidate skills")
    ranked = []
    try:
        ranked = await jev_module.rank_candidates(
            body.employee_summary or "An employee working toward a target role.",
            candidates,
        )
    except Exception as exc:
        logger.warning("Jev ranking skipped: %s", exc)
    if ranked:
        return RankNextResponse(
            ordered=[RankNextItemOut(**r) for r in ranked],
            method="jev",
        )
    ordered = sorted(
        candidates, key=lambda c: (c["gap"], -c["unlock"], c["label"])
    )
    return RankNextResponse(
        ordered=[
            RankNextItemOut(skill=c["skill"], rank=0.0, value=0.0, effort=0.0)
            for c in ordered
        ],
        method="heuristic",
    )
