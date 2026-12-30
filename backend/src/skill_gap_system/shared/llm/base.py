"""Core types every LLM provider adapter speaks.

Any new provider adapter (e.g. for a future free provider) only needs to
implement `BaseLLMProvider.complete()` and return an `LLMResponse`. Nothing
above this layer (registry, client, key pool, application code) needs to know
provider-specific details.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Literal

Role = Literal["system", "user", "assistant"]


@dataclass
class Message:
    role: Role
    content: str

    def to_dict(self) -> dict:
        return {"role": self.role, "content": self.content}


@dataclass
class LLMResponse:
    text: str
    provider: str
    model: str
    usage: dict[str, Any] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Exceptions - the client uses these to decide whether to retry the same
# model, fall over to the next configured model, or give up entirely.
# ---------------------------------------------------------------------------
class LLMError(Exception):
    """Base class for all LLM-layer errors."""


class RateLimitError(LLMError):
    """The provider returned a 429 (or equivalent). The key should be
    benched for a cooldown period and another key/provider tried."""

    def __init__(self, message: str, retry_after_seconds: float | None = None):
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class AuthError(LLMError):
    """The key is invalid/expired (401/403). Do not retry this key."""


class ProviderError(LLMError):
    """Transient provider-side failure (5xx, timeout, malformed response)."""


class NoAvailableKeyError(LLMError):
    """The provider has no usable API key configured (missing or empty
    *_API_KEY environment variable)."""


def _short_provider_reason(exc: Exception) -> str:
    """Collapse a raw provider error into one human-readable phrase so the
    surfaced message is readable in the UI instead of a log dump."""
    text = str(exc)
    lowered = text.lower()
    if "413" in lowered or "too large" in lowered:
        return "request too large for the model's token limit, try a smaller file"
    if "rate limited" in lowered or "429" in lowered:
        return "rate limited"
    if "temporarily unavailable" in lowered or "503" in lowered or "high load" in lowered:
        return "temporarily unavailable"
    if "timed out" in lowered or "timeout" in lowered:
        return "timed out"
    if "auth error" in lowered or "401" in lowered or "403" in lowered:
        return "invalid or unauthorized API key"
    if "empty completion" in lowered:
        return "model returned an empty response"
    return text[:90]


class AllProvidersExhaustedError(LLMError):
    """Every provider/model configured for a task failed.

    The message shown to users is a compact, readable summary per provider;
    the full underlying errors stay in ``attempts`` (and are logged) for
    debugging.
    """

    def __init__(self, task: str, attempts: list[tuple[str, str, Exception]]):
        self.task = task
        self.attempts = attempts
        if not attempts:
            # Nothing to try: the task has no model assigned at all. This is
            # a configuration gap, not a transient failure, so say where to
            # fix it instead of "try again in a few minutes".
            from skill_gap_system.shared.llm.registry import task_label

            super().__init__(
                f"No AI model is serving '{task_label(task)}' right now. "
                "Please try again later or contact your administrator."
            )
            return
        # One entry per provider/model: the last failure reason wins, since
        # earlier attempts for the same model are retries.
        reason_by_provider: dict[str, str] = {}
        for provider, model, exc in attempts:
            reason_by_provider[f"{provider}/{model}"] = _short_provider_reason(exc)
        summary = "; ".join(
            f"{provider} ({reason})" for provider, reason in reason_by_provider.items()
        )
        super().__init__(
            f"No LLM provider could process the request ({summary}). "
            "This is usually temporary, try again in a few minutes."
        )


class BaseLLMProvider(ABC):
    """Stateless HTTP adapter for one provider's chat-completion API.

    Stateless w.r.t. API keys on purpose: the LLMClient/registry resolve the
    provider's single API key at build time and pass it in explicitly. This
    keeps credential logic entirely out of the provider adapters.
    """

    adapter_name: str = "base"

    @abstractmethod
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
        """Send a chat-completion request. Must raise RateLimitError,
        AuthError, or ProviderError on failure - never a bare/generic
        exception - so the caller can decide how to react."""
        raise NotImplementedError
