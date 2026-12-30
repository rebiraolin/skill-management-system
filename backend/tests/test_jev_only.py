import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from skill_gap_system.parsing.errors import LLMNotConfiguredError, ParsingError
from skill_gap_system.parsing.models import ExtractedSkill, ParsedResume
from skill_gap_system.shared import jev
from skill_gap_system.skill_analysis import jev_only
from skill_gap_system.skill_analysis.employee_leveler import assess_employee_skills
from skill_gap_system.skill_analysis.job_requirement_leveler import resolve_job_requirements
from skill_gap_system.skill_analysis.skill_graph import SkillGraphContext


def _graph():
    return SkillGraphContext.from_records([
        {"key": "python", "label": "Python"},
        {"key": "sql", "label": "SQL"},
        {"key": "tableau", "label": "Tableau"},
    ], [])


def _env(**overrides):
    base = {"JEV_ONLY": "true", "TYPESAFE_API_KEY": "test-key"}
    base.update(overrides)
    return patch.dict(os.environ, base, clear=False)


def _noul_answers(probs):
    return {qid: {"type": "noul", "noul": p} for qid, p in probs.items()}


def _score_answers(levels, confidence=0.9):
    return {
        qid: {"type": "score", "score": lvl, "confidence": confidence,
              "probabilities": {}, "legend": {}}
        for qid, lvl in levels.items()
    }


class JevOnlyFlagTests(unittest.TestCase):
    def test_env_parsing(self):
        with patch.dict(os.environ, {"JEV_ONLY": "true"}):
            self.assertTrue(jev.is_jev_only())
        with patch.dict(os.environ, {"JEV_ONLY": "1"}):
            self.assertTrue(jev.is_jev_only())
        with patch.dict(os.environ, {"JEV_ONLY": "false"}):
            self.assertFalse(jev.is_jev_only())
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(jev.is_jev_only())

    def test_require_jev_raises_without_key(self):
        with patch.dict(os.environ, {"JEV_ONLY": "true", "TYPESAFE_API_KEY": ""}):
            with patch.object(jev, "is_configured", return_value=False):
                with self.assertRaises(LLMNotConfiguredError):
                    jev.require_jev()


class MentionSweepTests(unittest.TestCase):
    def test_verbatim_mentions_found_without_any_model_call(self):
        graph = _graph()
        found = jev_only.mention_sweep(
            "Built ETL pipelines with Python and SQL. Dashboards in Tableau.",
            graph,
        )
        self.assertEqual(sorted(found), ["python", "sql", "tableau"])
        self.assertTrue(any("Python" in s for s in found["python"]))

    def test_word_boundaries_avoid_false_hits(self):
        graph = SkillGraphContext.from_records(
            [{"key": "design", "label": "Design"}, {"key": "python", "label": "Python"}], [])
        found = jev_only.mention_sweep("She designed logos in her spare time.", graph)
        self.assertNotIn("design", found)


class DetectTests(unittest.IsolatedAsyncioTestCase):
    async def test_threshold_filters_weak_hits(self):
        graph = _graph()
        with _env(), patch.object(
            jev, "system_one",
            new=AsyncMock(return_value=_noul_answers(
                {"resume_skill_0": 0.9, "resume_skill_1": 0.2, "resume_skill_2": 0.6})),
        ):
            detected = await jev_only.detect_resume_skills("text", graph)
        # keys sorted: python, sql, tableau
        self.assertEqual(detected, {"python": 0.9, "tableau": 0.6})

    async def test_service_failure_raises(self):
        graph = _graph()
        with _env(), patch.object(jev, "system_one", new=AsyncMock(return_value=None)):
            with self.assertRaises(ParsingError):
                await jev_only.detect_resume_skills("text", graph)


class AssessJevOnlyTests(unittest.IsolatedAsyncioTestCase):
    async def test_detect_then_score_builds_canonical_assessments(self):
        graph = _graph()
        calls = []

        async def fake_system_one(state, questions, **kw):
            qid = next(iter(questions))
            calls.append(qid)
            if qid.startswith("resume_skill"):
                return _noul_answers({"resume_skill_0": 0.9, "resume_skill_1": 0.1,
                                      "resume_skill_2": 0.8})
            return _score_answers({"resume_level_0": 3.2, "resume_level_1": 2.1})

        normalizer = SimpleNamespace(skill_graph=graph)
        parsed = ParsedResume(employee_id="e", raw_text="Python expert. Tableau dashboards.",
                              skills=[ExtractedSkill(label="Python")])
        with _env(), patch.object(jev, "system_one", new=AsyncMock(side_effect=fake_system_one)):
            outcome = await assess_employee_skills(parsed, normalizer, None)
        by_skill = {a.skill: a for a in outcome.assessments}
        self.assertEqual(sorted(by_skill), ["python", "tableau"])
        self.assertEqual(by_skill["python"].level, 3)
        self.assertEqual(by_skill["tableau"].level, 2)
        self.assertTrue(all(a.rubric_version == "jev-only-v1" for a in outcome.assessments))
        # Evidence is verbatim resume text, never model output.
        self.assertTrue(any("Python" in e for e in by_skill["python"].evidence))

    async def test_outage_falls_back_to_mention_sweep(self):
        graph = _graph()
        normalizer = SimpleNamespace(skill_graph=graph)
        parsed = ParsedResume(
            employee_id="e", raw_text="Daily work with Python and SQL queries.",
            skills=[ExtractedSkill(label="Python", evidence=["Daily work with Python"])])
        with _env(), patch.object(jev, "system_one", new=AsyncMock(return_value=None)):
            outcome = await assess_employee_skills(parsed, normalizer, None)
        self.assertEqual(sorted(a.skill for a in outcome.assessments), ["python", "sql"])
        self.assertTrue(all(a.level == 1 for a in outcome.assessments))
        self.assertTrue(all("mention-fallback" in (a.rubric_version or "")
                            for a in outcome.assessments))
        self.assertGreater(outcome.fallback_used, 0)

    async def test_outage_with_no_mentions_raises(self):
        graph = _graph()
        normalizer = SimpleNamespace(skill_graph=graph)
        parsed = ParsedResume(employee_id="e", raw_text="Unrelated prose about gardening.",
                              skills=[])
        with _env(), patch.object(jev, "system_one", new=AsyncMock(return_value=None)):
            with self.assertRaises(ParsingError):
                await assess_employee_skills(parsed, normalizer, None)

    async def test_low_confidence_score_keeps_level_one(self):
        graph = _graph()
        llm_free = {"called": 0}

        async def fake_system_one(state, questions, **kw):
            qid = next(iter(questions))
            if qid.startswith("resume_skill"):
                return _noul_answers({"resume_skill_0": 0.9, "resume_skill_1": 0.0,
                                      "resume_skill_2": 0.0})
            llm_free["called"] += 1
            return _score_answers({"resume_level_0": 4.0}, confidence=0.1)

        normalizer = SimpleNamespace(skill_graph=graph)
        parsed = ParsedResume(employee_id="e", raw_text="Python mentioned once.",
                              skills=[ExtractedSkill(label="Python")])
        with _env(), patch.object(jev, "system_one", new=AsyncMock(side_effect=fake_system_one)):
            outcome = await assess_employee_skills(parsed, normalizer, None)
        self.assertEqual(outcome.assessments[0].level, 1)
        self.assertEqual(llm_free["called"], 1)


class JdJevOnlyTests(unittest.IsolatedAsyncioTestCase):
    async def test_jd_detect_and_level_mandatory_only(self):
        graph = _graph()

        async def fake_system_one(state, questions, **kw):
            qid = next(iter(questions))
            if qid.startswith("jd_skill"):
                return _noul_answers({"jd_skill_0": 0.95, "jd_skill_1": 0.9,
                                      "jd_skill_2": 0.1})
            if qid.startswith("jd_level"):
                return _score_answers({"jd_level_0": 3.4, "jd_level_1": 1.2})
            # support check nouls: keep everything
            return {q: {"type": "noul", "noul": 0.95} for q in questions}

        from skill_gap_system.parsing.models import ParsedJob, RequiredSkillSignal
        parsed = ParsedJob(job_id="j", title="Data role",
                           mandatory_skills=[RequiredSkillSignal(label="Python")],
                           raw_text="Need Python and SQL.")
        normalizer = SimpleNamespace(skill_graph=graph)
        with _env(), patch.object(jev, "system_one", new=AsyncMock(side_effect=fake_system_one)):
            outcome = await resolve_job_requirements(parsed, normalizer, None)
        self.assertIsNotNone(outcome.role)
        levels = {r.skill: r.required_level for r in outcome.role.mandatory}
        self.assertEqual(levels, {"python": 3, "sql": 1})
        self.assertEqual(outcome.role.alternative_groups, [])


class ParseJevOnlyTests(unittest.IsolatedAsyncioTestCase):
    async def test_parse_resume_skills_needs_no_llm_client(self):
        from skill_gap_system.parsing.resume_parser import parse_resume_skills

        graph = _graph()
        with _env(), patch.object(jev, "system_one", new=AsyncMock(
                return_value={"seniority": {"choice": "senior", "confidence": 0.9,
                                            "probabilities": {}}})):
            parsed = await parse_resume_skills("Senior engineer. Python and SQL daily.",
                                               "emp", None, graph)
        self.assertEqual(sorted(s.label for s in parsed.skills),
                         ["Python", "SQL"])
        self.assertEqual(parsed.seniority_level, "senior")

    async def test_parse_jd_text_needs_no_llm_client(self):
        from skill_gap_system.parsing.jd_parser import parse_jd_text

        graph = _graph()
        with _env(), patch.object(jev, "system_one", new=AsyncMock(
                return_value={"seniority": {"choice": "mid", "confidence": 0.9,
                                            "probabilities": {}}})):
            parsed = await parse_jd_text("Data Analyst\nMust know SQL and Tableau.",
                                         "job", None, graph)
        self.assertEqual(parsed.title, "Data Analyst")
        self.assertEqual(sorted(s.label for s in parsed.mandatory_skills),
                         ["SQL", "Tableau"])
        self.assertEqual(parsed.alternative_groups, [])

    async def test_jev_only_without_key_fails_fast(self):
        from skill_gap_system.parsing.resume_parser import parse_resume_skills

        graph = _graph()
        with patch.dict(os.environ, {"JEV_ONLY": "true", "TYPESAFE_API_KEY": ""}):
            with patch.object(jev, "is_configured", return_value=False):
                with self.assertRaises(LLMNotConfiguredError):
                    await parse_resume_skills("Python", "emp", None, graph)


class PiiLinescanTests(unittest.IsolatedAsyncioTestCase):
    async def test_flagged_lines_redacted_companies_kept(self):
        text = "John Smith\nSenior Engineer at Acme Corp\nPython developer"
        with _env(), patch.object(
            jev, "system_one",
            new=AsyncMock(return_value=_noul_answers(
                {"pii_0": 0.95, "pii_1": 0.05, "pii_2": 0.02})),
        ):
            redacted, count = await jev_only.jev_scrub_lines(text)
        self.assertEqual(count, 1)
        lines = redacted.splitlines()
        self.assertEqual(lines[0], "[REDACTED]")
        self.assertIn("Acme Corp", lines[1])

    async def test_scan_failure_keeps_text(self):
        with _env(), patch.object(jev, "system_one", new=AsyncMock(return_value=None)):
            redacted, count = await jev_only.jev_scrub_lines("John Smith")
        self.assertEqual((redacted, count), ("John Smith", 0))


if __name__ == "__main__":
    unittest.main()
