"""The current skill graph, as seen by the analysis pipeline.

The platform spec is explicit: the LLM maps document content onto EXISTING
graph skills and never invents new ones - anything it can't map is reported
as unmatched. This class is the in-memory view of that graph.

Originally this held keys only (no edges) because the normalizer/leveler
didn't need prerequisite information. The prototype's app.js proved that
almost every other feature - cascade enforcement, learning paths, readiness,
L&D analytics - depends on the full graph structure. So this module now
owns all read-only graph operations the rest of the backend needs.

Only 'requires' edges participate in cycle detection, topological sort,
tier computation, and unlock logic. 'related' edges are informational and
never block unlock or form cycles - matching the prototype exactly.

Callers construct it from whatever source they have (seed file, DB query).
When Supabase wiring lands, an api/ dependency will load active skills and
their edges from the `skills` / `skill_links` tables and hand this to the
pipeline.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

from skill_gap_system.skill_analysis.aspects import (
    SkillAspect,
    find_aspect_cycle,
    validate_aspect_weights,
)

MAX_LEVEL = 5
DEFAULT_REQUIRED_LEVEL = 1


@dataclass(frozen=True)
class SkillLink:
    source: str
    target: str
    kind: str  # 'requires' or 'related'
    required_level: int = DEFAULT_REQUIRED_LEVEL


class SkillGraphError(ValueError):
    """Raised when the graph itself is malformed (cycles, dangling refs...)."""


@dataclass
class SkillGraphContext:
    """In-memory skill graph with nodes + edges and all derived structure.

    All read-only graph operations the rest of the backend needs (cycle
    detection, topological sort, tier/unlock-score, descendants/ancestors,
    readiness checks) live here so cascade.py, learning_paths.py, the gap
    analyzer, and the L&D analytics endpoints share ONE source of truth.

    Treated as effectively immutable after construction - callers build a
    new context to "edit" rather than mutating this one. The derived fields
    (adjacency maps, topo order, tiers, etc.) are computed once in
    __post_init__ and never change.
    """

    keys: frozenset[str]
    label_by_key: dict[str, str] = field(default_factory=dict)
    category_by_key: dict[str, str | None] = field(default_factory=dict)
    links: tuple[SkillLink, ...] = ()
    aspects: tuple[SkillAspect, ...] = ()

    # Derived structures (built in __post_init__). Private - callers use
    # the public query methods below.
    _requires_out: dict[str, list[str]] = field(default_factory=dict, repr=False)
    _requires_in: dict[str, list[str]] = field(default_factory=dict, repr=False)
    _link_required_level: dict[tuple[str, str], int] = field(default_factory=dict, repr=False)
    _aspects_by_parent: dict[str, list[SkillAspect]] = field(default_factory=dict, repr=False)
    _aspect_parents: dict[str, list[str]] = field(default_factory=dict, repr=False)
    _topo_order: tuple[str, ...] = field(default=(), repr=False)
    _topo_index: dict[str, int] = field(default_factory=dict, repr=False)
    _tier: dict[str, int] = field(default_factory=dict, repr=False)
    _max_tier: int = field(default=0, repr=False)
    _descendants: dict[str, frozenset[str]] = field(default_factory=dict, repr=False)
    _ancestors: dict[str, frozenset[str]] = field(default_factory=dict, repr=False)
    _unlock_score: dict[str, int] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        if not self.keys:
            raise ValueError("SkillGraphContext requires at least one skill key")

        # Initialize adjacency for every node so callers don't guard against
        # missing keys.
        requires_out: dict[str, list[str]] = {k: [] for k in self.keys}
        requires_in: dict[str, list[str]] = {k: [] for k in self.keys}
        link_required_level: dict[tuple[str, str], int] = {}

        for link in self.links:
            if link.source not in self.keys:
                raise SkillGraphError(
                    f"link source '{link.source}' is not a known skill"
                )
            if link.target not in self.keys:
                raise SkillGraphError(
                    f"link target '{link.target}' is not a known skill"
                )
            if link.source == link.target:
                raise SkillGraphError(
                    f"self-link on '{link.source}' is not allowed"
                )
            if link.kind not in ("requires", "related"):
                raise SkillGraphError(
                    f"link {link.source}->{link.target} has unknown kind "
                    f"'{link.kind}'"
                )
            if not (1 <= link.required_level <= MAX_LEVEL):
                raise SkillGraphError(
                    f"link {link.source}->{link.target} required_level must "
                    f"be 1..5, got {link.required_level}"
                )
            if link.kind == "requires":
                requires_out[link.source].append(link.target)
                requires_in[link.target].append(link.source)
                link_required_level[(link.source, link.target)] = link.required_level

        # --- Aspect validation (composition edges, separate from requires) ---
        aspects_by_parent: dict[str, list[SkillAspect]] = {}
        aspect_parents: dict[str, list[str]] = {}
        for entry in self.aspects:
            if entry.parent not in self.keys:
                raise SkillGraphError(
                    f"aspect parent '{entry.parent}' is not a known skill"
                )
            if entry.aspect not in self.keys:
                raise SkillGraphError(
                    f"aspect '{entry.aspect}' is not a known skill"
                )
            aspects_by_parent.setdefault(entry.parent, []).append(entry)
            aspect_parents.setdefault(entry.aspect, []).append(entry.parent)
        for parent, entries in aspects_by_parent.items():
            try:
                validate_aspect_weights(list(entries))
            except ValueError as exc:
                raise SkillGraphError(str(exc)) from exc
        aspect_cycle = find_aspect_cycle(list(self.aspects))
        if aspect_cycle is not None:
            labels = " -> ".join(self.label_by_key.get(k, k) for k in aspect_cycle)
            raise SkillGraphError(
                f"Cycle detected in 'aspect' edges: {labels}"
            )

        # --- Cycle detection (requires edges only) ---
        # Same DFS coloring approach as the prototype's findCycle(). A cycle
        # would make topological sort silently drop nodes, so we check first.
        cycle = self._find_cycle(requires_out)
        if cycle is not None:
            labels = " -> ".join(self.label_by_key.get(k, k) for k in cycle)
            raise SkillGraphError(
                f"Cycle detected in 'requires' edges: {labels}"
            )

        # --- Topological sort (Kahn's algorithm) ---
        # Matches the prototype: roots (no requires-predecessors) come first,
        # then nodes whose predecessors have all been emitted.
        indegree: dict[str, int] = {k: len(requires_in[k]) for k in self.keys}
        queue = deque(sorted(k for k in self.keys if indegree[k] == 0))
        topo: list[str] = []
        while queue:
            n = queue.popleft()
            topo.append(n)
            for nxt in requires_out.get(n, []):
                indegree[nxt] -= 1
                if indegree[nxt] == 0:
                    queue.append(nxt)
        if len(topo) != len(self.keys):
            raise SkillGraphError(
                "Topological sort incomplete (graph has a cycle)"
            )
        topo_tuple = tuple(topo)
        topo_index = {k: i for i, k in enumerate(topo)}

        # --- Tier computation ---
        # tier[node] = 0 for roots, else max(tier of requires-predecessors) + 1.
        # Drives the left-to-right column layout in the graph view.
        tier: dict[str, int] = {}
        for k in topo:
            preds = requires_in.get(k, [])
            tier[k] = max((tier[p] for p in preds), default=0) + (1 if preds else 0)
        max_tier = max(tier.values(), default=0)

        # --- Descendants / ancestors / unlock scores ---
        # descendants[node] = all skills that eventually REQUIRE this node
        # (transitively). unlock_score = len(descendants). Cached because
        # L&D analytics calls unlock_score once per node.
        descendants: dict[str, frozenset[str]] = {}
        unlock_score: dict[str, int] = {}
        for k in self.keys:
            seen: set[str] = set()
            dq: deque[str] = deque(requires_out.get(k, []))
            while dq:
                n = dq.popleft()
                if n in seen:
                    continue
                seen.add(n)
                dq.extend(requires_out.get(n, []))
            descendants[k] = frozenset(seen)
            unlock_score[k] = len(seen)

        ancestors: dict[str, frozenset[str]] = {}
        for k in self.keys:
            seen2: set[str] = set()
            dq2: deque[str] = deque(requires_in.get(k, []))
            while dq2:
                n = dq2.popleft()
                if n in seen2:
                    continue
                seen2.add(n)
                dq2.extend(requires_in.get(n, []))
            ancestors[k] = frozenset(seen2)

        # Assign all derived fields at once.
        self._requires_out = requires_out
        self._requires_in = requires_in
        self._link_required_level = link_required_level
        self._aspects_by_parent = aspects_by_parent
        self._aspect_parents = aspect_parents
        self._topo_order = topo_tuple
        self._topo_index = topo_index
        self._tier = tier
        self._max_tier = max_tier
        self._descendants = descendants
        self._ancestors = ancestors
        self._unlock_score = unlock_score

    # ------------------------------------------------------------------
    # Construction helpers
    # ------------------------------------------------------------------

    @classmethod
    def from_pairs(cls, pairs) -> "SkillGraphContext":
        """Build from an iterable of (key, label) with NO edges. Used by the
        LLM normalization prompt, which only needs keys and labels."""
        label_by_key = {key: (label or key) for key, label in dict(pairs).items()}
        return cls(
            keys=frozenset(label_by_key),
            label_by_key=label_by_key,
        )

    @classmethod
    def from_records(
        cls,
        nodes: list[dict],
        links: list[dict] | None = None,
        aspects: list[dict] | None = None,
    ) -> "SkillGraphContext":
        """Build from raw record dicts (matches what a DB query or seed
        JSON produces).

        Node shape:  {key, label, category?}
        Link shape:  {source, target, kind?, required_level?}
        Aspect shape: {parent, aspect, weight}
        """
        label_by_key: dict[str, str] = {}
        category_by_key: dict[str, str | None] = {}
        for n in nodes:
            key = str(n["key"]).strip()
            if not key:
                raise SkillGraphError("node missing 'key'")
            if key in label_by_key:
                raise SkillGraphError(f"duplicate skill key '{key}'")
            label_by_key[key] = str(n.get("label") or key)
            category_by_key[key] = n.get("category")

        edges: list[SkillLink] = []
        for raw in (links or []):
            source = str(raw["source"]).strip()
            target = str(raw["target"]).strip()
            kind = str(raw.get("kind") or "requires").strip()
            if kind == "requires-or":
                kind = "related"  # legacy alias from the prototype
            level_raw = raw.get(
                "required_level", raw.get("level", DEFAULT_REQUIRED_LEVEL)
            )
            try:
                level = int(level_raw)
            except (TypeError, ValueError) as e:
                raise SkillGraphError(
                    f"link {source}->{target} required_level must be int, "
                    f"got {level_raw!r}"
                ) from e
            edges.append(
                SkillLink(source=source, target=target, kind=kind, required_level=level)
            )

        aspect_entries: list[SkillAspect] = []
        for raw in (aspects or []):
            parent = str(raw.get("parent") or raw.get("parent_skill_key") or "").strip()
            aspect = str(raw.get("aspect") or raw.get("aspect_skill_key") or "").strip()
            if not parent or not aspect:
                raise SkillGraphError("aspect entry needs 'parent' and 'aspect'")
            try:
                weight = float(raw.get("weight", 1.0))
            except (TypeError, ValueError) as e:
                raise SkillGraphError(
                    f"aspect {parent}->{aspect} weight must be numeric, "
                    f"got {raw.get('weight')!r}"
                ) from e
            aspect_entries.append(
                SkillAspect(parent=parent, aspect=aspect, weight=weight)
            )

        return cls(
            keys=frozenset(label_by_key),
            label_by_key=label_by_key,
            category_by_key=category_by_key,
            links=tuple(edges),
            aspects=tuple(aspect_entries),
        )

    # ------------------------------------------------------------------
    # Basic lookups
    # ------------------------------------------------------------------

    def known(self, key: str) -> bool:
        return key in self.keys

    def label(self, key: str) -> str:
        return self.label_by_key.get(key, key)

    def render_for_prompt(self) -> str:
        """Compact one-line-per-skill listing for inclusion in LLM prompts."""
        return "\n".join(
            f"- {key} | {self.label_by_key[key]}"
            for key in sorted(self.label_by_key)
        )

    def link_required_level(self, source: str, target: str) -> int:
        """Required level for the source->target edge. Returns the default
        (1) for unknown edges so callers can stay simple."""
        return self._link_required_level.get((source, target), DEFAULT_REQUIRED_LEVEL)

    # ------------------------------------------------------------------
    # Edge queries (public, cascade.py and learning_paths.py use these)
    # ------------------------------------------------------------------

    def requires_predecessors(self, key: str) -> list[tuple[str, int]]:
        """Direct 'requires' predecessors of `key` as (source_key,
        required_level). These are the skills whose levels must be met
        before `key` is considered unlocked."""
        return [
            (src, self._link_required_level[(src, key)])
            for src in self._requires_in.get(key, [])
        ]

    def requires_successors(self, key: str) -> list[tuple[str, int]]:
        """Direct 'requires' successors of `key` as (target_key,
        required_level). These are the skills that depend on `key`."""
        return [
            (tgt, self._link_required_level[(key, tgt)])
            for tgt in self._requires_out.get(key, [])
        ]

    # ------------------------------------------------------------------
    # Aspect queries (composition, orthogonal to requires cascade)
    # ------------------------------------------------------------------

    def has_aspects(self, key: str) -> bool:
        """True when `key` is composed of aspect sub-skills (derived level)."""
        return bool(self._aspects_by_parent.get(key))

    def aspects_of(self, key: str) -> list[SkillAspect]:
        """Weighted aspect entries for `key` (empty when it has none)."""
        return list(self._aspects_by_parent.get(key, []))

    def aspect_parents_of(self, key: str) -> list[str]:
        """Every parent skill that lists `key` as one of its aspects."""
        return list(self._aspect_parents.get(key, []))

    def is_derived(self, key: str) -> bool:
        """Alias for has_aspects, its level is computed, never set directly."""
        return self.has_aspects(key)

    def transitive_aspects(self, key: str) -> set[str]:
        """Every aspect under `key`, direct or nested (leaves and mid-level)."""
        found: set[str] = set()
        stack = [e.aspect for e in self.aspects_of(key)]
        while stack:
            node = stack.pop()
            if node == key or node in found:
                continue
            found.add(node)
            stack.extend(e.aspect for e in self.aspects_of(node))
        return found

    def transitive_leaf_aspects(self, key: str) -> set[str]:
        """Every LEAF aspect under `key` (direct or nested deeper).

        Contextual levels are scoped to the root parent, so a nested leaf
        like ``tdd`` under ``ci-cd -> automated-testing -> tdd`` is set as
        ``(ci-cd, tdd)``. Mid-level aspects are excluded: their level is
        derived from their own sub-aspects and cannot be stored.
        """
        leaves: set[str] = set()
        stack = [e.aspect for e in self.aspects_of(key)]
        seen = {key}
        while stack:
            node = stack.pop()
            if node in seen:
                continue
            seen.add(node)
            sub = self.aspects_of(node)
            if sub:
                stack.extend(e.aspect for e in sub)
            else:
                leaves.add(node)
        return leaves

    # ------------------------------------------------------------------
    # Graph structure queries
    # ------------------------------------------------------------------

    def topo_order(self) -> tuple[str, ...]:
        return self._topo_order

    def topo_index(self, key: str) -> int:
        return self._topo_index.get(key, 0)

    def tier(self, key: str) -> int:
        return self._tier.get(key, 0)

    @property
    def max_tier(self) -> int:
        return self._max_tier

    def descendants(self, key: str) -> frozenset[str]:
        """All skills that eventually REQUIRE `key` (transitively). Used by
        the unlock-score and L&D 'high-leverage bottleneck' metric."""
        return self._descendants.get(key, frozenset())

    def ancestors(self, key: str) -> frozenset[str]:
        """All skills that `key` eventually REQUIRES (transitively). Used
        by the learning-path engine to walk back to root skills."""
        return self._ancestors.get(key, frozenset())

    def unlock_score(self, key: str) -> int:
        """How many downstream skills learning `key` would unlock."""
        return self._unlock_score.get(key, 0)

    # ------------------------------------------------------------------
    # Readiness
    # ------------------------------------------------------------------

    def is_unlocked(self, key: str, levels: dict[str, int]) -> bool:
        """A skill is unlocked when every 'requires' predecessor is held at
        >= its required_level. A skill with no requires-predecessors is always
        unlocked (matches the prototype)."""
        for src, required in self.requires_predecessors(key):
            if levels.get(src, 0) < required:
                return False
        return True

    def readiness(
        self, key: str, levels: dict[str, int]
    ) -> tuple[str, int, int]:
        """Returns (status, acquired, total) for `key` against the given
        employee's `levels` dict.

        status is one of:
          - 'unlocked'         all requires-predecessors met (or none exist)
          - 'partially-ready'  some but not all met
          - 'locked'           no requires-predecessor met
        """
        preds = self.requires_predecessors(key)
        if not preds:
            return ("unlocked", 0, 0)
        acquired = sum(
            1 for src, required in preds if levels.get(src, 0) >= required
        )
        total = len(preds)
        if acquired == total:
            status = "unlocked"
        elif acquired > 0:
            status = "partially-ready"
        else:
            status = "locked"
        return (status, acquired, total)

    # ------------------------------------------------------------------
    # Serialization (for API responses / frontend consumption)
    # ------------------------------------------------------------------

    def to_dict(self) -> dict:
        """Serialize the graph to the prototype's SKILL_DATA shape so the
        React frontend can consume it directly. Includes derived fields
        (tiers, unlock scores) the frontend needs for layout."""
        return {
            "nodes": [
                {
                    "id": k,
                    "label": self.label_by_key.get(k, k),
                    "category": self.category_by_key.get(k),
                    "tier": self._tier.get(k, 0),
                    "unlockScore": self._unlock_score.get(k, 0),
                    "hasAspects": self.has_aspects(k),
                }
                for k in sorted(self.label_by_key)
            ],
            "links": [
                {
                    "source": l.source,
                    "target": l.target,
                    "kind": l.kind,
                    "required_level": l.required_level,
                }
                for l in self.links
            ],
            "aspects": [
                {
                    "parent": a.parent,
                    "aspect": a.aspect,
                    "weight": a.weight,
                }
                for a in self.aspects
            ],
            "max_level": MAX_LEVEL,
            "max_tier": self._max_tier,
        }

    # ------------------------------------------------------------------
    # Internal: cycle detection
    # ------------------------------------------------------------------

    @staticmethod
    def _find_cycle(
        requires_out: dict[str, list[str]],
    ) -> list[str] | None:
        """DFS-based cycle detection on 'requires' edges only. Returns the
        first cycle found (as a list of keys) or None. Uses the standard
        WHITE/GRAY/BLACK coloring approach."""
        WHITE, GRAY, BLACK = 0, 1, 2
        color: dict[str, int] = {k: WHITE for k in requires_out}
        stack: list[str] = []

        def visit(node: str) -> list[str] | None:
            color[node] = GRAY
            stack.append(node)
            for nxt in requires_out.get(node, []):
                if color.get(nxt, WHITE) == GRAY:
                    return stack[stack.index(nxt):] + [nxt]
                if color.get(nxt, WHITE) == WHITE:
                    found = visit(nxt)
                    if found is not None:
                        return found
            stack.pop()
            color[node] = BLACK
            return None

        for k in requires_out:
            if color[k] == WHITE:
                found = visit(k)
                if found is not None:
                    return found
        return None