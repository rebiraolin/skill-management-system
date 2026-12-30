"""Aspect endpoints: admin CRUD for composition edges + employee contextual levels.

- GET  /aspects/graph     , aspects grouped by parent + shared warnings
- POST /aspects/define    , admin: replace one parent's aspect list (weights sum to 1)
- POST /aspects/levels    , employee: set contextual aspect levels for a parent
- GET  /aspects/effective , employee: display-ready merged levels (global + derived)
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from skill_gap_system.api.demo_mode import effective_user_type
from skill_gap_system.api.dependencies import (
    get_current_user_id,
    get_required_supabase_client,
    get_skill_graph,
)
from skill_gap_system.skill_analysis.aspects import (
    SkillAspect,
    compute_derived_levels,
    merge_effective_levels,
    shared_aspect_warnings,
    validate_aspect_weights,
)
from skill_gap_system.skill_analysis.skill_graph import SkillGraphError
from skill_gap_system.supabase_store import (
    fetch_all_rows,
    load_effective_employee_levels,
    load_employee_aspect_levels,
    load_employee_skill_levels,
)

router = APIRouter(prefix="/aspects", tags=["aspects"])


class AspectEntryIn(BaseModel):
    aspect: str
    weight: float = Field(gt=0, le=1)


class DefineAspectsRequest(BaseModel):
    parent: str
    aspects: list[AspectEntryIn] = Field(min_length=1)


class AspectLevelIn(BaseModel):
    aspect: str
    level: float = Field(ge=0, le=5)


class SetAspectLevelsRequest(BaseModel):
    parent: str
    levels: list[AspectLevelIn] = Field(min_length=1)


class SimilarSkillIn(BaseModel):
    label: str
    limit: int = Field(default=6, ge=1, le=12)


class SimilarSkillOut(BaseModel):
    skill_key: str
    label: str
    probability: float


def _aspects_by_parent(graph) -> dict[str, list[SkillAspect]]:
    grouped: dict[str, list[SkillAspect]] = {}
    for entry in graph.aspects:
        grouped.setdefault(entry.parent, []).append(entry)
    return grouped


@router.get("/graph")
def aspects_graph(graph=Depends(get_skill_graph)):
    grouped = _aspects_by_parent(graph)
    return {
        "aspects": [
            {
                "parent": parent,
                "entries": [
                    {"aspect": e.aspect, "weight": e.weight}
                    for e in sorted(entries, key=lambda x: x.aspect)
                ],
            }
            for parent, entries in sorted(grouped.items())
        ],
        "shared": shared_aspect_warnings(grouped),
    }


@router.get("/jev-status")
def jev_status():
    """Whether Jev judgments are active (key configured). No secrets leak;
    the frontend uses this to decide between Jev ranking and heuristics."""
    from skill_gap_system.shared import jev as jev_module

    return {"configured": jev_module.is_configured()}


@router.post("/suggest-weights")
async def suggest_weights(
    body: DefineAspectsRequest,
    graph=Depends(get_skill_graph),
    _user: str = Depends(get_current_user_id),
):
    """Suggest importance weights for a parent's aspects (admin assist).

    Jev Scores each aspect's importance; CODE normalizes to sum 1. The
    caller reviews and saves via /aspects/define, nothing is written here.
    Falls back to even weights when Jev is unavailable.
    """
    if not graph.known(body.parent):
        raise HTTPException(400, f"unknown parent skill '{body.parent}'")
    labels = []
    for item in body.aspects:
        if not graph.known(item.aspect):
            raise HTTPException(400, f"unknown aspect skill '{item.aspect}'")
        labels.append(item.aspect)
    from skill_gap_system.shared import jev as jev_module

    try:
        suggested = await jev_module.suggest_weights(
            graph.label(body.parent),
            [graph.label(a) for a in labels],
        )
    except Exception:
        suggested = {}
    if suggested:
        by_label = {graph.label(a): a for a in labels}
        weights = {by_label[lbl]: w for lbl, w in suggested.items() if lbl in by_label}
    else:
        even = round(1.0 / len(labels), 4) if labels else 0
        weights = {a: even for a in labels}
    # Renormalize defensively so the response always sums to 1.
    total = sum(weights.values())
    if total > 0:
        weights = {a: round(w / total, 4) for a, w in weights.items()}
    return {
        "parent": body.parent,
        "suggestions": [
            {"aspect": a, "weight": weights.get(a, 0)} for a in labels
        ],
        "jev": bool(suggested),
    }


@router.post("/similar", response_model=list[SimilarSkillOut])
async def similar_skills(
    body: SimilarSkillIn,
    graph=Depends(get_skill_graph),
    _user: str = Depends(get_current_user_id),
):
    """Near-duplicate check for admin curation: batched Noul judgments of
    whether `label` describes the same skill as catalogue candidates.
    Empty when Jev is unavailable, creation proceeds unchecked.
    """
    from skill_gap_system.shared import jev as jev_module

    try:
        matches = await jev_module.similar_skills(
            body.label, graph, limit=body.limit
        )
    except Exception:
        matches = []
    return [
        SimilarSkillOut(skill_key=key, label=graph.label(key), probability=prob)
        for key, prob in matches
    ]


@router.post("/define")
def define_aspects(
    body: DefineAspectsRequest,
    graph=Depends(get_skill_graph),
    _admin: str = Depends(get_current_user_id),
    supabase=Depends(get_required_supabase_client),
):
    # Admin-only: mirror the JD-parse endpoint's inline check.
    if effective_user_type(supabase, _admin) != "admin":
        raise HTTPException(status_code=403, detail="Administrator access required")
    if not graph.known(body.parent):
        raise HTTPException(400, f"unknown parent skill '{body.parent}'")
    for item in body.aspects:
        if not graph.known(item.aspect):
            raise HTTPException(400, f"unknown aspect skill '{item.aspect}'")

    entries = [SkillAspect(parent=body.parent, aspect=a.aspect, weight=float(a.weight))
               for a in body.aspects]
    # Reject aspect cycles against the CURRENT graph (excluding this parent's
    # old rows, which are being replaced).
    remaining = [e for e in graph.aspects if e.parent != body.parent]
    from skill_gap_system.skill_analysis.aspects import find_aspect_cycle

    cycle = find_aspect_cycle(remaining + entries)
    if cycle is not None:
        raise HTTPException(400, f"Aspect cycle detected: {' -> '.join(cycle)}")
    try:
        validate_aspect_weights(entries)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

    skills = fetch_all_rows(supabase, "skills", "id,skill_key")
    id_by_key = {r["skill_key"]: str(r["id"]) for r in skills}
    if body.parent not in id_by_key:
        raise HTTPException(400, f"unknown parent skill '{body.parent}'")
    parent_id = id_by_key[body.parent]

    # Replace-all for this parent (delete + insert is atomic enough for admin use).
    supabase.table("skill_aspects").delete().eq("parent_skill_id", parent_id).execute()
    supabase.table("skill_aspects").insert([
        {
            "parent_skill_id": parent_id,
            "aspect_skill_id": id_by_key[a.aspect],
            "weight": round(float(a.weight), 5),
            "created_by": _admin,
        }
        for a in body.aspects
    ]).execute()
    return {"parent": body.parent, "aspects": [a.model_dump() for a in body.aspects]}


@router.post("/levels")
def set_aspect_levels(
    body: SetAspectLevelsRequest,
    graph=Depends(get_skill_graph),
    employee_id: str = Depends(get_current_user_id),
    supabase=Depends(get_required_supabase_client),
):
    if not graph.known(body.parent):
        raise HTTPException(400, f"unknown parent skill '{body.parent}'")
    if not graph.has_aspects(body.parent):
        raise HTTPException(
            400,
            f"'{graph.label(body.parent)}' has no aspects, set its level directly.",
        )
    allowed = {e.aspect for e in graph.aspects_of(body.parent)}
    # Transitive leaf aspects are settable too: contextual levels are scoped
    # to the ROOT parent, so e.g. tdd under ci-cd -> automated-testing is
    # stored as (ci-cd, tdd), exactly what the inline nested editor sends.
    allowed |= graph.transitive_leaf_aspects(body.parent)

    # A mid-level aspect (direct or nested) cannot be set directly, its
    # level is derived from its own sub-aspects. Reject with a pointer at
    # the expandable rows instead.
    nested = [lv.aspect for lv in body.levels
              if lv.aspect in allowed and graph.has_aspects(lv.aspect)]
    nested += [lv.aspect for lv in body.levels
               if lv.aspect not in allowed and graph.has_aspects(lv.aspect)
               and lv.aspect in graph.transitive_aspects(body.parent)]
    if nested:
        raise HTTPException(
            400,
            "These aspects have their own aspects so their levels are derived: "
            + ", ".join(sorted(graph.label(s) for s in set(nested)))
            + ". Expand them inline and set their sub-aspect levels instead.",
        )
    unknown = [lv.aspect for lv in body.levels if lv.aspect not in allowed]
    if unknown:
        raise HTTPException(
            400, f"not aspects of '{body.parent}': " + ", ".join(sorted(unknown))
        )

    skills = fetch_all_rows(supabase, "skills", "id,skill_key")
    id_by_key = {r["skill_key"]: str(r["id"]) for r in skills}
    parent_id = id_by_key.get(body.parent)
    if parent_id is None:
        raise HTTPException(400, f"unknown parent skill '{body.parent}'")

    upserts = []
    delete_ids: list[str] = []
    for item in body.levels:
        aspect_id = id_by_key.get(item.aspect)
        if aspect_id is None:
            continue
        level = round(float(item.level), 2)
        if level > 0:
            upserts.append({
                "employee_id": employee_id,
                "parent_skill_id": parent_id,
                "aspect_skill_id": aspect_id,
                "level": level,
                "source": "self_assessed",
            })
        else:
            delete_ids.append(aspect_id)
    try:
        if upserts:
            supabase.table("employee_aspect_levels").upsert(
                upserts, on_conflict="employee_id,parent_skill_id,aspect_skill_id"
            ).execute()
        for aspect_id in delete_ids:
            supabase.table("employee_aspect_levels").delete() \
                .eq("employee_id", employee_id) \
                .eq("parent_skill_id", parent_id) \
                .eq("aspect_skill_id", aspect_id).execute()
    except Exception as exc:
        raise HTTPException(
            503,
            "Aspect levels could not be saved. If the database predates the "
            "aspects migration, run supabase_aspects.sql first.",
        ) from exc

    return effective_levels(employee_id, graph, supabase)


@router.get("/effective")
def effective_levels(
    employee_id: str = Depends(get_current_user_id),
    graph=Depends(get_skill_graph),
    supabase=Depends(get_required_supabase_client),
):
    global_levels = load_employee_skill_levels(supabase, employee_id)
    contextual: dict[tuple[str, str], float] = {}
    try:
        contextual = load_employee_aspect_levels(supabase, employee_id)
    except Exception:
        contextual = {}
    grouped = _aspects_by_parent(graph)
    derived = compute_derived_levels(global_levels, contextual, grouped)
    merged = merge_effective_levels(global_levels, contextual, grouped)
    # Per-parent breakdown for the radar chart (effective aspect levels).
    from skill_gap_system.skill_analysis.aspects import effective_aspect_level

    breakdown: dict[str, list[dict]] = {}
    for parent, entries in grouped.items():
        breakdown[parent] = [
            {
                "aspect": e.aspect,
                "label": graph.label(e.aspect),
                "weight": e.weight,
                "level": round(effective_aspect_level(
                    e.aspect, parent, global_levels, contextual, grouped, set(),
                ), 2),
                "has_aspects": graph.has_aspects(e.aspect),
            }
            for e in sorted(entries, key=lambda x: x.aspect)
        ]
    # Which contextual rows exist (to distinguish "set to 0" from "never set").
    contextual_out = [
        {"parent": p, "aspect": a, "level": lvl}
        for (p, a), lvl in sorted(contextual.items())
    ]
    return {
        "global_levels": global_levels,
        "contextual_levels": contextual_out,
        "derived_levels": derived,
        "effective_levels": merged,
        "breakdown": breakdown,
        "shared": shared_aspect_warnings(grouped),
    }
