"""A fake provider with no network calls, for unit tests and offline dev.

Not referenced by config/llm_providers.yaml by default. Wire it in manually
(see tests) when you want to exercise the registry/client/application code
without hitting any real API or needing an internet connection.
"""
from __future__ import annotations

from skill_gap_system.shared.llm.base import BaseLLMProvider, LLMResponse, Message


class MockProvider(BaseLLMProvider):
    adapter_name = "mock"

    def __init__(self, provider_name: str = "mock", canned_response: str | None = None,
                 fail_with: Exception | None = None):
        self.provider_name = provider_name
        self.canned_response = canned_response
        self.fail_with = fail_with
        self.calls: list[dict] = []

    async def complete(
        self,
        *,
        model: str,
        messages: list[Message],
        api_key: str,
        temperature: float,
        max_tokens: int,
        timeout_seconds: float,
    ) -> LLMResponse:
        self.calls.append({"model": model, "messages": messages, "api_key": api_key})
        if self.fail_with is not None:
            raise self.fail_with
        text = self.canned_response if self.canned_response is not None else "{}"
        return LLMResponse(text=text, provider=self.provider_name, model=model, usage={}, raw={})
