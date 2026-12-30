import unittest
from unittest.mock import patch
from fastapi import HTTPException
from skill_gap_system.api.routers.analysis import BatchSkillLevelRequest, batch_cascade_endpoint
from skill_gap_system.skill_analysis.cascade import apply_batch_cascade
from skill_gap_system.skill_analysis.skill_graph import SkillGraphContext
from skill_gap_system.parsing.resume_parser import build_parsed_resume


def graph():
    return SkillGraphContext.from_records(
        [{"key": k, "label": k} for k in ("core", "python", "django", "git")],
        [{"source": "core", "target": "python", "required_level": 1},
         {"source": "python", "target": "django", "required_level": 3}])


class BatchEditingTests(unittest.TestCase):
    def test_independent_draft_edits_and_prerequisites(self):
        saved = {"git": 1}
        result = apply_batch_cascade(graph(), saved, {"django": 2, "git": 4})
        self.assertEqual(result.final_levels, {"git": 4, "django": 2, "python": 3, "core": 1})
        self.assertEqual(saved, {"git": 1})
        self.assertFalse(next(c for c in result.changes if c.skill == "python").is_direct)

    def test_click_order_does_not_change_result(self):
        a = apply_batch_cascade(graph(), {}, {"django": 2, "python": 4})
        b = apply_batch_cascade(graph(), {}, {"python": 4, "django": 2})
        self.assertEqual(a.final_levels, b.final_levels)
        self.assertEqual(a.final_levels["python"], 4)

    def test_contradictory_explicit_edits_rejected(self):
        with self.assertRaisesRegex(ValueError, "conflict"):
            apply_batch_cascade(graph(), {"core": 1, "python": 3, "django": 2}, {"python": 2, "django": 3})

    def test_lowering_preserves_existing_cascade_rule(self):
        result = apply_batch_cascade(graph(), {"core": 1, "python": 3, "django": 2}, {"python": 2})
        self.assertEqual(result.final_levels, {"core": 1, "python": 2})

    def test_removal_and_independent_raise(self):
        result = apply_batch_cascade(graph(), {"core": 1, "python": 3, "django": 2}, {"python": 0, "git": 2})
        self.assertEqual(result.final_levels, {"core": 1, "git": 2})

    def test_unknown_skill_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unknown"):
            apply_batch_cascade(graph(), {}, {"invented": 1})

    @patch("skill_gap_system.api.routers.analysis.skills.persist_employee_skill_changes")
    @patch("skill_gap_system.api.routers.analysis.skills.load_employee_skill_levels", return_value={"git": 2})
    def test_stale_baseline_never_writes(self, load, persist):
        body = BatchSkillLevelRequest(changes=[{"skill": "git", "level": 3}], expected_levels={"git": 1})
        with self.assertRaises(HTTPException) as error:
            batch_cascade_endpoint(body, graph(), "employee", object())
        self.assertEqual(error.exception.status_code, 409)
        persist.assert_not_called()

    @patch("skill_gap_system.api.routers.analysis.skills.persist_employee_skill_changes")
    @patch("skill_gap_system.api.routers.analysis.skills.load_employee_skill_levels", return_value={})
    def test_batch_persists_once_and_uses_authenticated_employee(self, load, persist):
        body = BatchSkillLevelRequest(changes=[{"skill": "git", "level": 3}, {"skill": "django", "level": 2}], expected_levels={})
        result = batch_cascade_endpoint(body, graph(), "authenticated-id", object())
        self.assertEqual(persist.call_count, 1)
        self.assertEqual(persist.call_args.args[1], "authenticated-id")
        self.assertEqual(result.final_levels["django"], 2)


class HighlightParsingTests(unittest.TestCase):
    def test_compact_highlights_cap_and_legacy_mapping(self):
        items = [{"type": kind, "title": str(i), "description": "word " * 50} for i, kind in enumerate(["publication", "award", "achievement", "award"])]
        resume = build_parsed_resume("emp", "", {"highlights": items, "skills": [{"label": "Python", "evidence": ["Python"]}]})
        self.assertEqual([len(resume.publications), len(resume.awards), len(resume.achievements)], [1, 1, 1])
        self.assertEqual(len(resume.publications[0].summary.split()), 30)
        self.assertEqual(resume.skills[0].label, "Python")

    def test_absent_highlights_empty(self):
        resume = build_parsed_resume("emp", "", {"highlights": []})
        self.assertEqual(resume.publications + resume.awards + resume.achievements, [])

    def test_old_cached_parser_payload_is_readable(self):
        resume = build_parsed_resume("emp", "", {"awards": [{"title": "Existing", "issuer": "Company"}]})
        self.assertEqual(resume.awards[0].issuer, "Company")

    def test_duplicate_titles_and_invalid_types_are_ignored(self):
        resume = build_parsed_resume("emp", "", {"highlights": [
            {"title": "Same", "type": "award"}, {"title": "same", "type": "award"},
            {"title": "Bad", "type": "unknown"}]})
        self.assertEqual(len(resume.awards), 1)
        self.assertEqual(resume.achievements, [])

if __name__ == "__main__":
    unittest.main()
