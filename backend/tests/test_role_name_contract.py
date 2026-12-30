"""Role names stay role names, whatever shape the model answered in.

The contract: a JD's `title` (and a stored draft's `role_name`) is one line
of text. Models answer that field with an object (``{"text": "..."}``), with
the same object JSON-encoded as a string, or with the whole job description
- all three shipped as the role's name before.
"""
import json
import unittest

from skill_gap_system.api.routers.analysis.jd_preview import JdRoleDraft
from skill_gap_system.parsing.jd_parser import build_parsed_job
from skill_gap_system.parsing.models import ParsedJob

TITLE = "Senior Data Scientist"
JD_BODY = f"{TITLE}\n\nDepartment: Data\nWe're looking for a Senior Data..."

#: Every shape the model has been observed using for a string field.
SHAPES = [
    ("plain string", TITLE),
    ("object", {"text": TITLE}),
    ("json-encoded object", json.dumps({"text": JD_BODY})),
    ("whole document", JD_BODY),
]


class RoleNameContractTests(unittest.TestCase):
    def test_parsed_job_title_is_one_line(self):
        for name, raw in SHAPES:
            with self.subTest(shape=name):
                job = ParsedJob(job_id="job", title=raw)
                self.assertEqual(job.title, TITLE)

    def test_builder_title_is_one_line(self):
        for name, raw in SHAPES:
            with self.subTest(shape=name):
                job = build_parsed_job("job", JD_BODY, {"title": raw})
                self.assertEqual(job.title, TITLE)

    def test_stored_draft_role_name_is_cleaned(self):
        # Drafts cached before the parser was fixed still reach the editor.
        for name, raw in SHAPES:
            with self.subTest(shape=name):
                draft = JdRoleDraft(role_name=raw)
                self.assertEqual(draft.role_name, TITLE)


if __name__ == "__main__":
    unittest.main()
