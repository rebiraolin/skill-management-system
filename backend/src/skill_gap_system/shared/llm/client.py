"""LLMClient: the one object the rest of the codebase talks to.

Usage:
    registry = LLMRegistry()
    client = LLMClient(registry)
    response = await client.complete(task=Task.GROWTH_RANKING, messages=[...])

Behavior:
    For the requested task, walk the priority-ordered list of (provider,
    model) candidates. For each candidate, attempt the call with the
    provider's configured API key:
      - RateLimitError -> move to the next model (rate limits are
        provider-wide; retrying the same key immediately would fail again)
      - AuthError -> move to the next model (the key is bad; it won't
        start working mid-request)
      - ProviderError -> retry the same model up to `max_retries_per_key`
        times (transient 5xx/timeout), then move to the next model
    If every candidate fails, raise AllProvidersExhaustedError with the
    full attempt log for debugging.

    When a cache store is configured, the client first looks up a normalized
    request fingerprint and returns the cached response if present. On a
    successful uncached call, the response is stored back into the cache so
    repeated identical requests can skip provider calls entirely.
"""
from __future__ import annotations

import asyncio
import logging

from skill_gap_system.shared.llm.base import (
    AllProvidersExhaustedError,
    AuthError,
    LLMResponse,
    Message,
    NoAvailableKeyError,
    ProviderError,
    RateLimitError,
)
from skill_gap_system.shared.llm.registry import LLMRegistry, Task
from skill_gap_system.shared.llm.shared_state import LLMCacheStore, LLMRequestFingerprint

logger = logging.getLogger(__name__)


class LLMClient:
    def __init__(self, registry: LLMRegistry, cache: LLMCacheStore | None = None):
        self.registry = registry
        self.cache = cache

    async def complete(
        self,
        *,
        task: Task,
        messages: list[Message],
        temperature: float | None = None,
        max_tokens: int | None = None,
        excluded_models: set[tuple[str, str]] | None = None,
    ) -> LLMResponse:
        fingerprint = LLMRequestFingerprint(
            task=task.value,
            messages=[m.to_dict() for m in messages],
            temperature=temperature,
            max_tokens=max_tokens,
        )

        if self.cache is not None and not excluded_models:
            cached = self.cache.get(fingerprint)
            if cached is not None:
                return cached

        candidates = self.registry.candidates_for_task(task)
        if not candidates:
            raise AllProvidersExhaustedError(task.value, attempts=[])

        attempts: list[tuple[str, str, Exception]] = []

        for candidate in candidates:
            if (candidate.provider_name, candidate.model_id) in (excluded_models or set()):
                continue
            if not candidate.api_key:
                attempts.append(
                    (
                        candidate.provider_name,
                        candidate.model_id,
                        NoAvailableKeyError(
                            f"No API key configured for provider '{candidate.provider_name}'"
                        ),
                    )
                )
                continue

            for retry in range(candidate.max_retries_per_key + 1):
                try:
                    response = await candidate.provider.complete(
                        model=candidate.model_id,
                        messages=messages,
                        api_key=candidate.api_key,
                        temperature=temperature if temperature is not None else candidate.temperature,
                        max_tokens=max_tokens if max_tokens is not None else candidate.max_tokens,
                        timeout_seconds=candidate.request_timeout_seconds,
                    )
                    if self.cache is not None and not excluded_models:
                        self.cache.put(fingerprint, response)
                    return response
                except RateLimitError as e:
                    attempts.append((candidate.provider_name, candidate.model_id, e))
                    break  # rate limits don't clear on immediate retry; next model
                except AuthError as e:
                    attempts.append((candidate.provider_name, candidate.model_id, e))
                    break  # a bad key stays bad; next model
                except ProviderError as e:
                    attempts.append((candidate.provider_name, candidate.model_id, e))
                    if retry < candidate.max_retries_per_key:
                        await asyncio.sleep(min(2 ** retry, 5))
                        continue  # transient: retry same model
                    break  # give up on this model, try the next one

        raise AllProvidersExhaustedError(task.value, attempts)
