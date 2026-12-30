import unittest
from types import SimpleNamespace

from skill_gap_system.skill_analysis.cascade import CascadeChange
from skill_gap_system.supabase_store import (
    fetch_all_rows,
    load_employee_skill_levels,
    load_skill_graph,
    persist_employee_skill_changes,
    persist_resume_assessments,
)


class FakeQuery:
    def __init__(self, rows):
        self.rows = rows
        self.start = 0
        self.end = len(rows) - 1

    def select(self, _columns):
        return self

    def range(self, start, end):
        self.start = start
        self.end = end
        return self

    def execute(self):
        return SimpleNamespace(data=self.rows[self.start : self.end + 1])


class FakeClient:
    def __init__(self, tables):
        self.tables = tables

    def table(self, name):
        return FakeQuery(self.tables[name])


class RecordingQuery:
    def __init__(self, client, table):
        self.client = client
        self.table = table
        self.mode = "select"
        self.filters = {}
        self.start = 0
        self.end = 999
        self.payload = None

    def select(self, _columns):
        self.mode = "select"
        return self

    def range(self, start, end):
        self.start, self.end = start, end
        return self

    def eq(self, column, value):
        self.filters[column] = value
        return self

    def in_(self, column, values):
        self.filters[column] = list(values)
        return self

    def upsert(self, payload, on_conflict):
        self.mode = "upsert"
        self.payload = payload
        self.on_conflict = on_conflict
        return self

    def delete(self):
        self.mode = "delete"
        return self

    def execute(self):
        if self.mode == "select":
            rows = self.client.tables[self.table]
            for column, value in self.filters.items():
                rows = [row for row in rows if row[column] == value]
            return SimpleNamespace(data=rows[self.start : self.end + 1])

        self.client.operations.append(
            {
                "mode": self.mode,
                "table": self.table,
                "payload": self.payload,
                "filters": self.filters,
                "on_conflict": getattr(self, "on_conflict", None),
            }
        )
        return SimpleNamespace(data=[])


class RecordingClient:
    def __init__(self, tables):
        self.tables = tables
        self.operations = []

    def table(self, name):
        return RecordingQuery(self, name)


class SupabaseGraphLoaderTests(unittest.TestCase):
    def test_fetch_all_rows_paginates_past_supabase_default_page(self):
        rows = [{"id": index} for index in range(1005)]
        client = FakeClient({"items": rows})

        self.assertEqual(len(fetch_all_rows(client, "items", "id")), 1005)

    def test_database_rows_preserve_api_graph_shape(self):
        client = FakeClient(
            {
                "skills": [
                    {
                        "id": "uuid-core",
                        "skill_key": "core",
                        "label": "Core",
                        "category": "Fundamentals",
                    },
                    {
                        "id": "uuid-python",
                        "skill_key": "python",
                        "label": "Python",
                        "category": "Languages",
                    },
                ],
                "skill_links": [
                    {
                        "source_skill_id": "uuid-core",
                        "target_skill_id": "uuid-python",
                        "kind": "requires",
                        "required_level": 2,
                    }
                ],
            }
        )

        graph = load_skill_graph(client)
        payload = graph.to_dict()

        self.assertEqual(graph.label("python"), "Python")
        self.assertEqual(graph.category_by_key["core"], "Fundamentals")
        self.assertEqual(graph.link_required_level("core", "python"), 2)
        self.assertEqual(
            payload["links"],
            [
                {
                    "source": "core",
                    "target": "python",
                    "kind": "requires",
                    "required_level": 2,
                }
            ],
        )

    def test_employee_levels_are_loaded_by_skill_key(self):
        client = RecordingClient(
            {
                "skills": [
                    {"id": "uuid-python", "skill_key": "python"},
                    {"id": "uuid-sql", "skill_key": "sql"},
                ],
                "employee_skills": [
                    {
                        "employee_id": "employee-a",
                        "skill_id": "uuid-python",
                        "level": 3,
                    },
                    {
                        "employee_id": "employee-b",
                        "skill_id": "uuid-sql",
                        "level": 5,
                    },
                ],
            }
        )

        self.assertEqual(
            load_employee_skill_levels(client, "employee-a"),
            {"python": 3},
        )

    def test_cascade_diff_upserts_positive_levels_and_deletes_zero(self):
        client = RecordingClient(
            {
                "skills": [
                    {"id": "uuid-python", "skill_key": "python"},
                    {"id": "uuid-sql", "skill_key": "sql"},
                ]
            }
        )
        changes = [
            CascadeChange("python", 4, 2, True, "user set skill level"),
            CascadeChange("sql", 0, 1, False, "prerequisite removed"),
        ]

        persist_employee_skill_changes(client, "employee-a", changes)

        self.assertEqual(client.operations[0]["mode"], "upsert")
        self.assertEqual(
            client.operations[0]["payload"],
            [
                {
                    "employee_id": "employee-a",
                    "skill_id": "uuid-python",
                    "level": 4,
                    "source": "self_assessed",
                }
            ],
        )
        self.assertEqual(client.operations[1]["mode"], "delete")
        self.assertEqual(
            client.operations[1]["filters"],
            {"employee_id": "employee-a", "skill_id": ["uuid-sql"]},
        )

    def test_resume_assessments_skip_zero_and_deduplicate_highest_level(self):
        client = RecordingClient(
            {
                "employee_skills": [],
                "skills": [
                    {"id": "uuid-python", "skill_key": "python"},
                    {"id": "uuid-sql", "skill_key": "sql"},
                ]
            }
        )
        assessments = [
            SimpleNamespace(skill="python", level=2),
            SimpleNamespace(skill="python", level=4),
            SimpleNamespace(skill="sql", level=0),
        ]

        levels = persist_resume_assessments(client, "employee-a", assessments)

        self.assertEqual(levels, {"python": 4})
        self.assertEqual(
            client.operations[0]["payload"],
            [
                {
                    "employee_id": "employee-a",
                    "skill_id": "uuid-python",
                    "level": 4,
                    "source": "resume",
                }
            ],
        )


if __name__ == "__main__":
    unittest.main()
