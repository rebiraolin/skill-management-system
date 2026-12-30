"""Gates that decide whether the AI layer is allowed to run.

Regression cover for the admin-driven on/off switches: disabling models in
the AI settings must really disable them (no silent env-var or YAML
resurrection), and a pipeline task with no model assigned must fail with an
actionable message instead of a generic 500.
"""
from __future__ import annotations

import unittest

from fastapi import HTTPException

from skill_gap_system.api.routers.analysis.common import (
    require_decision_model,
    require_generative_tasks,
)
from skill_gap_system.config import Settings
from skill_gap_system.shared import jev
from skill_gap_system.shared.llm.base import AllProvidersExhaustedError
from skill_gap_system.shared.llm.dynamic_registry import (
    DynamicLLMConfig,
    apply_decision_provider,
    build_registry_from_db,
    resolve_decision_provider,
)
from skill_gap_system.shared.llm.registry import Task, task_label


def _provider(**overrides):
    row = {
        "id": "p1",
        "name": "nace",
        "kind": "decision",
        "enabled": True,
        "api_key": "nace_sk_test",
        "base_url": "https://drex.nace.ai",
        "adapter": "system_one",
        "sort_order": 100,
    }
    row.update(overrides)
    return row


def _entry(provider, **model_overrides):
    model = {
        "id": "m1",
        "provider_id": provider["id"],
        "model_id": "drex-v1.1",
        "kind": "decision",
        "enabled": True,
        "priority": 1,
    }
    model.update(model_overrides)
    return {"model": model, "provider": provider, "tasks": []}


class DecisionProviderGatingTests(unittest.TestCase):
    def tearDown(self):
        # Leave the process-global switch where the rest of the suite wants it.
        jev.set_db_authoritative(False)
        jev.apply_provider_override(None)

    def test_disabled_decision_model_is_not_active(self):
        provider = _provider()
        config = {
            "providers": [provider],
            "models": [_entry(provider, enabled=False)],
            "flags": {},
        }
        self.assertIsNone(resolve_decision_provider(config))
        self.assertIsNone(apply_decision_provider(config))

    def test_jev_platform_setting_disables_decision(self):
        config = {
            "providers": [_provider()],
            "models": [_entry(_provider())],
            "flags": {"jev_enabled": "false"},
        }
        self.assertIsNone(resolve_decision_provider(config))
        self.assertIsNone(apply_decision_provider(config))
        self.assertIsNone(jev.active_provider())

    def test_enabled_decision_provider_becomes_the_override(self):
        provider = _provider()
        config = {"providers": [provider], "models": [_entry(provider)], "flags": {}}
        chosen = apply_decision_provider(config)
        self.assertIsNotNone(chosen)
        active = jev.active_provider()
        self.assertEqual(active.model, "drex-v1.1")
        self.assertTrue(jev.is_configured())

    def test_db_state_wins_over_the_env_key(self):
        """Once the admin database holds a keyed decision provider, turning
        everything off must disable Jev instead of falling back to
        TYPESAFE_API_KEY in .env."""
        with self.settings_env():
            self.assertTrue(jev.is_configured(), "env bootstrap expected")
            config = {
                "providers": [_provider(enabled=False)],
                "models": [_entry(_provider(enabled=False), enabled=False)],
                "flags": {},
            }
            apply_decision_provider(config)
            self.assertTrue(jev.db_authoritative())
            self.assertIsNone(jev.active_provider())
            self.assertFalse(jev.is_configured())

    def test_env_fallback_survives_without_any_keyed_decision_provider(self):
        with self.settings_env():
            config = {
                "providers": [_provider(api_key="")],
                "models": [_entry(_provider(api_key=""), enabled=False)],
                "flags": {},
            }
            apply_decision_provider(config)
            self.assertFalse(jev.db_authoritative())
            self.assertTrue(jev.is_configured())

    @staticmethod
    def settings_env():
        import os
        from unittest.mock import patch

        return patch.dict(os.environ, {"TYPESAFE_API_KEY": "ts-test-key"})


class RegistryGatingTests(unittest.TestCase):
    def test_disabled_model_contributes_no_candidates(self):
        provider = {
            "id": "prov",
            "name": "mistral",
            "kind": "llm",
            "api_key": "key",
            "adapter": "openai_compatible",
            "base_url": "https://api.mistral.ai/v1",
        }
        model = {
            "id": "m",
            "provider_id": "prov",
            "model_id": "ministral-8b",
            "kind": "llm",
            "enabled": True,
            "priority": 1,
        }
        config = {
            "providers": [provider],
            "models": [
                {
                    "model": {**model, "enabled": False},
                    "provider": provider,
                    "tasks": [{"task": "resume_parsing"}],
                }
            ],
            "flags": {},
        }
        registry = build_registry_from_db(config)
        self.assertTrue(registry.is_empty())
        self.assertEqual(registry.candidates_for_task(Task.RESUME_PARSING), [])

    def test_empty_registry_is_reflected_by_is_empty(self):
        """A model that serves no task must not read as 'configured': the
        first request would only fail with 'no candidate'."""
        provider = {
            "id": "prov",
            "name": "mistral",
            "kind": "llm",
            "enabled": True,
            "api_key": "key",
            "adapter": "openai_compatible",
            "base_url": "https://api.mistral.ai/v1",
        }
        model = {
            "id": "m",
            "provider_id": "prov",
            "model_id": "ministral-8b",
            "kind": "llm",
            "enabled": True,
            "priority": 1,
        }
        config = {
            "providers": [provider],
            "models": [{"model": model, "provider": provider, "tasks": []}],
            "flags": {},
        }
        self.assertTrue(build_registry_from_db(config).is_empty())


class _Table:
    def __init__(self, data):
        self._data = data

    def select(self, *_args, **_kwargs):
        return self

    def in_(self, *_args, **_kwargs):
        return self

    def limit(self, *_args, **_kwargs):
        return self

    def execute(self):
        class _Result:
            data = self._data

        return _Result()


class _Client:
    """Minimal stand-in for the Supabase service client."""

    def __init__(self, providers, models, tasks, flags=None):
        self.tables = {
            "llm_providers": providers,
            "llm_models": models,
            "llm_model_tasks": tasks,
            "platform_settings": [
                {"key": key, "value": value} for key, value in (flags or {}).items()
            ],
        }

    def table(self, name):
        if name not in self.tables:
            raise KeyError(name)
        return _Table(self.tables[name])


class DynamicConfigFallbackTests(unittest.TestCase):
    """The admin database wins once providers exist: an empty registry there
    means 'routing is off on purpose', never 'fall back to the YAML'."""

    def _config(self, client):
        dynamic = DynamicLLMConfig(Settings())
        dynamic._supabase_client = lambda: client
        return dynamic

    def test_seeded_but_unwired_providers_do_not_resurrect_yaml(self):
        provider = {
            "id": "prov",
            "name": "mistral",
            "kind": "llm",
            "enabled": True,
            "api_key": "key",
            "adapter": "openai_compatible",
            "base_url": "https://api.mistral.ai/v1",
        }
        model = {
            "id": "m",
            "provider_id": "prov",
            "model_id": "ministral-8b",
            "kind": "llm",
            "enabled": False,
            "priority": 1,
        }
        client = _Client(
            providers=[provider],
            models=[model],
            tasks=[],
            flags={"jev_enabled": "true"},
        )
        registry = self._config(client).get_registry()
        self.assertTrue(registry.is_empty())
        self.assertEqual(
            self._config(client).status_summary()["source"], "database"
        )

    def test_missing_tables_fall_back_to_the_yaml_bootstrap(self):
        class _BrokenClient:
            def table(self, _name):
                raise RuntimeError("relation does not exist")

        registry = self._config(_BrokenClient()).get_registry()
        self.assertIsNotNone(registry)
        # The shipped YAML is the only source left once the tables cannot be
        # read; this must be the YAML path, not a (nonexistent) DB config.
        self.assertEqual(
            self._config(_BrokenClient()).status_summary()["source"], "yaml"
        )


class PreflightMessageTests(unittest.TestCase):
    def test_admin_gets_the_where_to_fix_it_detail(self):
        with self.assertRaises(HTTPException) as ctx:
            require_generative_tasks(
                None,
                [Task.RESUME_PARSING, Task.PII_VERIFICATION],
                feature="Resume parsing",
                audience="admin",
            )
        self.assertEqual(ctx.exception.status_code, 503)
        detail = ctx.exception.detail
        self.assertIn("Resume parsing", detail)
        self.assertIn("PII verification", detail)
        self.assertIn("Admin → AI Models & Settings", detail)

    def test_employee_message_never_mentions_admin(self):
        """Employee-facing errors explain the state, never the admin fix."""
        with self.assertRaises(HTTPException) as ctx:
            require_generative_tasks(
                None,
                [Task.RESUME_PARSING, Task.PII_VERIFICATION],
                feature="Resume parsing",
            )
        detail = ctx.exception.detail
        self.assertEqual(ctx.exception.status_code, 503)
        self.assertIn("temporarily unavailable", detail)
        self.assertNotIn("Admin", detail)
        self.assertNotIn("AI settings", detail)

    def test_satisfied_tasks_pass(self):
        require_generative_tasks(object(), [Task.RESUME_PARSING], feature="X")

    def test_decision_model_message_differs_by_audience(self):
        from unittest.mock import patch

        with patch(
            "skill_gap_system.shared.jev.is_configured", return_value=False
        ):
            with self.assertRaises(HTTPException) as admin_ctx:
                require_decision_model(
                    feature="Skills only parsing", audience="admin"
                )
            with self.assertRaises(HTTPException) as employee_ctx:
                require_decision_model(feature="Skills only parsing")

        self.assertIn("decision model", admin_ctx.exception.detail)
        self.assertIn("Admin → AI Models & Settings", admin_ctx.exception.detail)
        self.assertIn("temporarily unavailable", employee_ctx.exception.detail)
        self.assertNotIn("Admin", employee_ctx.exception.detail)

    def test_task_labels_are_human_readable(self):
        self.assertEqual(task_label(Task.RESUME_PARSING), "Resume parsing")
        self.assertEqual(task_label("quiz_generation"), "Quiz generation")

    def test_exhausted_without_attempts_is_reported_as_unavailable(self):
        error = AllProvidersExhaustedError(Task.RESUME_PARSING.value, attempts=[])
        self.assertIn("No AI model is serving", str(error))
        self.assertNotIn("Admin", str(error))


if __name__ == "__main__":
    unittest.main()


class _JobQuery:
    """Enough of the Supabase builder for the pre-flight to reach its guard."""

    def __init__(self, rows, log):
        self._rows = rows
        self._log = log

    def select(self, *_args, **_kwargs):
        return self

    def eq(self, *_args, **_kwargs):
        return self

    def update(self, payload):
        self._log.append(("update", payload))
        return self

    def execute(self):
        class _Result:
            data = self._rows

        return _Result()


class _JobClient:
    def __init__(self, log):
        self._log = log

    def table(self, name):
        if name == "llm_parse_jobs":
            return _JobQuery(
                [
                    {
                        "id": "job",
                        "document_id": "doc",
                        "parse_type": "resume",
                        "status": "pending",
                        "parsed_employee_id": None,
                        "raw_response": None,
                    }
                ],
                self._log,
            )
        return _JobQuery(
            [
                {
                    "id": "doc",
                    "uploaded_by": "emp",
                    "file_name": "resume.txt",
                    "file_type": "resume",
                    "storage_path": "emp/resume.txt",
                }
            ],
            self._log,
        )


class ParsePreClaimGuardTests(unittest.IsolatedAsyncioTestCase):
    """A 503 must be raised BEFORE the job is claimed: claiming first would
    strand the row in "processing" and every retry would then 409."""

    async def test_full_parse_without_models_never_claims_the_job(self):
        from skill_gap_system.api.routers.analysis.parsing import (
            TriggerParseRequest,
            trigger_resume_parse,
        )
        from skill_gap_system.skill_analysis.skill_graph import SkillGraphContext

        graph = SkillGraphContext.from_records(
            [{"key": "python", "label": "Python"}], []
        )
        log: list = []
        with self.assertRaises(HTTPException) as ctx:
            await trigger_resume_parse(
                TriggerParseRequest(document_id="doc", llm_parse_job_id="job"),
                graph,
                None,
                "emp",
                _JobClient(log),
            )
        self.assertEqual(ctx.exception.status_code, 503)
        self.assertIn("temporarily unavailable", ctx.exception.detail)
        self.assertNotIn("Admin", ctx.exception.detail)
        self.assertEqual([entry for entry in log if entry[0] == "update"], [])

    async def test_skills_only_without_decision_model_never_claims(self):
        from unittest.mock import patch

        from skill_gap_system.api.routers.analysis.parsing import (
            TriggerParseRequest,
            trigger_resume_parse,
        )
        from skill_gap_system.skill_analysis.skill_graph import SkillGraphContext

        graph = SkillGraphContext.from_records(
            [{"key": "python", "label": "Python"}], []
        )
        log: list = []
        with patch(
            "skill_gap_system.shared.jev.is_configured", return_value=False
        ), self.assertRaises(HTTPException) as ctx:
            await trigger_resume_parse(
                TriggerParseRequest(
                    document_id="doc", llm_parse_job_id="job", skills_only=True
                ),
                graph,
                None,
                "emp",
                _JobClient(log),
            )
        self.assertEqual(ctx.exception.status_code, 503)
        self.assertIn("temporarily unavailable", ctx.exception.detail)
        self.assertNotIn("Admin", ctx.exception.detail)
        self.assertEqual([entry for entry in log if entry[0] == "update"], [])
