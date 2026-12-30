"""Cross-language cascade contract.

`shared/fixtures/cascade_cases.json` is the single source of truth for how a
skill-level edit cascades: the backend (`skill_analysis/cascade.py`) is what
gets persisted, the frontend (`lib/cascadePreview.js`) is what the employee
sees before saving. If the two drift, the preview lies. This suite pins the
backend side; `frontend/src/lib/cascadeContract.test.js` pins the frontend
side, both against the same file - so a behavior change is made in one place
and fails on the side that was not updated.
"""
import json
import unittest
from pathlib import Path

from skill_gap_system.skill_analysis.cascade import apply_batch_cascade, apply_cascade
from skill_gap_system.skill_analysis.skill_graph import SkillGraphContext

FIXTURE_PATH = (
    Path(__file__).resolve().parents[2] / "shared" / "fixtures" / "cascade_cases.json"
)


def load_fixture() -> dict:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


class CascadeContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = load_fixture()
        graph = cls.fixture["graph"]
        cls.graph = SkillGraphContext.from_records(
            graph["nodes"], graph["links"], graph.get("aspects")
        )

    def test_graph_matches_fixture_topology(self):
        # Both runners order edits topologically; if the fixture's declared
        # order ever diverges from the real graph, batch results would differ
        # for reasons unrelated to cascade logic.
        self.assertEqual(list(self.graph.topo_order()), self.fixture["graph"]["topo_order"])

    def test_single_edit_cascade(self):
        for case in self.fixture["single_cases"]:
            with self.subTest(case["name"]):
                result = apply_cascade(
                    self.graph, case["levels"], case["skill"], case["new_level"]
                )
                self.assertEqual(result.final_levels, case["expect_final"])
                changes = {
                    change.skill: {
                        "new_level": change.new_level,
                        "is_direct": change.is_direct,
                    }
                    for change in result.changes
                }
                self.assertEqual(changes, case["expect_changes"])
                for untouched in case.get("expect_untouched", []):
                    self.assertNotIn(untouched, result.final_levels)

    def test_batch_draft_cascade(self):
        for case in self.fixture["batch_cases"]:
            with self.subTest(case["name"]):
                conflicts = case["expect_conflicts"]
                if not conflicts:
                    result = apply_batch_cascade(
                        self.graph, case["levels"], case["edits"]
                    )
                    self.assertEqual(result.final_levels, case["expect_final"])
                else:
                    # The backend refuses to save a contradictory draft; the
                    # frontend reports the same contradiction as `conflicts`.
                    with self.assertRaises(ValueError) as error:
                        apply_batch_cascade(self.graph, case["levels"], case["edits"])
                    message = str(error.exception)
                    for conflict in conflicts:
                        label = self.graph.label(conflict["skill"])
                        self.assertIn(label, message)

    def test_invalid_drafts_are_rejected(self):
        for case in self.fixture["invalid_cases"]:
            with self.subTest(case["name"]):
                with self.assertRaises(ValueError) as error:
                    apply_batch_cascade(self.graph, case["levels"], case["edits"])
                self.assertIn(case["expect_error_contains"], str(error.exception))


if __name__ == "__main__":
    unittest.main()
