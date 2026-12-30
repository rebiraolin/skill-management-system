"""Adapter for Anthropic's Messages API (POST {base_url}/messages).

Anthropic's wire format differs from OpenAI's enough to need its own
adapter:
  - request:  {"model": ..., "messages": [...], "max_tokens": ...} with the
    key sent as "x-api-key" and "anthropic-version" headers
  - response: content is a LIST of blocks, e.g.
    {"content": [{"type": "text", "text": "..."}]}

Reference: https://docs.anthropic.com/en/api/messages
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


class AnthropicProvider(BaseLLMProvider):
    adapter_name = "anthropic"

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
        url = f"{self.base_url}/messages"
        payload = {
            "model": model,
            "messages": [m.to_dict() for m in messages],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        headers = {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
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
        if resp.status_code == 529:
            raise ProviderError(f"[{self.provider_name}] temporarily overloaded: 529 {resp.text[:300]}")
        if resp.status_code >= 500:
            raise ProviderError(f"[{self.provider_name}] server error: {resp.status_code} {resp.text[:300]}")
        if resp.status_code >= 400:
            raise ProviderError(f"[{self.provider_name}] request error: {resp.status_code} {resp.text[:300]}")

        try:
            data = resp.json()
            blocks = data["content"]
            text = "".join(
                block.get("text", "") for block in blocks if block.get("type") == "text"
            )
        except (KeyError, IndexError, ValueError, TypeError) as e:
            raise ProviderError(
                f"[{self.provider_name}] unexpected response shape: {e}; body={resp.text[:300]}"
            ) from e

        if not text.strip():
            raise ProviderError(f"[{self.provider_name}] empty completion (no text blocks)")

        return LLMResponse(
            text=text,
            provider=self.provider_name,
            model=model,
            usage=data.get("usage", {}),
            raw=data,
        )
