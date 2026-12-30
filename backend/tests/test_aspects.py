import unittest
import unittest.mock

from skill_gap_system.skill_analysis.aspects import (
    SkillAspect,
    compute_derived_levels,
    effective_aspect_level,
    merge_effective_levels,
    normalize_weights,
    shared_aspect_warnings,
)
from skill_gap_system.skill_analysis.cascade import (
    apply_cascade,
    enforce_cascade_for_levels,
)
from skill_gap_system.skill_analysis.skill_graph import SkillGraphContext


def python_graph():
    return SkillGraphContext.from_records(
        [{"key": k, "label": k} for k in ("python", "oop", "err", "go")],
        [],
        [
            {"parent": "python", "aspect": "oop", "weight": 0.6},
            {"parent": "python", "aspect": "err", "weight": 0.4},
            {"parent": "go", "aspect": "err", "weight": 1.0},
        ],
    )


class AspectDerivationTests(unittest.TestCase):
    def test_weighted_average(self):
        graph = python_graph()
        grouped = {"python": list(graph.aspects_of("python"))}
        derived = compute_derived_levels({"oop": 3, "err": 5}, {}, grouped)
        self.assertAlmostEqual(derived["python"], 3.8)

    def test_contextual_isolation(self):
        # Error Handling 5 scoped to Python must not leak into Go.
        graph = python_graph()
        grouped = {
            "python": list(graph.aspects_of("python")),
            "go": list(graph.aspects_of("go")),
        }
        merged = merge_effective_levels(
            {"oop": 3, "err": 0}, {("python", "err"): 5}, grouped
        )
        self.assertAlmostEqual(merged["python"], 3.8)  # 3*.6 + 5*.4
        self.assertEqual(merged.get("go", 0), 0)

    def test_contextual_fallback_to_global(self):
        level = effective_aspect_level("err", "python", {"err": 4}, {}, {})
        self.assertEqual(level, 4)

    def test_nested_aspects_recurse(self):
        graph = SkillGraphContext.from_records(
            [{"key": k} for k in ("python", "oop", "classes")],
            [],
            [
                {"parent": "python", "aspect": "oop", "weight": 1.0},
                {"parent": "oop", "aspect": "classes", "weight": 1.0},
            ],
        )
        grouped = {
            "python": list(graph.aspects_of("python")),
            "oop": list(graph.aspects_of("oop")),
        }
        derived = compute_derived_levels({}, {("python", "classes"): 4}, grouped)
        self.assertNotIn("oop", derived)  # scoped to oop, not python (and omitted at 0)
        self.assertAlmostEqual(derived["python"], 4)

    def test_zero_derivations_are_omitted(self):
        # Absent = 0: a fresh employee must show no skills, not L0 rows.
        self.assertEqual(compute_derived_levels({}, {}, {"python": [
            SkillAspect("python", "oop", 0.6), SkillAspect("python", "err", 0.4),
        ]}), {})
        merged = merge_effective_levels({}, {}, {"python": [
            SkillAspect("python", "oop", 1.0),
        ]})
        self.assertNotIn("python", merged)

    def test_derived_cannot_be_set_directly(self):
        with self.assertRaisesRegex(ValueError, "derived"):
            apply_cascade(python_graph(), {}, "python", 3)

    def test_batch_cascade_keeps_derived_parent_level(self):
        # The pipelines (JD/resume) run a whole-map cascade, where a level on
        # a derived parent is legal input - a role requirement or a parsed
        # level used to crash the JD parse with the direct-set ValueError.
        levels, _changes = enforce_cascade_for_levels(
            python_graph(), {"python": 3, "go": 2}
        )
        self.assertEqual(levels["python"], 3)
        self.assertEqual(levels["go"], 2)

    def test_shared_warnings(self):
        grouped = {
            "python": [SkillAspect("python", "err", 0.4)],
            "go": [SkillAspect("go", "err", 1.0)],
        }
        self.assertEqual(shared_aspect_warnings(grouped), {"err": ["go", "python"]})

    def test_normalize(self):
        self.assertEqual(
            normalize_weights({"a": 2, "b": 2}), {"a": 0.5, "b": 0.5}
        )

    def test_transitive_helpers(self):
        graph = SkillGraphContext.from_records(
            [{"key": k} for k in ("ci", "auto", "tdd", "bdd", "other")],
            [],
            [
                {"parent": "ci", "aspect": "auto", "weight": 0.5},
                {"parent": "ci", "aspect": "other", "weight": 0.5},
                {"parent": "auto", "aspect": "tdd", "weight": 0.5},
                {"parent": "auto", "aspect": "bdd", "weight": 0.5},
            ],
        )
        self.assertEqual(
            graph.transitive_leaf_aspects("ci"), {"tdd", "bdd", "other"}
        )
        self.assertEqual(
            graph.transitive_aspects("ci"), {"auto", "tdd", "bdd", "other"}
        )
        self.assertEqual(graph.transitive_leaf_aspects("tdd"), set())


class NestedAspectLevelsEndpointTests(unittest.TestCase):
    """POST /aspects/levels must accept transitive LEAF descendants scoped
    to the root parent (what the inline nested editor sends), while still
    rejecting mid-level aspects set directly."""

    def _graph(self):
        return SkillGraphContext.from_records(
            [{"key": k} for k in ("ci", "auto", "tdd")],
            [],
            [
                {"parent": "ci", "aspect": "auto", "weight": 1.0},
                {"parent": "auto", "aspect": "tdd", "weight": 1.0},
            ],
        )

    def _supabase(self):
        from skill_gap_system.api.routers import aspects as aspects_router

        calls = {"upserted": [], "deleted": []}

        class Chain:
            def __init__(self, rows=None):
                self._rows = rows or []
            def select(self, *a, **k): return self
            def range(self, *a, **k): return self
            def eq(self, *a, **k): return self
            def execute(self):
                class R: pass
                r = R(); r.data = list(self._rows); return r
            def upsert(self, rows, **k):
                calls["upserted"].extend(rows); return self
            def delete(self):
                calls["deleted"].append(True); return self

        skills = [
            {"id": "id-ci", "skill_key": "ci"},
            {"id": "id-auto", "skill_key": "auto"},
            {"id": "id-tdd", "skill_key": "tdd"},
        ]

        class Fake:
            def table(self, name):
                assert name in ("skills", "employee_aspect_levels"), name
                return Chain(skills if name == "skills" else [])

        return Fake(), calls

    def test_nested_leaf_accepted(self):
        from skill_gap_system.api.routers.aspects import (
            SetAspectLevelsRequest, AspectLevelIn, effective_levels,
        )
        from skill_gap_system.api.routers import aspects as aspects_router

        supabase, calls = self._supabase()
        body = SetAspectLevelsRequest(
            parent="ci", levels=[AspectLevelIn(aspect="tdd", level=3)]
        )
        with unittest.mock.patch.object(
            aspects_router, "effective_levels",
            return_value={"ok": True},
        ):
            out = aspects_router.set_aspect_levels(
                body, self._graph(), "emp-1", supabase
            )
        self.assertEqual(out, {"ok": True})
        self.assertEqual(len(calls["upserted"]), 1)
        row = calls["upserted"][0]
        self.assertEqual(
            (row["parent_skill_id"], row["aspect_skill_id"]), ("id-ci", "id-tdd")
        )
        self.assertEqual(row["level"], 3)

    def test_mid_level_rejected(self):
        from fastapi import HTTPException
        from skill_gap_system.api.routers.aspects import (
            SetAspectLevelsRequest, AspectLevelIn,
        )
        from skill_gap_system.api.routers import aspects as aspects_router

        supabase, _ = self._supabase()
        body = SetAspectLevelsRequest(
            parent="ci", levels=[AspectLevelIn(aspect="auto", level=3)]
        )
        with self.assertRaises(HTTPException) as ctx:
            aspects_router.set_aspect_levels(body, self._graph(), "emp-1", supabase)
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("derived", ctx.exception.detail)

    def test_outsider_rejected(self):
        from fastapi import HTTPException
        from skill_gap_system.api.routers.aspects import (
            SetAspectLevelsRequest, AspectLevelIn,
        )
        from skill_gap_system.api.routers import aspects as aspects_router

        graph = SkillGraphContext.from_records(
            [{"key": k} for k in ("ci", "auto", "zzz")],
            [],
            [{"parent": "ci", "aspect": "auto", "weight": 1.0}],
        )
        supabase, _ = self._supabase()
        body = SetAspectLevelsRequest(
            parent="ci", levels=[AspectLevelIn(aspect="zzz", level=3)]
        )
        with self.assertRaises(HTTPException) as ctx:
            aspects_router.set_aspect_levels(body, graph, "emp-1", supabase)
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("not aspects of", ctx.exception.detail)


if __name__ == "__main__":
    unittest.main()
