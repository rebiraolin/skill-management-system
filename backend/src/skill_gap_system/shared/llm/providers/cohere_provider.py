"""Adapter for Cohere's v2 Chat API (POST {base_url}/chat).

Cohere's request/response shape differs from OpenAI's just enough to need
its own adapter:
  - request:  {"model": ..., "messages": [...]}  (no `max_tokens` required,
    but we pass it through; Cohere accepts it as `max_tokens` too)
  - response: message.content is a LIST of content blocks, e.g.
    {"message": {"content": [{"type": "text", "text": "..."}]}}
    rather than OpenAI's flat `choices[0].message.content` string.

Reference: https://docs.cohere.com/docs/chat-api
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
class CohereProvider(BaseLLMProvider):
    adapter_name = "cohere"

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
        url = f"{self.base_url}/chat"
        payload = {
            "model": model,
            "messages": [m.to_dict() for m in messages],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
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
            raise ProviderError(f"[{self.provider_name}] request error: {resp.status_code} {resp.text[:300]}")

        try:
            data = resp.json()
            content_blocks = data["message"]["content"]
            text = "".join(
                block.get("text", "") for block in content_blocks if block.get("type") == "text"
            )
        except (KeyError, IndexError, ValueError, TypeError) as e:
            raise ProviderError(
                f"[{self.provider_name}] unexpected response shape: {e}; body={resp.text[:300]}"
            ) from e

        if not text.strip():
            raise ProviderError(f"[{self.provider_name}] empty completion (no content blocks with text)")

        meta = data.get("meta", {})
        return LLMResponse(
            text=text,
            provider=self.provider_name,
            model=model,
            usage=meta.get("billed_units", {}),
            raw=data,
        )
