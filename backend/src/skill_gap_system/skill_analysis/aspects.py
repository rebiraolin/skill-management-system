"""Aspect relationships: compositional sub-skills with weights.

A second edge type alongside ``requires`` / ``related``.

- ``requires`` = mandatory prerequisite (AND logic, cascade-enforced).
- ``aspect`` = compositional sub-skill. A parent skill WITH aspects has NO
  directly-assigned level; its level is DERIVED as the weighted average of
  its aspects' effective levels:

      derived(parent) = sum(weight_i * effective(aspect_i))   (weights sum to 1)

  Levels are floats on 0..5 (one decimal in the UI). Only leaf skills
  (no aspects) are assigned directly, via resume-parse AI, derivation,
  or self-assessment, exactly like all skills are handled today.

- Shared-aspect problem (e.g. "Error Handling" as an aspect of both Python
  and Go): a global average would leak Python experience into Go.
  Solution: CONTEXTUAL levels.

      employee_aspect_levels(employee_id, parent_skill_id, aspect_skill_id)

  stores "how good is this employee at <aspect> WHEN WORKING IN <parent>".
  When computing derived(parent), each leaf aspect resolves as:

      contextual(parent, aspect) if a row exists
      else global aspect level (migration fallback for pre-aspect data)

  Once a user edits via a parent's radar, that parent switches to
  contextual-only for the edited aspects, so Go stays 0 until its own
  aspects are set. Admins are ALSO encouraged to clone generic aspects
  into parent-specific skills (e.g. "Python Error Handling") instead of
  sharing one row across many parents, the API returns
  ``shared_with`` warnings to guide this.

- Aspects may themselves have aspects (nested). A mid-level aspect's
  effective level in a root-parent context is itself derived from ITS
  aspects (scoped to the same root parent, so Python's subtree stays
  isolated from Go's). Editing a mid-level aspect therefore drills down
  to its own aspects, the frontend handles this by pushing another
  detail view with the same root parent context.
"""
from __future__ import annotations

from dataclasses import dataclass


MAX_LEVEL = 5.0
WEIGHT_EPSILON = 1e-6


@dataclass(frozen=True)
class SkillAspect:
    """One weighted composition edge: parent is composed of aspect."""

    parent: str
    aspect: str
    weight: float = 1.0


def validate_aspect_weights(entries: list[SkillAspect]) -> None:
    """Validate one parent's aspect list (weights sum to 1, range, no self)."""
    if not entries:
        raise ValueError("a skill with aspects needs at least one aspect")
    seen: set[str] = set()
    total = 0.0
    for entry in entries:
        if entry.parent == entry.aspect:
            raise ValueError(f"skill '{entry.parent}' cannot be its own aspect")
        if entry.aspect in seen:
            raise ValueError(
                f"duplicate aspect '{entry.aspect}' for parent '{entry.parent}'"
            )
        seen.add(entry.aspect)
        w = float(entry.weight)
        if not (0.0 < w <= 1.0):
            raise ValueError(
                f"aspect weight for '{entry.aspect}' must be in (0, 1], got {entry.weight}"
            )
        total += w
    if abs(total - 1.0) > 1e-4:
        raise ValueError(
            f"aspect weights for '{entries[0].parent}' must sum to 1, got {total:.4f}. "
            "Normalize them (e.g. divide each by the total) before saving."
        )


def normalize_weights(weights: dict[str, float]) -> dict[str, float]:
    """Scale an aspect->weight map so it sums to 1. Raises on empty/zero."""
    total = sum(float(w) for w in weights.values())
    if not weights or total <= 0:
        raise ValueError("cannot normalize empty or zero-total aspect weights")
    return {k: float(v) / total for k, v in weights.items()}


def clamp_level(value: float | int | None) -> float:
    """Coerce any level-like value into the 0..5 float range."""
    try:
        number = float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(MAX_LEVEL, number))


def find_aspect_cycle(aspects: list[SkillAspect]) -> list[str] | None:
    """DFS cycle detection over aspect edges only. Returns cycle or None."""
    out: dict[str, list[str]] = {}
    for entry in aspects:
        out.setdefault(entry.parent, []).append(entry.aspect)
        out.setdefault(entry.aspect, [])
    white, gray, black = 0, 1, 2
    color = {k: white for k in out}
    stack: list[str] = []

    def visit(node: str) -> list[str] | None:
        color[node] = gray
        stack.append(node)
        for nxt in out.get(node, []):
            if color.get(nxt, white) == gray:
                return stack[stack.index(nxt):] + [nxt]
            if color.get(nxt, white) == white:
                found = visit(nxt)
                if found is not None:
                    return found
        stack.pop()
        color[node] = black
        return None

    for key in out:
        if color[key] == white:
            found = visit(key)
            if found is not None:
                return found
    return None


def effective_aspect_level(
    aspect: str,
    root_parent: str | None,
    global_levels: dict[str, float],
    contextual_levels: dict[tuple[str, str], float],
    aspects_by_parent: dict[str, list[SkillAspect]],
    visited: set[str] | None = None,
) -> float:
    """Effective level of one aspect inside a root-parent context.

    - Leaf aspect (no sub-aspects): contextual(root_parent, aspect) if a
      row exists, else the global level (migration fallback), else 0.
      With no root_parent (standalone view), the global level.
    - Mid-level aspect (has its own aspects): recursively derived from
      ITS aspects scoped to the SAME root parent, so Python's subtree
      never leaks into Go's.
    """
    visited = visited or set()
    if aspect in visited:
        return 0.0  # defensive: aspect cycles are rejected at write time
    visited = visited | {aspect}

    sub = aspects_by_parent.get(aspect)
    if sub:
        total = 0.0
        for entry in sub:
            total += float(entry.weight) * effective_aspect_level(
                entry.aspect, root_parent, global_levels,
                contextual_levels, aspects_by_parent, visited,
            )
        return clamp_level(total)

    if root_parent is None:
        return clamp_level(global_levels.get(aspect, 0.0))
    key = (root_parent, aspect)
    if key in contextual_levels:
        return clamp_level(contextual_levels[key])
    # Migration fallback: pre-aspect data only has global levels.
    return clamp_level(global_levels.get(aspect, 0.0))


def compute_derived_levels(
    global_levels: dict[str, float],
    contextual_levels: dict[tuple[str, str], float],
    aspects_by_parent: dict[str, list[SkillAspect]],
) -> dict[str, float]:
    """Derived (float 0..5) level for every skill that HAS aspects.

    Leaf skills are NOT included, callers merge ``{**global, **derived}``
    for display, with derived winning for parents.

    Parents deriving to 0 are OMITTED (absent = 0, matching the
    employee_skills convention), so a fresh employee shows no skills.
    """
    derived: dict[str, float] = {}
    for parent, entries in aspects_by_parent.items():
        total = 0.0
        for entry in entries:
            total += float(entry.weight) * effective_aspect_level(
                entry.aspect, parent, global_levels,
                contextual_levels, aspects_by_parent, set(),
            )
        level = clamp_level(total)
        if level > 0:
            derived[parent] = level
    return derived


def merge_effective_levels(
    global_levels: dict[str, float],
    contextual_levels: dict[tuple[str, str], float],
    aspects_by_parent: dict[str, list[SkillAspect]],
) -> dict[str, float]:
    """Display-ready map: global leaf levels overlaid with derived parents."""
    merged = {k: clamp_level(v) for k, v in global_levels.items()}
    merged.update(compute_derived_levels(global_levels, contextual_levels, aspects_by_parent))
    return merged


def shared_aspect_warnings(
    aspects_by_parent: dict[str, list[SkillAspect]],
) -> dict[str, list[str]]:
    """aspect -> sorted parent list, for aspects used by more than one parent.

    The frontend shows this as "shared with Python, Go, consider cloning
    into parent-specific skills to avoid cross-contamination".
    """
    parents_by_aspect: dict[str, set[str]] = {}
    for parent, entries in aspects_by_parent.items():
        for entry in entries:
            parents_by_aspect.setdefault(entry.aspect, set()).add(parent)
    return {
        aspect: sorted(parents)
        for aspect, parents in parents_by_aspect.items()
        if len(parents) > 1
    }
