import asyncio
import unittest
import unittest.mock
from unittest.mock import AsyncMock, patch

from skill_gap_system.quiz import engine, generator
from skill_gap_system.skill_analysis.skill_graph import SkillGraphContext


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def graph():
    return SkillGraphContext.from_records(
        [{"key": k, "label": k} for k in ("python", "oop", "err")],
        [],
        [
            {"parent": "python", "aspect": "oop", "weight": 0.5},
            {"parent": "python", "aspect": "err", "weight": 0.5},
        ],
    )


RAW_POOL = {
    "questions": [
        {"id": "q1", "text": "t1", "kind": "mcq",
         "options": ["a", "b", "c", "d"], "answer_index": 2,
         "aspect": "oop", "level": 2},
        {"id": "q2", "text": "t2", "kind": "mcq",
         "options": ["a", "b", "c", "d"], "answer_index": 0,
         "aspect": "zzz-unknown", "level": 3},
        {"id": "q3", "text": "t3", "kind": "mcq",
         "options": ["a", "b", "c"], "answer_index": 0,
         "aspect": None, "level": 1},
        {"id": "q4", "text": "t4", "kind": "short",
         "aspect": "err", "level": 4,
         "correct_answer": "ref", "rubric": "rub"},
        {"id": "q5", "text": "t5", "kind": "mcq",
         "options": ["a", "b", "c", "d"], "answer_index": 3,
         "aspect": "err", "level": 3},
        {"id": "q6", "text": "t6", "kind": "mcq",
         "options": ["a", "b", "c", "d"], "answer_index": 1,
         "aspect": None, "level": 5},
        {"id": "q1", "text": "dupe id", "kind": "mcq",
         "options": ["a", "b", "c", "d"], "answer_index": 1,
         "aspect": None, "level": 1},
    ]
}


class GeneratorValidationTests(unittest.TestCase):
    def test_pool_rules(self):
        build = generator._build_pool({"oop", "err"}, 6, 2)
        pool = build(RAW_POOL)
        by_id = {q.id: q for q in pool}
        # q1/q5/q6 ok; q2 aspect nulled (unknown); q3 dropped (3 options);
        # q4 ok; dupe dropped
        self.assertEqual(set(by_id), {"q1", "q2", "q4", "q5", "q6"})
        self.assertEqual(by_id["q1"].aspect, "oop")
        self.assertIsNone(by_id["q2"].aspect)

    def test_too_few_mcqs_raises(self):
        build = generator._build_pool(set(), 6, 0)
        with self.assertRaises(ValueError):
            build({"questions": [RAW_POOL["questions"][2]]})

    def test_no_llm_raises(self):
        with self.assertRaises(Exception):
            run(generator.generate_quiz("python", "Python", [], None))


class EngineGradingTests(unittest.TestCase):
    def test_mcq_exact(self):
        self.assertTrue(engine.grade_mcq({"answer_index": 2}, 2))
        self.assertFalse(engine.grade_mcq({"answer_index": 2}, 1))
        self.assertIsNone(engine.grade_mcq({"answer_index": 2}, None))
        self.assertIsNone(engine.grade_mcq({"answer_index": 9}, 9))

    def test_shorts_batched_and_gated(self):
        from skill_gap_system.shared import jev

        answers = {"grade_0": {"noul": 0.8}, "grade_1": {"noul": 0.2}}
        items = [("a", "q?", "ref", "ans"), ("b", "q?", "ref", "ans")]
        with patch.object(jev, "is_configured", return_value=True), patch.object(
            jev, "system_one", new=AsyncMock(return_value=answers)
        ):
            out = run(engine.grade_shorts(items))
            self.assertEqual(out, {"a": True, "b": False})

    def test_shorts_ungraded_without_jev(self):
        from skill_gap_system.shared import jev

        with patch.object(jev, "is_configured", return_value=False):
            out = run(engine.grade_shorts([("a", "q", "r", "x")]))
            self.assertEqual(out, {"a": None})

    def test_pick_next_jev_then_fallbacks(self):
        from skill_gap_system.shared import jev

        answers = {"next": {"choice": "q9", "probabilities": {}, "confidence": 0.9}}
        hist = [{"qid": "q1", "correct": False}]
        with patch.object(jev, "is_configured", return_value=True), patch.object(
            jev, "system_one", new=AsyncMock(return_value=answers)
        ):
            self.assertEqual(run(engine.pick_next(hist, ["q8", "q9"])), "q9")
        with patch.object(jev, "is_configured", return_value=False):
            self.assertEqual(run(engine.pick_next(hist, ["q8", "q9"])), "q8")
        self.assertIsNone(run(engine.pick_next(hist, [])))


class EngineSynthesizeTests(unittest.TestCase):
    def _graded(self):
        return [
            {"qid": "q1", "level": 2, "aspect": "oop", "correct": True},
            {"qid": "q2", "level": 4, "aspect": "oop", "correct": False},
            {"qid": "q3", "level": 3, "aspect": "err", "correct": True},
            {"qid": "q4", "level": 2, "aspect": None, "correct": None},
        ]

    def test_heuristic_fallback(self):
        from skill_gap_system.shared import jev

        with patch.object(jev, "is_configured", return_value=False):
            out = run(engine.synthesize("Python", self._graded(), {"oop": "oop"}))
            self.assertEqual(out["level_method"], "heuristic")
            self.assertEqual(out["suggested_level"], 2)  # mean of passed (2,3)
            self.assertEqual(out["aspect_levels"], {"oop": 3, "err": 3})
            self.assertEqual(out["focus"][0], "oop")  # 1/2 < 1/1
            self.assertEqual(out["correct"], 2)
            self.assertEqual(out["answered"], 3)

    def test_jev_override_gated_by_confidence(self):
        from skill_gap_system.shared import jev

        answers = {
            "level": {"score": 4.4, "probabilities": {}, "confidence": 0.8},
            "asp_0": {"score": 2.1, "probabilities": {}, "confidence": 0.2},
        }
        with patch.object(jev, "is_configured", return_value=True), patch.object(
            jev, "system_one", new=AsyncMock(return_value=answers)
        ):
            out = run(
                engine.synthesize("Python", self._graded(), {"oop": "OOP", "err": "Err"})
            )
            self.assertEqual(out["level_method"], "jev")
            self.assertEqual(out["suggested_level"], 4)
            # low-confidence aspect keeps the heuristic value
            self.assertEqual(out["aspect_levels"]["err"], 3)


class QuizRouterTests(unittest.TestCase):
    def test_start_finish_roundtrip(self):
        from skill_gap_system.api.routers import quiz as quiz_router
        from skill_gap_system.shared import jev

        pool = generator._build_pool({"oop", "err"}, 6, 2)(RAW_POOL)
        start_body = unittest.mock.Mock()
        start_body.skill = "python"
        start_body.n_mcq = 6
        start_body.n_short = 1
        fake_pool = list(pool)
        with patch.object(
            quiz_router, "generate_quiz", new=AsyncMock(return_value=fake_pool)
        ):
            out = run(quiz_router.quiz_start(start_body, graph(), object(), "u"))
            self.assertEqual(out["skill"], "python")
            self.assertTrue(out["has_aspects"])
            self.assertEqual(len(out["questions"]), 5)

        # respond: answer everything -> finished
        from skill_gap_system.api.routers.quiz import HistoryItem, QuizRespondRequest

        hist = [
            HistoryItem(qid="q1", answer=2),
            HistoryItem(qid="q2", answer=3),
            HistoryItem(qid="q4", answer="a solid approach"),
            HistoryItem(qid="q5", answer=3),
            HistoryItem(qid="q6", answer=0),
        ]
        body = QuizRespondRequest(
            skill="python",
            pool=[q.model_dump() for q in fake_pool],
            history=hist,
        )
        with patch.object(jev, "is_configured", return_value=False):
            out = run(quiz_router.quiz_respond(body, graph(), "u"))
        self.assertTrue(out["finished"])
        self.assertEqual(
            {g["qid"]: g["correct"] for g in out["graded"]},
            {"q1": True, "q2": False, "q4": None, "q5": True, "q6": False},
        )

        from skill_gap_system.api.routers.quiz import QuizFinishRequest
        from skill_gap_system.shared import jev

        fbody = QuizFinishRequest(
            skill="python",
            pool=[q.model_dump() for q in fake_pool],
            history=hist,
        )
        with patch.object(jev, "is_configured", return_value=False):
            out = run(quiz_router.quiz_finish(fbody, graph(), "u"))
            self.assertEqual(out["suggested_level"], 2)
            self.assertIn("oop", out["aspect_levels"])

    def test_unknown_skill_rejected(self):
        from fastapi import HTTPException
        from skill_gap_system.api.routers import quiz as quiz_router
        from skill_gap_system.api.routers.quiz import QuizFinishRequest

        pool = generator._build_pool(set(), 6, 0)(RAW_POOL)
        with self.assertRaises(HTTPException):
            run(quiz_router.quiz_finish(
                QuizFinishRequest(
                    skill="nope",
                    pool=[q.model_dump() for q in pool],
                    history=[],
                ),
                graph(), "u",
            ))


if __name__ == "__main__":
    unittest.main()
