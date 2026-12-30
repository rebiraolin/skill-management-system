"""Adapter for any provider exposing an OpenAI-compatible
POST {base_url}/chat/completions endpoint.

This single class covers Groq, Mistral, SambaNova, llm7, OpenCode Zen, and
Kilo Code (per config/llm_providers.yaml) because they all speak
(approximately) the same request/response shape as OpenAI's Chat Completions
API. If a future free provider ALSO speaks this dialect, you only need to
add a block to the YAML config - no new Python code required.
"""
from __future__ import annotations

import httpx

from datetime import datetime
from email.utils import parsedate_to_datetime

from skill_gap_system.shared.llm.base import (
    BaseLLMProvider,
    LLMResponse,
    Message,
    ProviderError,
    RateLimitError,
    AuthError,
)


def _parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        try:
            dt = parsedate_to_datetime(value)
        except (TypeError, ValueError, IndexError):
            return None
        now = datetime.now(dt.tzinfo) if dt.tzinfo else datetime.utcnow()
        return max(0.0, (dt - now).total_seconds())


class OpenAICompatibleProvider(BaseLLMProvider):
    adapter_name = "openai_compatible"

    def __init__(self, provider_name: str, base_url: str):
        self.provider_name = provider_name
        self.base_url = base_url.rstrip("/")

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
        url = f"{self.base_url}/chat/completions"
        payload = {
            "model": model,
            "messages": [m.to_dict() for m in messages],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if self.provider_name == "groq" and model in {"openai/gpt-oss-120b", "openai/gpt-oss-20b"}:
            payload["reasoning_effort"] = "low"
        if self.provider_name == "gemini":
            payload["reasoning_effort"] = "low"
            payload["response_format"] = {"type": "json_object"}
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                resp = await client.post(url, json=payload, headers=headers)
        except httpx.TimeoutException as e:
            raise ProviderError(f"[{self.provider_name}] request timed out: {e}") from e
        except httpx.RequestError as e:
            raise ProviderError(f"[{self.provider_name}] network error: {e}") from e

        if resp.status_code == 429:
            retry_after = resp.headers.get("retry-after")
            raise RateLimitError(
                f"[{self.provider_name}] rate limited",
                retry_after_seconds=_parse_retry_after(retry_after),
            )
        if resp.status_code in (401, 403):
            raise AuthError(f"[{self.provider_name}] auth error: {resp.status_code} {resp.text[:300]}")
        if resp.status_code >= 500:
            raise ProviderError(f"[{self.provider_name}] server error: {resp.status_code} {resp.text[:300]}")
        if resp.status_code >= 400:
            # Most commonly a bad model id / malformed request - not a key
            # problem, so we surface it as a ProviderError (caller will try
            # the next model in the priority list, not bench the key).
            raise ProviderError(f"[{self.provider_name}] request error: {resp.status_code} {resp.text[:300]}")

        try:
            data = resp.json()
            text = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, ValueError) as e:
            raise ProviderError(
                f"[{self.provider_name}] unexpected response shape: {e}; body={resp.text[:300]}"
            ) from e

        # Some providers return content: null / "" (e.g. the model produced
        # nothing before hitting max_tokens). Treat that as a transient
        # provider failure instead of returning an unusable response - the
        # caller retries or rotates, and we never feed an empty assistant
        # message back into a follow-up request (Mistral 400s on that with
        # "Assistant message must have either content or tool_calls").
        if not isinstance(text, str) or not text.strip():
            finish = data["choices"][0].get("finish_reason")
            raise ProviderError(
                f"[{self.provider_name}] empty completion (no content"
                + (f", finish_reason={finish}" if finish else "")
                + ")"
            )

        return LLMResponse(
            text=text,
            provider=self.provider_name,
            model=model,
            usage=data.get("usage", {}),
            raw=data,
        )
