import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from skill_gap_system.shared import jev
from skill_gap_system.skill_analysis.skill_graph import SkillGraphContext


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def graph():
    return SkillGraphContext.from_records(
        [
            {"key": "python", "label": "Python"},
            {"key": "postgres", "label": "PostgreSQL"},
            {"key": "react", "label": "React"},
        ]
    )


class JevSeniorityTests(unittest.TestCase):
    def test_unconfigured_returns_current(self):
        with patch.object(jev, "is_configured", return_value=False):
            self.assertEqual(
                run(jev.refine_seniority("junior", "Dev", "Dev", "text")), "junior"
            )
            self.assertIsNone(run(jev.refine_seniority(None, "", "", "")))

    def test_confident_judgment_wins(self):
        answers = {
            "seniority": {
                "choice": "senior",
                "probabilities": {"senior": 0.9},
                "confidence": 0.85,
            }
        }
        with patch.object(
            jev, "system_one", new=AsyncMock(return_value=answers)
        ), patch.object(jev, "is_configured", return_value=True):
            self.assertEqual(
                run(jev.refine_seniority("junior", "Engineer", "Engineer", "Senior Engineer, 6 yoe")),
                "senior",
            )

    def test_low_confidence_and_unclear_keep_current(self):
        low = {"seniority": {"choice": "senior", "probabilities": {}, "confidence": 0.2}}
        unclear = {"seniority": {"choice": "unclear", "probabilities": {}, "confidence": 0.9}}
        with patch.object(jev, "is_configured", return_value=True):
            with patch.object(jev, "system_one", new=AsyncMock(return_value=low)):
                self.assertEqual(run(jev.refine_seniority("mid", "T", "T", "x")), "mid")
            with patch.object(jev, "system_one", new=AsyncMock(return_value=unclear)):
                self.assertEqual(run(jev.refine_seniority("mid", "T", "T", "x")), "mid")
            with patch.object(jev, "system_one", new=AsyncMock(return_value=None)):
                self.assertEqual(run(jev.refine_seniority("mid", "T", "T", "x")), "mid")


class JevMapLabelsTests(unittest.TestCase):
    def test_unconfigured_returns_all_unresolved(self):
        with patch.object(jev, "is_configured", return_value=False):
            matched, unresolved = run(jev.map_labels(["Python"], graph()))
            self.assertEqual(matched, {})
            self.assertEqual(unresolved, ["Python"])

    def test_confident_match_and_abstain(self):
        answers = {
            "map_0": {
                "choice": "postgres",
                "probabilities": {"postgres": 0.9},
                "confidence": 0.88,
            },
            "map_1": {
                "choice": "none",
                "probabilities": {"none": 0.9},
                "confidence": 0.9,
            },
        }
        with patch.object(jev, "is_configured", return_value=True), patch.object(
            jev, "system_one", new=AsyncMock(return_value=answers)
        ):
            matched, unresolved = run(
                jev.map_labels(["postgresql", "cobol"], graph())
            )
            self.assertEqual(matched, {"postgresql": "postgres"})
            self.assertEqual(unresolved, ["cobol"])

    def test_rejects_unknown_choice(self):
        answers = {
            "map_0": {
                "choice": "invented-skill",
                "probabilities": {},
                "confidence": 0.99,
            }
        }
        with patch.object(jev, "is_configured", return_value=True), patch.object(
            jev, "system_one", new=AsyncMock(return_value=answers)
        ):
            matched, unresolved = run(jev.map_labels(["Python"], graph()))
            self.assertEqual(matched, {})
            self.assertEqual(unresolved, ["Python"])


class JevGroundingTests(unittest.TestCase):
    def test_drops_unsupported_notes_keeps_rest(self):
        answers = {
            "note_0": {"noul": 0.9},
            "note_1": {"noul": 0.1},
            "note_2": {"noul": 0.5},
        }
        with patch.object(jev, "is_configured", return_value=True), patch.object(
            jev, "system_one", new=AsyncMock(return_value=answers)
        ):
            kept, dropped = run(jev.ground_notes(["a", "b", "c"], "source text"))
            self.assertEqual(kept, ["a", "c"])
            self.assertEqual(dropped, 1)

    def test_unconfigured_or_failed_keeps_everything(self):
        with patch.object(jev, "is_configured", return_value=False):
            kept, dropped = run(jev.ground_notes(["a"], "text"))
            self.assertEqual((kept, dropped), (["a"], 0))
        with patch.object(jev, "is_configured", return_value=True), patch.object(
            jev, "system_one", new=AsyncMock(return_value=None)
        ):
            kept, dropped = run(jev.ground_notes(["a"], "text"))
            self.assertEqual((kept, dropped), (["a"], 0))


class JevAspectProfilerTests(unittest.TestCase):
    def _graph(self):
        return SkillGraphContext.from_records(
            [{"key": k, "label": k} for k in ("python", "oop", "err", "go")],
            [],
            [
                {"parent": "python", "aspect": "oop", "weight": 0.6},
                {"parent": "python", "aspect": "err", "weight": 0.4},
                {"parent": "go", "aspect": "err", "weight": 1.0},
            ],
        )

    def test_scores_only_mentioned_parents_and_gates_confidence(self):
        answers = {
            "asp_0": {"score": 4.2, "probabilities": {}, "confidence": 0.8},
            "asp_1": {"score": 3.0, "probabilities": {}, "confidence": 0.3},
        }
        with patch.object(jev, "is_configured", return_value=True), patch.object(
            jev, "system_one", new=AsyncMock(return_value=answers)
        ) as call:
            out = run(jev.profile_aspects("Python classes and OOP design", self._graph()))
            # only python judged (go unmentioned); low-confidence err skipped
            self.assertEqual(set(call.await_args.args[1].keys()), {"asp_0", "asp_1"})
            self.assertEqual(out, {("python", "oop"): 4.2})

    def test_unconfigured_returns_empty(self):
        with patch.object(jev, "is_configured", return_value=False):
            self.assertEqual(run(jev.profile_aspects("python oop", self._graph())), {})


class JevRequirementSupportTests(unittest.TestCase):
    def test_drop_flag_keep_bands(self):
        answers = {"req_0": {"noul": 0.1}, "req_1": {"noul": 0.45}, "req_2": {"noul": 0.9}}
        reqs = [("a", "A", []), ("b", "B", []), ("c", "C", [])]
        with patch.object(jev, "is_configured", return_value=True), patch.object(
            jev, "system_one", new=AsyncMock(return_value=answers)
        ):
            kept, dropped = run(jev.check_requirement_support(reqs, "jd text"))
            self.assertEqual(dropped, ["a"])
            self.assertEqual([s for s, _ in kept], ["b", "c"])
            flagged = dict(kept)["b"]
            self.assertTrue(flagged and "p=0.45" in flagged[0])
            self.assertEqual(dict(kept)["c"], [])


class JevSuggestWeightsTests(unittest.TestCase):
    def test_normalizes_scores_to_one(self):
        answers = {
            "w_0": {"score": 3.0, "probabilities": {}, "confidence": 0.9},
            "w_1": {"score": 1.0, "probabilities": {}, "confidence": 0.9},
        }
        with patch.object(jev, "is_configured", return_value=True), patch.object(
            jev, "system_one", new=AsyncMock(return_value=answers)
        ):
            out = run(jev.suggest_weights("Python", ["OOP", "Err"]))
            self.assertAlmostEqual(sum(out.values()), 1.0)
            self.assertGreater(out["OOP"], out["Err"])

    def test_unconfigured_returns_empty(self):
        with patch.object(jev, "is_configured", return_value=False):
            self.assertEqual(run(jev.suggest_weights("P", ["A"])), {})


class JevSimilarTests(unittest.TestCase):
    def test_threshold_and_sort(self):
        answers = {"same_0": {"noul": 0.9}, "same_1": {"noul": 0.4}}
        with patch.object(jev, "is_configured", return_value=True), patch.object(
            jev, "system_one", new=AsyncMock(return_value=answers)
        ):
            out = run(jev.similar_skills("PostgreSQL", graph()))
            keys = [k for k, _ in out]
            self.assertIn("postgres", keys)
            self.assertTrue(all(p >= 0.55 for _, p in out))
            self.assertEqual([p for _, p in out], sorted([p for _, p in out], reverse=True))


class JevRankTests(unittest.TestCase):
    def test_value_effort_composite_orders(self):
        answers = {
            "value_0": {"score": 3.0, "probabilities": {}, "confidence": 0.9},
            "effort_0": {"score": 0.0, "probabilities": {}, "confidence": 0.9},
            "value_1": {"score": 3.0, "probabilities": {}, "confidence": 0.9},
            "effort_1": {"score": 3.0, "probabilities": {}, "confidence": 0.9},
        }
        cands = [
            {"skill": "a", "label": "A", "gap": 1, "unlock": 0},
            {"skill": "b", "label": "B", "gap": 1, "unlock": 0},
        ]
        with patch.object(jev, "is_configured", return_value=True), patch.object(
            jev, "system_one", new=AsyncMock(return_value=answers)
        ):
            ranked = run(jev.rank_candidates("emp", cands))
            self.assertEqual([r["skill"] for r in ranked], ["a", "b"])
            self.assertGreater(ranked[0]["rank"], ranked[1]["rank"])

    def test_unconfigured_returns_empty(self):
        with patch.object(jev, "is_configured", return_value=False):
            self.assertEqual(run(jev.rank_candidates("e", [{"skill": "a"}])), [])


class JevEndpointTests(unittest.TestCase):
    def _graph(self):
        return SkillGraphContext.from_records(
            [
                {"key": "python", "label": "Python", "category": "Languages"},
                {"key": "oop", "label": "OOP", "category": "Languages"},
                {"key": "err", "label": "Err", "category": "Ops"},
            ],
            [],
            [
                {"parent": "python", "aspect": "oop", "weight": 0.5},
                {"parent": "python", "aspect": "err", "weight": 0.5},
            ],
        )

    def test_suggest_weights_endpoint(self):
        from skill_gap_system.api.routers.aspects import (
            DefineAspectsRequest, suggest_weights,
        )
        answers = {
            "w_0": {"score": 2.0, "probabilities": {}, "confidence": 0.9},
            "w_1": {"score": 2.0, "probabilities": {}, "confidence": 0.9},
        }
        body = DefineAspectsRequest(
            parent="python",
            aspects=[{"aspect": "oop", "weight": 0.9}, {"aspect": "err", "weight": 0.1}],
        )
        with patch.object(jev, "is_configured", return_value=True), patch.object(
            jev, "system_one", new=AsyncMock(return_value=answers)
        ):
            out = run(suggest_weights(body, self._graph(), "admin"))
            self.assertTrue(out["jev"])
            self.assertAlmostEqual(
                sum(s["weight"] for s in out["suggestions"]), 1.0
            )

    def test_rank_next_falls_back_to_heuristic(self):
        from skill_gap_system.api.routers.analysis import (
            RankNextRequest, RankCandidateIn, rank_next_endpoint,
        )
        body = RankNextRequest(candidates=[
            RankCandidateIn(skill="oop", label="oop", gap=3, unlock=0),
            RankCandidateIn(skill="err", label="err", gap=1, unlock=5),
        ])
        with patch.object(jev, "is_configured", return_value=False):
            out = run(rank_next_endpoint(body, self._graph(), "emp"))
            self.assertEqual(out.method, "heuristic")
            self.assertEqual([o.skill for o in out.ordered], ["err", "oop"])

    def test_rank_next_uses_jev(self):
        from skill_gap_system.api.routers.analysis import (
            RankNextRequest, RankCandidateIn, rank_next_endpoint,
        )
        answers = {
            "value_0": {"score": 1.0, "probabilities": {}, "confidence": 0.9},
            "effort_0": {"score": 0.0, "probabilities": {}, "confidence": 0.9},
            "value_1": {"score": 3.0, "probabilities": {}, "confidence": 0.9},
            "effort_1": {"score": 0.0, "probabilities": {}, "confidence": 0.9},
        }
        body = RankNextRequest(candidates=[
            RankCandidateIn(skill="oop", label="oop", gap=1, unlock=0),
            RankCandidateIn(skill="err", label="err", gap=1, unlock=0),
        ])
        with patch.object(jev, "is_configured", return_value=True), patch.object(
            jev, "system_one", new=AsyncMock(return_value=answers)
        ):
            out = run(rank_next_endpoint(body, self._graph(), "emp"))
            self.assertEqual(out.method, "jev")
            self.assertEqual([o.skill for o in out.ordered], ["err", "oop"])


class IntendEndpointTests(unittest.TestCase):
    def _graph(self):
        return SkillGraphContext.from_records(
            [
                {"key": "python", "label": "Python", "category": "Languages"},
                {"key": "oop", "label": "OOP", "category": "Languages"},
                {"key": "err", "label": "Err", "category": "Ops"},
            ]
        )

    def _supabase(self, roles=None, user_type="employee"):
        class Chain:
            def __init__(self, rows):
                self._rows = rows
            def select(self, *a, **k): return self
            def eq(self, *a, **k): return self
            def limit(self, *a, **k): return self
            def order(self, *a, **k): return self
            def range(self, *a, **k): return self
            def execute(self):
                class R: pass
                r = R(); r.data = list(self._rows); return r

        class Fake:
            def table(self, name):
                if name == "employees":
                    return Chain([{"id": "u", "user_type": user_type}])
                return Chain(roles or [] if name == "roles" else [])
        return Fake()

    def test_short_text_uses_heuristic_empty(self):
        from skill_gap_system.api.routers.analysis import (
            IntendRequest, intend_endpoint,
        )
        out = run(intend_endpoint(
            IntendRequest(text="ab"), self._graph(), "u", self._supabase()
        ))
        self.assertEqual(out.method, "heuristic")
        self.assertEqual(out.skills, [])

    def test_unconfigured_falls_back_to_substring(self):
        from skill_gap_system.api.routers.analysis import (
            IntendRequest, intend_endpoint,
        )
        with patch.object(jev, "is_configured", return_value=False):
            out = run(intend_endpoint(
                IntendRequest(text="pyth"), self._graph(), "u", self._supabase()
            ))
            self.assertEqual(out.method, "heuristic")
            self.assertEqual([s.skill_key for s in out.skills], ["python"])

    def test_jev_two_stage_ranking(self):
        from skill_gap_system.api.routers.analysis import (
            IntendRequest, intend_endpoint,
        )
        stage1 = {"area": {
            "choice": "Languages",
            "probabilities": {"Languages": 0.9, "Ops": 0.05, "none": 0.05},
            "confidence": 0.85,
        }}
        stage2 = {
            "skill": {
                "choice": "oop",
                "probabilities": {"python": 0.2, "oop": 0.7, "none": 0.1},
                "confidence": 0.7,
            },
            "role": {
                "choice": "none",
                "probabilities": {"none": 0.9},
                "confidence": 0.9,
            },
        }
        roles = [{"id": "r1", "name": "Backend Dev"}]
        with patch.object(jev, "is_configured", return_value=True), patch.object(
            jev, "system_one", new=AsyncMock(side_effect=[stage1, stage2])
        ):
            out = run(intend_endpoint(
                IntendRequest(text="how do classes work"), self._graph(), "u",
                              self._supabase(roles))
            )
            self.assertEqual(out.method, "jev")
            self.assertEqual(out.skills[0].skill_key, "oop")
            self.assertEqual(out.roles, [])

    def test_jev_none_category_returns_empty(self):
        from skill_gap_system.api.routers.analysis import (
            IntendRequest, intend_endpoint,
        )
        stage1 = {"area": {
            "choice": "none",
            "probabilities": {"none": 0.95},
            "confidence": 0.9,
        }}
        with patch.object(jev, "is_configured", return_value=True), patch.object(
            jev, "system_one", new=AsyncMock(return_value=stage1)
        ) as call:
            out = run(intend_endpoint(
                IntendRequest(text="best pizza nearby"), self._graph(), "u",
                              self._supabase())
            )
            self.assertEqual((out.skills, out.roles), ([], []))
            self.assertEqual(call.await_count, 1)  # stage 2 never runs

    def test_jev_explicitly_rejects_unrelated_query(self):
        from skill_gap_system.api.routers.analysis import (
            IntendRequest, intend_endpoint,
        )
        stage1 = {
            "scope": {
                "choice": "out_of_scope",
                "probabilities": {"out_of_scope": 0.99, "in_scope": 0.01},
                "confidence": 0.99,
            },
            # Even a contradictory area classification must not leak results.
            "area": {
                "choice": "Languages",
                "probabilities": {"Languages": 1.0},
                "confidence": 1.0,
            },
        }
        with patch.object(jev, "is_configured", return_value=True), patch.object(
            jev, "system_one", new=AsyncMock(return_value=stage1)
        ) as call:
            out = run(intend_endpoint(
                IntendRequest(text="what is the weather tomorrow"),
                self._graph(), "u", self._supabase(),
            ))
        self.assertEqual((out.skills, out.roles, out.action), ([], [], None))
        self.assertEqual(out.method, "heuristic")
        self.assertEqual(call.await_count, 1)

    def test_jev_none_choice_does_not_emit_residual_candidates(self):
        from skill_gap_system.api.routers.analysis import (
            IntendRequest, intend_endpoint,
        )
        stage1 = {"area": {
            "choice": "Languages",
            "probabilities": {"Languages": 0.9, "none": 0.1},
            "confidence": 0.9,
        }}
        stage2 = {"skill": {
            "choice": "none",
            "probabilities": {"python": 0.5, "oop": 0.5, "none": 0.9},
            "confidence": 0.9,
        }}
        with patch.object(jev, "is_configured", return_value=True), patch.object(
            jev, "system_one", new=AsyncMock(side_effect=[stage1, stage2])
        ):
            out = run(intend_endpoint(
                IntendRequest(text="unrelated words"),
                self._graph(), "u", self._supabase(),
            ))
        self.assertEqual(out.skills, [])


class IntendActionTests(unittest.TestCase):
    def _graph(self):
        return SkillGraphContext.from_records(
            [
                {"key": "python", "label": "Python", "category": "Languages"},
                {"key": "oop", "label": "OOP", "category": "Languages"},
            ]
        )

    def _supabase(self, roles=None, user_type="employee"):
        class Chain:
            def __init__(self, rows):
                self._rows = rows
            def select(self, *a, **k): return self
            def eq(self, *a, **k): return self
            def limit(self, *a, **k): return self
            def order(self, *a, **k): return self
            def range(self, *a, **k): return self
            def execute(self):
                class R: pass
                r = R(); r.data = list(self._rows); return r

        class Fake:
            def table(self, name):
                if name == "employees":
                    return Chain([{"id": "u", "user_type": user_type}])
                return Chain(roles or [] if name == "roles" else [])
        return Fake()

    def _stage1(self, action, conf=0.8, area="Languages", area_conf=0.9):
        return {
            "area": {
                "choice": area,
                "probabilities": {area: 0.9, "none": 0.1},
                "confidence": area_conf,
            },
            "action": {
                "choice": action,
                "probabilities": {action: 0.85, "none": 0.15},
                "confidence": conf,
            },
        }

    def test_quiz_action_attaches_winning_skill(self):
        from skill_gap_system.api.routers.analysis import (
            IntendRequest, intend_endpoint,
        )
        stage2 = {"skill": {
            "choice": "python",
            "probabilities": {"python": 0.8, "oop": 0.1, "none": 0.1},
            "confidence": 0.75,
        }}
        with patch.object(jev, "is_configured", return_value=True), patch.object(
            jev, "system_one", new=AsyncMock(side_effect=[self._stage1("quiz_skill"), stage2])
        ):
            out = run(intend_endpoint(
                IntendRequest(text="how good am i at python"), self._graph(), "u",
                              self._supabase())
            )
            self.assertIsNotNone(out.action)
            self.assertEqual(out.action.type, "quiz_skill")
            self.assertEqual(out.action.skill_key, "python")

    def test_low_confidence_action_dropped_but_hits_remain(self):
        from skill_gap_system.api.routers.analysis import (
            IntendRequest, intend_endpoint,
        )
        stage2 = {"skill": {
            "choice": "python",
            "probabilities": {"python": 0.8, "none": 0.2},
            "confidence": 0.75,
        }}
        with patch.object(jev, "is_configured", return_value=True), patch.object(
            jev, "system_one", new=AsyncMock(side_effect=[self._stage1("open_skill", conf=0.3), stage2])
        ):
            out = run(intend_endpoint(
                IntendRequest(text="python stuff"), self._graph(), "u",
                              self._supabase())
            )
            self.assertIsNone(out.action)
            self.assertTrue(out.skills)

    def test_open_skill_without_skill_winner_dropped(self):
        from skill_gap_system.api.routers.analysis import (
            IntendRequest, intend_endpoint,
        )
        stage2 = {"skill": {
            "choice": "none",
            "probabilities": {"none": 0.9},
            "confidence": 0.9,
        }}
        with patch.object(jev, "is_configured", return_value=True), patch.object(
            jev, "system_one", new=AsyncMock(side_effect=[self._stage1("open_skill"), stage2])
        ):
            out = run(intend_endpoint(
                IntendRequest(text="show me that thing"), self._graph(), "u",
                              self._supabase())
            )
            self.assertIsNone(out.action)

    def test_lnd_section_action(self):
        from skill_gap_system.api.routers.analysis import (
            IntendRequest, intend_endpoint,
        )
        stage1 = self._stage1("lnd_section")
        stage1["section"] = {
            "choice": "risk",
            "probabilities": {"risk": 0.88},
            "confidence": 0.85,
        }
        stage2 = {"skill": {"choice": "none", "probabilities": {"none": 1.0}, "confidence": 0.9}}
        with patch.object(jev, "is_configured", return_value=True), patch.object(
            jev, "system_one", new=AsyncMock(side_effect=[stage1, stage2])
        ):
            out = run(intend_endpoint(
                IntendRequest(text="where are we exposed if people leave", user_type="lnd"),
                self._graph(), "u", self._supabase(user_type="lnd"))
            )
            self.assertIsNotNone(out.action)
            self.assertEqual(out.action.type, "lnd_section")
            self.assertEqual(out.action.section, "risk")

    def test_admin_tab_action(self):
        from skill_gap_system.api.routers.analysis import (
            IntendRequest, intend_endpoint,
        )
        stage1 = self._stage1("admin_tab")
        stage1["tab"] = {
            "choice": "bulk-import",
            "probabilities": {"bulk-import": 0.9},
            "confidence": 0.9,
        }
        stage2 = {"skill": {"choice": "none", "probabilities": {"none": 1.0}, "confidence": 0.9}}
        with patch.object(jev, "is_configured", return_value=True), patch.object(
            jev, "system_one", new=AsyncMock(side_effect=[stage1, stage2])
        ):
            out = run(intend_endpoint(
                IntendRequest(text="take me to bulk import", user_type="admin"),
                self._graph(), "u", self._supabase(user_type="admin"))
            )
            self.assertIsNotNone(out.action)
            self.assertEqual(out.action.tab, "bulk-import")

    def test_edit_skills_needs_no_params(self):
        from skill_gap_system.api.routers.analysis import (
            IntendRequest, intend_endpoint,
        )
        stage2 = {"skill": {"choice": "none", "probabilities": {"none": 1.0}, "confidence": 0.9}}
        with patch.object(jev, "is_configured", return_value=True), patch.object(
            jev, "system_one", new=AsyncMock(side_effect=[self._stage1("edit_skills"), stage2])
        ):
            out = run(intend_endpoint(
                IntendRequest(text="i want to edit my skills"), self._graph(), "u",
                              self._supabase())
            )
            self.assertIsNotNone(out.action)
            self.assertEqual(out.action.type, "edit_skills")

    def test_lnd_fallback_routes_readiness_without_jev(self):
        from skill_gap_system.api.routers.analysis import IntendRequest, intend_endpoint

        with patch.object(jev, "is_configured", return_value=False):
            out = run(intend_endpoint(
                IntendRequest(text="show role readiness", user_type="admin"),
                self._graph(), "u", self._supabase(user_type="lnd"),
            ))
        self.assertEqual(out.method, "heuristic")
        self.assertEqual(out.action.type, "lnd_section")
        self.assertEqual(out.action.section, "readiness")

    def test_admin_fallback_routes_job_description_upload(self):
        from skill_gap_system.api.routers.analysis import IntendRequest, intend_endpoint

        with patch.object(jev, "is_configured", return_value=False):
            out = run(intend_endpoint(
                IntendRequest(text="upload a job description", user_type="employee"),
                self._graph(), "u", self._supabase(user_type="admin"),
            ))
        self.assertEqual(out.action.type, "admin_tab")
        self.assertEqual(out.action.tab, "jd-upload")

    def test_employee_cannot_claim_admin_spotlight_actions(self):
        from skill_gap_system.api.routers.analysis import IntendRequest, intend_endpoint

        with patch.object(jev, "is_configured", return_value=False):
            out = run(intend_endpoint(
                IntendRequest(text="open user management", user_type="admin"),
                self._graph(), "u", self._supabase(user_type="employee"),
            ))
        self.assertIsNone(out.action)

    def test_unrelated_fallback_query_has_no_navigation_action(self):
        from skill_gap_system.api.routers.analysis import IntendRequest, intend_endpoint

        with patch.object(jev, "is_configured", return_value=False):
            for user_type in ("employee", "lnd", "admin"):
                out = run(intend_endpoint(
                    IntendRequest(text="what is the weather tomorrow"),
                    self._graph(), "u", self._supabase(user_type=user_type),
                ))
                self.assertIsNone(out.action)
                self.assertEqual(out.skills, [])
                self.assertEqual(out.roles, [])

    def test_common_sentence_words_do_not_match_inside_skill_names(self):
        from skill_gap_system.api.routers.analysis import IntendRequest, intend_endpoint

        graph = SkillGraphContext.from_records([
            {"key": "authentication", "label": "Authentication", "category": "Security"},
            {"key": "prometheus", "label": "Prometheus", "category": "Operations"},
        ])
        with patch.object(jev, "is_configured", return_value=False):
            out = run(intend_endpoint(
                IntendRequest(text="what is the weather tomorrow"),
                graph, "u", self._supabase(user_type="employee"),
            ))
        self.assertEqual((out.skills, out.roles, out.action), ([], [], None))

    def test_all_user_types_receive_role_matches(self):
        from skill_gap_system.api.routers.analysis import IntendRequest, intend_endpoint

        roles = [{"id": "r1", "name": "Backend Developer"}]
        with patch.object(jev, "is_configured", return_value=False):
            for user_type in ("employee", "lnd", "admin"):
                out = run(intend_endpoint(
                    IntendRequest(text="Backend Developer"),
                    self._graph(), "u", self._supabase(roles, user_type=user_type),
                ))
                self.assertEqual([role.name for role in out.roles], ["Backend Developer"])
                self.assertEqual(out.action.type, "open_role")


class AnswerMenuTests(unittest.TestCase):
    """The generic answer engine: code computes candidate truths, Jev only
    matches the query to one (or none). Replaces hardcoded Q&A rules."""

    def setUp(self):
        from skill_gap_system import supabase_store

        supabase_store._ANALYTICS_BUNDLE.update(
            ts=0.0, employees=None, roles=None
        )

    def _graph(self):
        return SkillGraphContext.from_records(
            [
                {"key": "python", "label": "Python", "category": "Languages"},
                {"key": "oop", "label": "OOP", "category": "Languages"},
            ]
        )

    def _supabase(self, viewer_type="employee"):
        tables = {
            "skills": [
                {"id": "s1", "skill_key": "python"},
                {"id": "s2", "skill_key": "oop"},
            ],
            "employees": [
                {"id": "u", "full_name": "Viewer", "email": "viewer@x.io",
                 "target_role_id": None, "user_type": viewer_type},
                {"id": "e1", "full_name": "A", "email": "a@x.io",
                 "target_role_id": "r1", "user_type": "employee"},
                {"id": "e2", "full_name": "B", "email": "b@x.io",
                 "target_role_id": None, "user_type": "employee"},
            ],
            "employee_skills": [
                {"employee_id": "e1", "skill_id": "s1", "level": 2, "source": "self_assessed"},
                {"employee_id": "e1", "skill_id": "s2", "level": 4, "source": "self_assessed"},
                {"employee_id": "e2", "skill_id": "s1", "level": 3, "source": "self_assessed"},
                {"employee_id": "e2", "skill_id": "s2", "level": 2, "source": "self_assessed"},
            ],
            "employee_aspect_levels": [],
            "roles": [{"id": "r1", "name": "Backend Dev"}],
            "role_requirements": [
                {"role_id": "r1", "skill_id": "s1", "required_level": 4}
            ],
            "role_alternative_groups": [],
            "role_alternative_options": [],
            "role_alternative_option_skills": [],
        }

        class Chain:
            def __init__(self, rows):
                self._rows = rows
            def select(self, *a, **k): return self
            def eq(self, column, value):
                if column == "id":
                    self._rows = [row for row in self._rows if row.get("id") == value]
                return self
            def limit(self, *a, **k): return self
            def order(self, *a, **k): return self
            def range(self, *a, **k): return self
            def execute(self):
                class R: pass
                r = R(); r.data = list(self._rows); return r

        class Fake:
            def table(self, name):
                return Chain(tables.get(name, []))
        return Fake()

    def _stage1(self, action="none", action_conf=0.2, answer=None, answer_conf=0.0):
        q = {
            "area": {
                "choice": "Languages",
                "probabilities": {"Languages": 0.9, "none": 0.1},
                "confidence": 0.9,
            },
            "action": {
                "choice": action,
                "probabilities": {action: 0.8, "none": 0.2},
                "confidence": action_conf,
            },
        }
        if answer is not None:
            q["answer"] = {
                "choice": answer,
                "probabilities": {answer: 0.85},
                "confidence": answer_conf,
            }
        return q

    def _stage2none(self):
        return {"skill": {"choice": "none", "probabilities": {"none": 1.0}, "confidence": 0.9}}

    def test_menu_covers_workforce_and_personal(self):
        from skill_gap_system.skill_analysis import lnd_analytics as lnd_mod
        from skill_gap_system.skill_analysis.learning_paths import RoleView

        roles = [RoleView(role_id="r1", name="R", mandatory={"python": 4},
                          alternative_groups={})]
        emps = [
            lnd_mod.EmployeeSnapshot("e1", "A", {"python": 2}, {}, None),
            lnd_mod.EmployeeSnapshot("e2", "B", {"python": 3}, {}, None),
        ]
        menu = lnd_mod.build_answer_menu(self._graph(), emps, roles)
        ids = [m["id"] for m in menu]
        self.assertIn("ans:weakest", ids)
        self.assertIn("ans:closest_role", ids)
        weakest = next(m for m in menu if m["id"] == "ans:weakest")
        self.assertIn("0 of 2", weakest["detail"])
        personal = lnd_mod.build_answer_menu(
            self._graph(), [], roles,
            me={"levels": {"python": 2}, "target_role_id": "r1"},
        )
        self.assertEqual([m["id"] for m in personal],
                         ["ans:my_strongest", "ans:my_gap"])

    def test_empty_inputs_yield_empty_menu(self):
        from skill_gap_system.skill_analysis import lnd_analytics as lnd_mod

        self.assertEqual(lnd_mod.build_answer_menu(self._graph(), [], []), [])

    def test_weakest_question_answered(self):
        from skill_gap_system.api.routers.analysis import (
            IntendRequest, intend_endpoint,
        )
        # Jev matches the precomputed menu answer; code computed the data.
        with patch.object(jev, "is_configured", return_value=True), patch.object(
            jev, "system_one",
            new=AsyncMock(side_effect=[
                self._stage1(answer="ans:weakest", answer_conf=0.85),
                self._stage2none(),
            ]),
        ):
            out = run(intend_endpoint(
                IntendRequest(text="what is our weakest skill", user_type="lnd"),
                self._graph(), "u", self._supabase("lnd"))
            )
            self.assertIsNotNone(out.action)
            self.assertEqual(out.action.type, "answer")
            self.assertIn("weakest link", out.action.label)
            self.assertIn("0 of 2", out.action.detail)
            self.assertEqual(out.action.link, "/lnd/risk")

    def test_confident_nav_beats_weak_answer(self):
        from skill_gap_system.api.routers.analysis import (
            IntendRequest, intend_endpoint,
        )
        stage1 = self._stage1(action="lnd_section", action_conf=0.9,
                              answer="ans:weakest", answer_conf=0.4)
        stage1["section"] = {
            "choice": "risk",
            "probabilities": {"risk": 0.9},
            "confidence": 0.9,
        }
        with patch.object(jev, "is_configured", return_value=True), patch.object(
            jev, "system_one",
            new=AsyncMock(side_effect=[stage1, self._stage2none()]),
        ):
            out = run(intend_endpoint(
                IntendRequest(text="open the risk board", user_type="lnd"),
                self._graph(), "u", self._supabase("lnd"))
            )
            # answer below gate (0.4); nav wins.
            self.assertIsNotNone(out.action)
            self.assertEqual(out.action.type, "lnd_section")
            self.assertEqual(out.action.section, "risk")

    def test_employee_personal_gap(self):
        from skill_gap_system.api.routers.analysis import (
            IntendRequest, intend_endpoint,
        )
        with patch.object(jev, "is_configured", return_value=True), patch.object(
            jev, "system_one",
            new=AsyncMock(side_effect=[
                self._stage1(answer="ans:my_gap", answer_conf=0.9),
                self._stage2none(),
            ]),
        ):
            out = run(intend_endpoint(
                IntendRequest(text="where am i weakest for backend dev"),
                self._graph(), "e1", self._supabase())
            )
            self.assertIsNotNone(out.action)
            self.assertEqual(out.action.type, "answer")
            self.assertIn("Python", out.action.label)
            self.assertEqual(out.action.link, "/")

    def test_employee_menu_has_no_workforce_items(self):
        from skill_gap_system.api.routers.analysis import (
            IntendRequest, intend_endpoint,
        )
        with patch.object(jev, "is_configured", return_value=True), patch.object(
            jev, "system_one",
            new=AsyncMock(side_effect=[
                self._stage1(answer="ans:weakest", answer_conf=0.9),
                self._stage2none(),
            ]),
        ):
            out = run(intend_endpoint(
                IntendRequest(text="what is our weakest skill"),
                self._graph(), "e1", self._supabase())
            )
            # ans:weakest is not on the employee's personal menu: dropped.
            self.assertIsNone(out.action)

    def test_no_data_no_answer(self):
        from skill_gap_system.api.routers.analysis import (
            IntendRequest, intend_endpoint,
        )

        class EmptyFake:
            def table(self, name):
                class Chain:
                    def select(self, *a, **k): return self
                    def eq(self, *a, **k): return self
                    def limit(self, *a, **k): return self
                    def order(self, *a, **k): return self
                    def range(self, *a, **k): return self
                    def execute(self):
                        class R: pass
                        r = R(); r.data = []; return r
                return Chain()
        with patch.object(jev, "is_configured", return_value=True), patch.object(
            jev, "system_one",
            new=AsyncMock(side_effect=[
                self._stage1(answer="ans:weakest", answer_conf=0.9),
                self._stage2none(),
            ]),
        ):
            out = run(intend_endpoint(
                IntendRequest(text="what is our weakest skill", user_type="lnd"),
                self._graph(), "u", EmptyFake())
            )
            # menu empty, no answer question, nothing to attach.
            self.assertIsNone(out.action)


if __name__ == "__main__":
    unittest.main()
