"""Learning path computation (port of the prototype's path engine).

Two modes:

1. **Single-skill path** (compute_tracks(target_id)): walks every 'requires'
   predecessor of the target, recursively, and returns the merged set of
   all ancestor skills, the deterministic ordered list of prerequisites
   the employee must hold at the required levels before `target` unlocks.
   The prototype computes multiple "tracks" (one per disjunction of paths
   through the DAG), but since every 'requires' edge is AND-logic there is
   effectively only one merged path; we keep the same list-of-tracks shape
   for forward-compat with the prototype's UI.

2. **Role plans** (compute_role_plans(role, employee_levels)): generates
   one training plan per alternative stack of the role. For each unmet
   requirement, picks the best track (fewest missing, then highest unlock
   score). The union of all selected tracks' missing skills is the plan's
   "skills to learn" list, sorted topologically so the employee can learn
   in order.

The module is deterministic and DB-free: callers pass a graph context and
the employee's current levels (skill_key -> level), and get back plain
dataclasses. The API layer serializes them.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from skill_gap_system.skill_analysis.skill_graph import SkillGraphContext

if TYPE_CHECKING:
    from skill_gap_system.skill_analysis.models import ResolvedRole

# Matches the prototype's MAX_TRACKS_PER_NODE. Prevents combinatorial
# explosion on graphs with many branching prerequisite paths.
_MAX_TRACKS_PER_NODE = 10


# ------------------------------------------------------------------
# Data classes
# ------------------------------------------------------------------

@dataclass
class Track:
    """One learning path to reach a target skill. `ancestors` is the set
    of all skills transitively required; `ordered_steps` is the same set
    sorted topologically so the employee can learn in sequence."""
    ancestors: frozenset[str]
    ordered_steps: list[str]
    progress: dict[str, dict[str, int | str]] = field(default_factory=dict)

    def to_dict(self, graph: SkillGraphContext) -> dict:
        return {
            "label": "Direct Path",
            "ancestors": sorted(self.ancestors),
            "ordered_steps": [
                {
                    "skill": s,
                    "label": graph.label(s),
                    "required_level": self.progress.get(s, {}).get(
                        "required_level", 1
                    ),
                    "current_level": self.progress.get(s, {}).get(
                        "current_level", 0
                    ),
                    "status": self.progress.get(s, {}).get("status", "missing"),
                }
                for s in self.ordered_steps
            ],
        }


@dataclass
class PerRequirement:
    """The chosen track for one unmet role requirement."""
    skill: str
    required_level: int
    track: Track
    missing: list[str]
    missing_count: int
    unlock_score: int


@dataclass
class RolePlan:
    """One training plan for a role (one combination of alternative-stack
    choices, or the single mandatory-only plan when the role has no
    alternative groups)."""
    label: str
    stack_option_keys: dict[str, str]  # group_label -> option_label
    requirements: list[tuple[str, int]]
    unmet_targets: set[str] = field(default_factory=set)
    missing: list[str] = field(default_factory=list)
    missing_count: int = 0
    unlock_score: int = 0
    per_requirement: list[PerRequirement] = field(default_factory=list)
    ready: bool = False

    def to_dict(self, graph: SkillGraphContext) -> dict:
        return {
            "label": self.label,
            "stack_options": dict(self.stack_option_keys),
            "requirements": [
                {"skill": s, "label": graph.label(s), "required_level": lvl}
                for s, lvl in self.requirements
            ],
            "unmet_targets": sorted(self.unmet_targets),
            "missing": [
                {"skill": s, "label": graph.label(s)} for s in self.missing
            ],
            "missing_count": self.missing_count,
            "unlock_score": self.unlock_score,
            "ready": self.ready,
            "per_requirement": [
                {
                    "skill": pr.skill,
                    "label": graph.label(pr.skill),
                    "required_level": pr.required_level,
                    "track": pr.track.to_dict(graph),
                    "missing": [
                        {"skill": s, "label": graph.label(s)}
                        for s in pr.missing
                    ],
                    "missing_count": pr.missing_count,
                    "unlock_score": pr.unlock_score,
                }
                for pr in self.per_requirement
            ],
        }


# ------------------------------------------------------------------
# RoleView, flat role shape used by the engines
# ------------------------------------------------------------------

@dataclass
class RoleView:
    """Flat role shape used by the learning-path and L&D engines.

    Use from_resolved_role() or from_dict() to build one from your data
    source. `mandatory` and each option's `skills` are {skill_key: level}
    dicts (the same shape the prototype uses internally).
    """
    role_id: str
    name: str
    mandatory: dict[str, int]
    # group_label -> list of (option_label, {skill_key: required_level})
    alternative_groups: dict[str, list[tuple[str, dict[str, int]]]]

    @classmethod
    def from_resolved_role(cls, role: "ResolvedRole") -> "RoleView":
        """Adapt a ResolvedRole (pydantic model from
        job_requirement_leveler.py) into this flat shape."""
        mandatory = {r.skill: r.required_level for r in role.mandatory}
        groups: dict[str, list[tuple[str, dict[str, int]]]] = {}
        for g in role.alternative_groups:
            options: list[tuple[str, dict[str, int]]] = []
            for opt in g.options:
                skills = {s.skill: s.required_level for s in opt.skills}
                options.append((opt.label, skills))
            groups[g.group_label] = options
        return cls(
            role_id=role.job_id,
            name=role.title,
            mandatory=mandatory,
            alternative_groups=groups,
        )

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "RoleView":
        """Build from the prototype's role dict shape:
        {id, name, required: {skill: level},
         alternativeGroups: {groupKey: [{label, skills: {skill: level}}]}}
        """
        mandatory = {k: int(v) for k, v in d.get("required", {}).items()}
        raw_groups = d.get("alternativeGroups", {}) or {}
        groups: dict[str, list[tuple[str, dict[str, int]]]] = {}
        for gk, options in raw_groups.items():
            opts: list[tuple[str, dict[str, int]]] = []
            for opt in options:
                label = opt.get("label", "")
                skills = {k: int(v) for k, v in opt.get("skills", {}).items()}
                opts.append((label, skills))
            groups[gk] = opts
        return cls(
            role_id=d.get("id", ""),
            name=d.get("name", ""),
            mandatory=mandatory,
            alternative_groups=groups,
        )


# ------------------------------------------------------------------
# Single-skill path engine
# ------------------------------------------------------------------

def _tracks_for(graph: SkillGraphContext, node_id: str) -> list[set[str]]:
    """Compute every distinct track (set of ancestors) leading to `node_id`.

    A node with no requires-predecessors has one empty-ancestor track.
    Otherwise, for every requires-predecessor `p`, we take the cross-product
    of the current combinations with the tracks of `p` (each track of `p`
    contributes its own ancestors plus `p` itself). Results are deduped by
    signature and trimmed to _MAX_TRACKS_PER_NODE.

    Memoized via a closure-local dict, fresh per call, which is correct
    because the graph is immutable.
    """
    memo: dict[str, list[set[str]]] = {}

    def visit(n: str) -> list[set[str]]:
        if n in memo:
            return memo[n]
        preds = graph.requires_predecessors(n)
        if not preds:
            memo[n] = [set()]
            return memo[n]
        combos: list[set[str]] = [set()]
        for src, _required in preds:
            sub_tracks = visit(src)
            next_combos: list[set[str]] = []
            for combo in combos:
                for sub in sub_tracks:
                    merged = set(combo)
                    merged.add(src)
                    merged.update(sub)
                    next_combos.append(merged)
            # Dedupe by sorted-tuple signature, trim to limit.
            seen: dict[tuple, set[str]] = {}
            for c in next_combos:
                sig = tuple(sorted(c))
                if sig not in seen:
                    seen[sig] = c
            combos = sorted(seen.values(), key=lambda s: len(s))[
                :_MAX_TRACKS_PER_NODE
            ]
        memo[n] = combos
        return combos

    return visit(node_id)


def compute_tracks(
    graph: SkillGraphContext,
    target_id: str,
    employee_levels: dict[str, int] | None = None,
) -> list[Track]:
    """Compute all learning tracks to `target_id`. Each track's ancestors
    are sorted topologically so callers can render an ordered list.

    When employee levels are supplied, every prerequisite step is annotated
    as acquired, missing, or insufficient. The graph route remains
    deterministic; only its employee-specific progress metadata changes.
    """
    if not graph.known(target_id):
        return []
    levels = employee_levels or {}
    raw_tracks = _tracks_for(graph, target_id)
    tracks: list[Track] = []
    for ancestors in raw_tracks:
        ordered = sorted(ancestors, key=lambda k: graph.topo_index(k))
        track = Track(ancestors=frozenset(ancestors), ordered_steps=ordered)
        for step in ordered:
            required = required_level_for_track(graph, track, step, target_id)
            current = levels.get(step, 0)
            if current >= required:
                status = "acquired"
            elif current == 0:
                status = "missing"
            else:
                status = "insufficient"
            track.progress[step] = {
                "required_level": required,
                "current_level": current,
                "status": status,
            }
        tracks.append(track)
    return tracks


def required_level_for_track(
    graph: SkillGraphContext,
    track: Track,
    node_id: str,
    target_id: str,
) -> int:
    """Port of prototype.getRequiredForTrack: the highest required_level
    across all requires-edges OUT of `node_id` whose target is on the track
    (or is the target itself). Falls back to 1 if no edge applies."""
    max_req = 0
    for succ, required in graph.requires_successors(node_id):
        if succ == target_id or succ in track.ancestors:
            if required > max_req:
                max_req = required
    return max_req or 1


# ------------------------------------------------------------------
# Role plan engine
# ------------------------------------------------------------------

def _all_combinations(
    groups: dict[str, list[tuple[str, dict[str, int]]]],
) -> list[dict[str, str]]:
    """Cartesian product of all groups' options. Returns [{}] (one empty
    combination = mandatory-only plan) if there are no groups."""
    if not groups:
        return [{}]
    entries = list(groups.items())
    combos: list[dict[str, str]] = [{}]
    for group_key, options in entries:
        next_combos: list[dict[str, str]] = []
        for opt_label, _skills in options:
            for c in combos:
                merged = dict(c)
                merged[group_key] = opt_label
                next_combos.append(merged)
        combos = next_combos
    return combos


def _build_plan_for_requirements(
    graph: SkillGraphContext,
    requirements: list[tuple[str, int]],
    plan_label: str,
    stack_options: dict[str, str],
    levels: dict[str, int],
) -> RolePlan:
    """Compute a single plan for a flat list of (skill, required_level)
    requirements. Port of prototype.computePlanForRequirements."""
    unmet = [(s, lvl) for s, lvl in requirements if levels.get(s, 0) < lvl]
    unmet_targets = {s for s, _ in unmet}

    if not unmet:
        return RolePlan(
            label=plan_label,
            stack_option_keys=stack_options,
            requirements=requirements,
            unmet_targets=unmet_targets,
            missing=[],
            missing_count=0,
            unlock_score=0,
            per_requirement=[],
            ready=True,
        )

    per_req: list[PerRequirement] = []
    for skill_id, req_level in unmet:
        tracks = compute_tracks(graph, skill_id, levels)
        if not tracks:
            # Target has no prerequisites at all but the employee is below
            # the required level: the only "track" is the target itself.
            missing = (
                [skill_id] if levels.get(skill_id, 0) < req_level else []
            )
            per_req.append(PerRequirement(
                skill=skill_id, required_level=req_level,
                track=Track(frozenset(), []),
                missing=missing,
                missing_count=len(missing),
                unlock_score=graph.unlock_score(skill_id),
            ))
            continue

        # Pick the best track: fewest missing, then highest unlock score.
        # Matches the prototype's sort: (a.missingCount - b.missingCount) ||
        # (b.unlockScore - a.unlockScore).
        candidates: list[PerRequirement] = []
        for t in tracks:
            missing_set: set[str] = set()
            for step in t.ordered_steps:
                needed = required_level_for_track(graph, t, step, skill_id)
                if levels.get(step, 0) < needed:
                    missing_set.add(step)
            if levels.get(skill_id, 0) < req_level:
                missing_set.add(skill_id)
            missing_list = list(missing_set)
            unlock = sum(graph.unlock_score(s) for s in missing_list)
            candidates.append(PerRequirement(
                skill=skill_id, required_level=req_level,
                track=t,
                missing=missing_list,
                missing_count=len(missing_list),
                unlock_score=unlock,
            ))
        candidates.sort(key=lambda c: (c.missing_count, -c.unlock_score))
        per_req.append(candidates[0])

    # Union of all per-requirement missing skills, sorted topologically
    # so the employee can learn in order.
    all_missing: set[str] = set()
    for pr in per_req:
        all_missing.update(pr.missing)
    ordered_missing = sorted(all_missing, key=lambda s: graph.topo_index(s))
    total_unlock = sum(graph.unlock_score(s) for s in ordered_missing)

    return RolePlan(
        label=plan_label,
        stack_option_keys=stack_options,
        requirements=requirements,
        unmet_targets=unmet_targets,
        missing=ordered_missing,
        missing_count=len(ordered_missing),
        unlock_score=total_unlock,
        per_requirement=per_req,
        ready=False,
    )


def compute_role_plans(
    graph: SkillGraphContext,
    role: RoleView,
    levels: dict[str, int],
) -> list[RolePlan]:
    """Generate one RolePlan per alternative stack (or one mandatory-only
    plan if the role has no alternative groups).

    Port of prototype.computeRolePlans. Each plan includes the full
    prerequisite chain (not just direct requirements) for its stack, unioned
    across all unmet requirements.
    """
    mandatory = list(role.mandatory.items())

    if not role.alternative_groups:
        return [
            _build_plan_for_requirements(
                graph, mandatory, "Required Skills", {}, levels,
            )
        ]

    plans: list[RolePlan] = []
    for combo in _all_combinations(role.alternative_groups):
        all_reqs = list(mandatory)
        for group_label, option_label in combo.items():
            options = role.alternative_groups[group_label]
            for ol, skills in options:
                if ol == option_label:
                    for s, lvl in skills.items():
                        all_reqs.append((s, lvl))
                    break
        label = " + ".join(combo.values()) if combo else "Required Skills"
        plans.append(
            _build_plan_for_requirements(
                graph, all_reqs, label, dict(combo), levels,
            )
        )
    return plans


def sort_plans(
    plans: list[RolePlan],
    mode: str = "missing",
) -> list[RolePlan]:
    """Sort plans by one of three criteria. Port of the prototype's
    sortTracksForVisualization + planSortMode.

    - 'missing': fewest skills to learn first (tie-break: most unlocks)
    - 'unlock': most downstream unlocks first (tie-break: fewest to learn)
    - 'balanced': best unlocks-per-skill-to-learn ratio first
    """
    if mode == "unlock":
        return sorted(
            plans,
            key=lambda p: (-p.unlock_score, p.missing_count),
        )
    if mode == "balanced":
        def score(p: RolePlan) -> float:
            if p.missing_count == 0:
                return float("inf")
            return p.unlock_score / p.missing_count
        return sorted(plans, key=lambda p: -score(p))
    # default: 'missing'
    return sorted(
        plans,
        key=lambda p: (p.missing_count, -p.unlock_score),
    )
