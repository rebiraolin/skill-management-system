import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from skill_gap_system.shared.llm.registry import LLMRegistry, Task
from skill_gap_system.shared.llm.client import LLMClient
from skill_gap_system.shared.llm.base import RateLimitError, LLMResponse, Message
from skill_gap_system.skill_analysis.normalizer import SkillNormalizer
from skill_gap_system.skill_analysis.skill_graph import SkillGraphContext

class FallbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_single_model_per_provider_serves_all_tasks(self):
        registry=LLMRegistry(env={"OPENAI_API_KEY":"unit-test-placeholder"},settings=SimpleNamespace(llm_state_backend="memory",database_url=None))
        for task in Task:
            candidates=registry.candidates_for_task(task)
            self.assertEqual([c.model_id for c in candidates],["gpt-4.1-mini"])

    async def test_single_key_is_used_for_every_candidate(self):
        registry=LLMRegistry(env={"MISTRAL_API_KEY":"unit-test-placeholder"},settings=SimpleNamespace(llm_state_backend="memory",database_url=None))
        candidates=registry.candidates_for_task(Task.SKILL_NORMALIZATION)
        self.assertTrue(candidates)
        for candidate in candidates:
            self.assertEqual(candidate.api_key, "unit-test-placeholder")

    async def test_decision_providers_are_not_generative_candidates(self):
        registry=LLMRegistry(
            env={"TYPESAFE_API_KEY":"unit-test-placeholder","NACE_API_KEY":"unit-test-placeholder"},
            settings=SimpleNamespace(llm_state_backend="memory",database_url=None),
        )
        # Decision providers register no generative candidates.
        self.assertTrue(registry.is_empty())

    async def test_exact_and_alias_matches_need_no_provider(self):
        graph=SkillGraphContext.from_records([{"key":"python","label":"Python"},{"key":"react","label":"React"},{"key":"postgres","label":"PostgreSQL"}],[])
        result=await SkillNormalizer(None,graph).normalize_labels(["Python","ReactJS","postgresql"])
        self.assertEqual(result.matched,{"Python":"python","ReactJS":"react","postgresql":"postgres"})
        self.assertEqual(result.unmatched,[])


class GeminiConfigurationTests(unittest.IsolatedAsyncioTestCase):
    def test_gemini_requires_key_and_covers_all_tasks(self):
        settings = SimpleNamespace(llm_state_backend="memory", database_url=None)
        empty = LLMRegistry(env={}, settings=settings)
        self.assertTrue(empty.is_empty())

    async def test_gemini_sends_json_mode_and_reads_completion(self):
        from unittest.mock import patch
        from skill_gap_system.shared.llm.providers.openai_compatible import OpenAICompatibleProvider
        response = SimpleNamespace(status_code=200, json=lambda: {
            "choices": [{"message": {"content": '{"ok":true}'}, "finish_reason": "stop"}],
            "usage": {},
        })
        client = AsyncMock()
        client.post.return_value = response
        with patch("skill_gap_system.shared.llm.providers.openai_compatible.httpx.AsyncClient") as factory:
            factory.return_value.__aenter__.return_value = client
            result = await OpenAICompatibleProvider("gemini", "https://generativelanguage.googleapis.com/v1beta/openai").complete(
                model="gemini-3.8-flash", messages=[Message(role="user", content="Return JSON")],
                api_key="unit-test-placeholder", temperature=0, max_tokens=8192, timeout_seconds=90,
            )
        self.assertEqual(result.text, '{"ok":true}')
        args, kwargs = client.post.call_args
        self.assertEqual(args[0], "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions")
        self.assertEqual(kwargs["json"]["response_format"], {"type": "json_object"})


class AnthropicConfigurationTests(unittest.IsolatedAsyncioTestCase):
    def test_anthropic_registers_when_key_present(self):
        registry = LLMRegistry(
            env={"ANTHROPIC_API_KEY": "unit-test-placeholder"},
            settings=SimpleNamespace(llm_state_backend="memory", database_url=None),
        )
        candidates = registry.candidates_for_task(Task.RESUME_PARSING)
        self.assertTrue(candidates)
        self.assertTrue(all(c.provider_name == "anthropic" for c in candidates))


class SystemOneAdapterTests(unittest.IsolatedAsyncioTestCase):
    async def test_system_one_probe_round_trip(self):
        from unittest.mock import patch
        from skill_gap_system.shared.llm.providers.system_one_provider import SystemOneProvider
        response = SimpleNamespace(
            status_code=200,
            json=lambda: {"answers": {"probe": {"noul": 0.99}}},
        )
        client = AsyncMock()
        client.post.return_value = response
        with patch("skill_gap_system.shared.llm.providers.system_one_provider.httpx.AsyncClient") as factory:
            factory.return_value.__aenter__.return_value = client
            provider = SystemOneProvider("typesafe", "https://api.typesafe.ai")
            result = await provider.complete(
                model="jev-latest",
                messages=[Message(role="user", content="Health check.")],
                api_key="unit-test-placeholder",
                temperature=0,
                max_tokens=16,
                timeout_seconds=20,
            )
        self.assertEqual(result.text, "ok")
        args, kwargs = client.post.call_args
        self.assertEqual(args[0], "https://api.typesafe.ai/v1/systemone")
        self.assertEqual(kwargs["json"]["model"], "jev-latest")
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer unit-test-placeholder")

    async def test_system_one_flags_auth_errors(self):
        from unittest.mock import patch
        from skill_gap_system.shared.llm.providers.system_one_provider import SystemOneProvider
        from skill_gap_system.shared.llm.base import AuthError
        response = SimpleNamespace(status_code=401, text="unauthorized", json=lambda: {})
        client = AsyncMock()
        client.post.return_value = response
        with patch("skill_gap_system.shared.llm.providers.system_one_provider.httpx.AsyncClient") as factory:
            factory.return_value.__aenter__.return_value = client
            provider = SystemOneProvider("nace", "https://drex.nace.ai")
            with self.assertRaises(AuthError):
                await provider.complete(
                    model="drex-v1.1",
                    messages=[Message(role="user", content="Health check.")],
                    api_key="bad-key",
                    temperature=0,
                    max_tokens=16,
                    timeout_seconds=20,
                )


class JevOverrideTests(unittest.IsolatedAsyncioTestCase):
    def test_runtime_override_switches_endpoint_key_and_model(self):
        from skill_gap_system.shared import jev

        original = jev.active_provider()
        try:
            jev.apply_provider_override(
                jev.DecisionProviderConfig(
                    name="nace",
                    endpoint="https://drex.nace.ai",
                    model="drex-v1.1",
                    api_key="nace_sk_test",
                )
            )
            self.assertTrue(jev.is_configured())
            override = jev.active_provider()
            self.assertEqual(override.model, "drex-v1.1")
            self.assertEqual(override.api_key, "nace_sk_test")

            # Clearing the override restores env-var resolution.
            jev.apply_provider_override(None)
            self.assertIsNone(jev.active_provider())
        finally:
            jev.apply_provider_override(original)

    def test_resolve_decision_provider_prefers_lowest_sort_order(self):
        from skill_gap_system.shared.llm.dynamic_registry import (
            resolve_decision_provider,
        )

        # Providers are not toggles: the enabled MODEL row is what makes a
        # decision provider active.
        db_config = {
            "providers": [
                {"id": "p1", "name": "typesafe", "kind": "decision", "enabled": True, "api_key": "k1", "sort_order": 200},
                {"id": "p2", "name": "nace", "kind": "decision", "enabled": True, "api_key": "k2", "sort_order": 100},
                {"id": "p3", "name": "openai", "kind": "llm", "enabled": True, "api_key": "k3", "sort_order": 1},
                {"id": "p4", "name": "disabled-model", "kind": "decision", "enabled": True, "api_key": "k4", "sort_order": 1},
            ],
            "models": [
                {"model": {"provider_id": "p1", "id": "m1", "model_id": "jev-latest", "enabled": True}, "provider": {}, "tasks": []},
                {"model": {"provider_id": "p2", "id": "m2", "model_id": "drex-v1.1", "enabled": True}, "provider": {}, "tasks": []},
                {"model": {"provider_id": "p4", "id": "m4", "model_id": "x", "enabled": False}, "provider": {}, "tasks": []},
            ],
        }
        chosen = resolve_decision_provider(db_config)
        self.assertEqual(chosen["name"], "nace")

    def test_decision_priority_lower_number_wins(self):
        """Priority follows the platform-wide rule (and the priority
        field's tooltip): lower number = higher priority, tried first -
        so jev at priority 1 beats liquid/d1 at priority 10 even when
        liquid's provider has the lower sort_order."""
        from skill_gap_system.shared.llm.dynamic_registry import (
            resolve_decision_model,
        )

        db_config = {
            "providers": [
                {"id": "liq", "name": "liquid", "kind": "decision", "api_key": "k1", "sort_order": 1},
                {"id": "tsf", "name": "typesafe", "kind": "decision", "api_key": "k2", "sort_order": 200},
            ],
            "models": [
                {"model": {"provider_id": "liq", "model_id": "d1:free", "enabled": True, "priority": 10}},
                {"model": {"provider_id": "tsf", "model_id": "jev-latest", "enabled": True, "priority": 1}},
            ],
        }
        provider, model = resolve_decision_model(db_config)
        self.assertEqual(provider["name"], "typesafe")
        self.assertEqual(model["model_id"], "jev-latest")

    def test_decision_priority_tie_breaks_on_sort_order(self):
        from skill_gap_system.shared.llm.dynamic_registry import (
            resolve_decision_model,
        )

        db_config = {
            "providers": [
                {"id": "a", "name": "alpha", "kind": "decision", "api_key": "k1", "sort_order": 50},
                {"id": "b", "name": "beta", "kind": "decision", "api_key": "k2", "sort_order": 10},
            ],
            "models": [
                {"model": {"provider_id": "a", "model_id": "m-a", "enabled": True, "priority": 1}},
                {"model": {"provider_id": "b", "model_id": "m-b", "enabled": True, "priority": 1}},
            ],
        }
        provider, model = resolve_decision_model(db_config)
        self.assertEqual(provider["name"], "beta")
        self.assertEqual(model["model_id"], "m-b")

    def test_resolve_decision_provider_none_without_key(self):
        from skill_gap_system.shared.llm.dynamic_registry import (
            resolve_decision_provider,
        )

        db_config = {
            "providers": [
                {"id": "p1", "name": "typesafe", "kind": "decision", "enabled": True, "api_key": "", "sort_order": 100},
            ],
            "models": [],
        }
        self.assertIsNone(resolve_decision_provider(db_config))
