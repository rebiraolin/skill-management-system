"""Cascade enforcement (port of the prototype's cascadeUp / cascadeDown).

Policy (per the platform spec):
- Setting a skill to level N: walk up the requires-predecessors and bump any
  that are below the level the edge demands. Repeat transitively.
- Removing a skill (or lowering it below an edge's required level): walk
  down the requires-successors and drop any that no longer have their
  prerequisites met.

This module is deliberately deterministic and DB-free: given the current
employee levels (a flat dict skill_key -> level) and a desired change, it
returns the *complete* resulting level map plus a list of explicit changes
with human-readable reasons. The API layer writes that diff to the database
in one transaction (delete rows at level 0, upsert the rest).

Source tracking is the caller's responsibility: anything in the changes list
that wasn't the originally-requested skill gets source='cascade' in the
persistence layer; the originally-requested skill keeps whatever source the
caller asked for (typically 'self_assessed').
"""
from __future__ import annotations

from dataclasses import dataclass, field

from skill_gap_system.skill_analysis.skill_graph import SkillGraphContext


@dataclass
class CascadeChange:
    """One skill whose level changes as a result of the cascade."""
    skill: str
    new_level: float      # 0 means "delete the row"
    old_level: float
    is_direct: bool         # True for the skill the user explicitly set
    reason: str             # human-readable, for activity_log


@dataclass
class CascadeResult:
    """Full outcome of applying one user-initiated level change."""
    changes: list[CascadeChange] = field(default_factory=list)
    final_levels: dict[str, float] = field(default_factory=dict)

    def by_skill(self) -> dict[str, CascadeChange]:
        return {c.skill: c for c in self.changes}


def _coerce_level(value) -> float:
    """Accept ints (legacy) and floats (aspect-derived); clamp to 0..5."""
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Skill levels must be numbers from 0 to 5, got {value!r}") from exc
    if not (0 <= number <= 5):
        raise ValueError(f"level must be 0..5, got {value}")
    # Round to 2 decimals so float noise never reaches the DB.
    return round(number, 2)


def apply_cascade(
    graph: SkillGraphContext,
    current_levels: dict[str, float],
    skill: str,
    new_level: float,
) -> CascadeResult:
    """Return the new level map + per-skill change list when `skill` is
    set to `new_level`.

    Does NOT mutate `current_levels`; returns a fresh `final_levels` dict.
    Levels that drop to 0 are removed from the dict (the persistence layer
    writes that as a row deletion, since the DB stores only 1-5).

    Raises ValueError if `skill` is not in the graph or `new_level` is out
    of range.
    """
    if not graph.known(skill):
        raise ValueError(f"unknown skill '{skill}'")
    if graph.has_aspects(skill):
        raise ValueError(
            f"'{graph.label(skill)}' has aspects, its level is derived from "
            "its aspects (weighted average) and cannot be set directly. "
            "Set the aspect levels instead."
        )
    new_level = _coerce_level(new_level)

    levels = {k: _coerce_level(v) for k, v in current_levels.items()}
    old_level = levels.get(skill, 0)
    changes: list[CascadeChange] = []

    if new_level <= 0:
        # Removing the skill: delete it and cascade down to dependents.
        if old_level > 0:
            levels.pop(skill, None)
            changes.append(CascadeChange(
                skill=skill, new_level=0, old_level=old_level,
                is_direct=True,
                reason="user removed skill",
            ))
        _cascade_down(graph, levels, skill, changes)
    else:
        # Setting to a positive level: record the change, then cascade
        # down if we lowered it, and always cascade up to ensure
        # prerequisites are met.
        if new_level != old_level:
            levels[skill] = new_level
            changes.append(CascadeChange(
                skill=skill, new_level=new_level, old_level=old_level,
                is_direct=True,
                reason="user set skill level",
            ))
        if new_level < old_level:
            _cascade_down(graph, levels, skill, changes)
        _cascade_up(graph, levels, skill, changes)

    return CascadeResult(changes=changes, final_levels=levels)


def enforce_cascade_for_levels(
    graph: SkillGraphContext,
    levels: dict[str, float],
) -> tuple[dict[str, float], list[CascadeChange]]:
    """Applies cascade enforcement to a whole set of levels.
    Fills in missing prerequisites by bumping them to the required level.
    Does NOT delete skills (unlike lowering a skill via apply_cascade).
    
    Returns the final levels dict and a list of cascade changes.
    """
    final_levels = {k: _coerce_level(v) for k, v in levels.items()}
    all_changes: list[CascadeChange] = []
    
    # Process in topological order so prerequisites are evaluated before dependents
    for skill in graph.topo_order():
        if skill in final_levels and final_levels[skill] > 0:
            # A derived parent carries a level, but it is COMPUTED from its
            # aspects, so apply_cascade (correctly) refuses to set it. Keep
            # the level as-is - it stays a valid prerequisite target - and
            # never route it through the direct-set path.
            if graph.has_aspects(skill):
                continue
            # Re-applying the same level triggers cascade_up to fill missing prereqs
            # without accidentally deleting skills via cascade_down
            result = apply_cascade(graph, final_levels, skill, final_levels[skill])
            final_levels = result.final_levels
            
            # Collect cascaded changes
            for c in result.changes:
                if not c.is_direct and c.skill not in [x.skill for x in all_changes]:
                    all_changes.append(c)
                    
    return final_levels, all_changes


def _cascade_up(
    graph: SkillGraphContext,
    levels: dict[str, int],
    node: str,
    changes: list[CascadeChange],
) -> None:
    """If `node` is now at a level that doesn't satisfy one of its
    requires-predecessors' edges, bump the predecessor up to the required
    level and recurse. Port of prototype.cascadeUp."""
    for pred, required in graph.requires_predecessors(node):
        current = levels.get(pred, 0)
        if current < required:
            old = current
            levels[pred] = required
            # Fresh lookup on every iteration: the recursion below can append
            # changes for skills this same loop visits later, so a map built
            # up front would go stale and record a duplicate change (which
            # breaks the single upsert with 'ON CONFLICT ... affected row a
            # second time').
            existing = next((c for c in changes if c.skill == pred), None)
            if existing is not None:
                # Already had a change recorded for this skill (e.g. it's
                # the direct skill). Update it only if we're raising the
                # level (cascade-up never lowers).
                if required > existing.new_level:
                    existing.new_level = required
            else:
                changes.append(CascadeChange(
                    skill=pred, new_level=required, old_level=old,
                    is_direct=False,
                    reason=(
                        f"auto-bumped as prerequisite of '{node}' "
                        f"(requires level {required})"
                    ),
                ))
            _cascade_up(graph, levels, pred, changes)


def _cascade_down(
    graph: SkillGraphContext,
    levels: dict[str, int],
    node: str,
    changes: list[CascadeChange],
) -> None:
    """Drop every requires-successor of `node` whose required_level for the
    node->successor edge is no longer met. Recurse on each dropped successor.
    """
    node_level = levels.get(node, 0)

    for succ, required in graph.requires_successors(node):
        succ_level = levels.get(succ, 0)
        if succ_level == 0:
            continue  # already removed, nothing to cascade
        if node_level < required:
            # The successor no longer has this prerequisite satisfied â€”
            # drop it and recurse.
            levels.pop(succ, None)
            # Fresh lookup (see _cascade_up): recursion can append changes
            # for skills this loop later visits.
            existing = next((c for c in changes if c.skill == succ), None)
            if existing is not None:
                existing.new_level = 0
                existing.reason = (
                    f"removed because prerequisite '{node}' fell below "
                    f"required level {required}"
                )
            else:
                changes.append(CascadeChange(
                    skill=succ, new_level=0, old_level=succ_level,
                    is_direct=False,
                    reason=(
                        f"removed because prerequisite '{node}' fell below "
                        f"required level {required}"
                    ),
                ))
            _cascade_down(graph, levels, succ, changes)

def apply_batch_cascade(graph, current_levels, edits):
    """Apply a draft in prerequisite order; reject contradictory explicit levels.

    Existing single-skill cascade rules are unchanged. No persistence occurs here.
    """
    unknown = set(edits) - graph.keys
    if unknown:
        raise ValueError("Unknown skills: " + ", ".join(sorted(unknown)))
    derived = [s for s in edits if graph.has_aspects(s)]
    if derived:
        names = ", ".join(graph.label(s) for s in sorted(derived))
        raise ValueError(
            "These skills have aspects so their levels are derived and cannot "
            f"be set directly: {names}. Set their aspect levels instead."
        )
    try:
        coerced = {skill: _coerce_level(level) for skill, level in edits.items()}
    except ValueError as exc:
        raise ValueError("Skill levels must be numbers from 0 to 5") from exc
    final = {k: _coerce_level(v) for k, v in current_levels.items()}
    for skill in graph.topo_order():
        if skill in coerced:
            final = apply_cascade(graph, final, skill, coerced[skill]).final_levels
    conflicts = [skill for skill, level in coerced.items() if final.get(skill, 0) != level]
    if conflicts:
        names = ", ".join(graph.label_by_key[skill] for skill in sorted(conflicts))
        raise ValueError(
            "These draft levels conflict with prerequisites of another edited skill: "
            + names + ". Adjust the draft before saving; no changes were saved."
        )
    changes = [CascadeChange(
        skill=skill, old_level=current_levels.get(skill, 0), new_level=final.get(skill, 0),
        is_direct=skill in edits,
        reason="employee saved draft" if skill in edits else "prerequisite adjustment from saved draft",
    ) for skill in sorted(set(current_levels) | set(final))
      if current_levels.get(skill, 0) != final.get(skill, 0)]
    return CascadeResult(changes=changes, final_levels=final)
