"""Tests for the DB-driven LLM registry (admin-managed configuration)."""
import unittest

from skill_gap_system.shared.llm.dynamic_registry import (
    build_registry_from_db,
    load_db_config,
)
from skill_gap_system.shared.llm.registry import Task


def _provider(**overrides):
    row = {
        "id": "prov-1",
        "name": "openai",
        "display_name": "OpenAI",
        "adapter": "openai_compatible",
        "base_url": "https://api.openai.com/v1",
        "api_key": "sk-test",
        "enabled": True,
    }
    row.update(overrides)
    return row


def _model(**overrides):
    row = {
        "id": "model-1",
        "provider_id": "prov-1",
        "model_id": "gpt-4.1-mini",
        "display_name": "GPT-4.1 mini",
        "kind": "llm",
        "max_tokens": 4096,
        "temperature": 0.2,
        "priority": 1,
        "enabled": True,
    }
    row.update(overrides)
    return row


class BuildRegistryTests(unittest.TestCase):
    def test_enabled_model_with_key_becomes_candidate(self):
        config = {
            "providers": [_provider()],
            "models": [
                {
                    "model": _model(),
                    "provider": _provider(),
                    "tasks": [{"task": "resume_parsing", "priority": 1}],
                }
            ],
        }
        registry = build_registry_from_db(config)
        candidates = registry.candidates_for_task(Task.RESUME_PARSING)
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0].model_id, "gpt-4.1-mini")
        self.assertEqual(candidates[0].api_key, "sk-test")

    def test_missing_key_skips_provider(self):
        config = {
            "providers": [_provider(api_key="")],
            "models": [
                {
                    "model": _model(),
                    "provider": _provider(api_key=""),
                    "tasks": [{"task": "resume_parsing", "priority": 1}],
                }
            ],
        }
        registry = build_registry_from_db(config)
        self.assertTrue(registry.is_empty())
        self.assertIn("openai", registry.skipped_providers)

    def test_disabled_model_is_not_candidate(self):
        config = {
            "providers": [_provider()],
            "models": [
                {
                    "model": _model(enabled=False),
                    "provider": _provider(),
                    "tasks": [{"task": "resume_parsing", "priority": 1}],
                }
            ],
        }
        registry = build_registry_from_db(config)
        self.assertTrue(registry.is_empty())

    def test_decision_models_never_serve_generative_tasks(self):
        config = {
            "providers": [_provider()],
            "models": [
                {
                    "model": _model(kind="decision"),
                    "provider": _provider(),
                    "tasks": [{"task": "resume_parsing", "priority": 1}],
                }
            ],
        }
        registry = build_registry_from_db(config)
        self.assertTrue(registry.is_empty())

    def test_priority_ordering_within_task(self):
        config = {
            "providers": [_provider()],
            "models": [
                {
                    "model": _model(id="m2", model_id="b", priority=5),
                    "provider": _provider(),
                    "tasks": [{"task": "quiz_generation", "priority": 5}],
                },
                {
                    "model": _model(id="m1", model_id="a", priority=2),
                    "provider": _provider(),
                    "tasks": [{"task": "quiz_generation", "priority": 2}],
                },
            ],
        }
        registry = build_registry_from_db(config)
        candidates = registry.candidates_for_task(Task.QUIZ_GENERATION)
        self.assertEqual([c.model_id for c in candidates], ["a", "b"])

    def test_unknown_task_assignment_is_dropped(self):
        config = {
            "providers": [_provider()],
            "models": [
                {
                    "model": _model(),
                    "provider": _provider(),
                    "tasks": [{"task": "not_a_real_task", "priority": 1}],
                }
            ],
        }
        registry = build_registry_from_db(config)
        # The model exists but serves no valid task, so no task routes to it.
        for task in Task:
            self.assertEqual(registry.candidates_for_task(task), [])


class LoadDbConfigTests(unittest.TestCase):
    def test_merges_provider_into_model_rows(self):
        class _Table:
            def __init__(self, data):
                self._data = data

            def select(self, *_):
                return self

            def execute(self):
                return type("R", (), {"data": self._data})()

        class _Client:
            def __init__(self):
                self.tables = {
                    "llm_providers": [_provider()],
                    "llm_models": [_model()],
                    "llm_model_tasks": [
                        {"model_id": "model-1", "task": "jd_parsing", "priority": 3}
                    ],
                }

            def table(self, name):
                return _Table(self.tables[name])

        config = load_db_config(_Client())
        self.assertEqual(len(config["models"]), 1)
        entry = config["models"][0]
        self.assertEqual(entry["provider"]["name"], "openai")
        self.assertEqual(entry["tasks"][0]["task"], "jd_parsing")


if __name__ == "__main__":
    unittest.main()
