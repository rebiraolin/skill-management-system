"""Adapter for the System One typed-judgment API.

TypeSafe's Jev and Nace's Drex share one wire format (Nace's Drex is
documented as wire-compatible with TypeSafe: "keep your SDK and change
three environment variables"), so a single adapter serves both providers:

    POST {base_url}/v1/systemone
    {"state": ..., "model": ..., "questions": {...}}
    -> {"answers": {...}}

Questions are typed (choice/score/noul) and answers arrive as calibrated
probabilities, so unlike the generative adapters there is no JSON parsing
of model output to get wrong.

Like the other adapters this class is stateless w.r.t. credentials: the
caller passes the bearer key per request.
"""
from __future__ import annotations

import httpx

from skill_gap_system.shared.llm.base import (
    BaseLLMProvider,
    LLMResponse,
    Message,
    ProviderError,
    RateLimitError,
    AuthError,
)


class SystemOneProvider(BaseLLMProvider):
    """Typed-judgment client speaking the System One protocol.

    ``complete()`` is implemented for compatibility with the generic
    LLMClient/health-probe plumbing: it flattens the chat messages into a
    single state string and asks one yes/no judgment. The pipeline's real
    decision calls go through ``shared/jev.py``'s ``system_one()``, which
    sends typed question sets directly.
    """

    adapter_name = "system_one"

    def __init__(self, provider_name: str, base_url: str):
        self.provider_name = provider_name
        self.base_url = base_url.rstrip("/")

    async def _post(self, payload: dict, api_key: str, timeout_seconds: float) -> dict:
        url = f"{self.base_url}/v1/systemone"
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
            raise RateLimitError(f"[{self.provider_name}] rate limited")
        if resp.status_code in (401, 403):
            raise AuthError(f"[{self.provider_name}] auth error: {resp.status_code} {resp.text[:300]}")
        if resp.status_code == 529:
            raise ProviderError(f"[{self.provider_name}] temporarily overloaded: 529")
        if resp.status_code >= 500:
            raise ProviderError(f"[{self.provider_name}] server error: {resp.status_code} {resp.text[:300]}")
        if resp.status_code >= 400:
            raise ProviderError(f"[{self.provider_name}] request error: {resp.status_code} {resp.text[:300]}")
        try:
            return resp.json()
        except ValueError as e:
            raise ProviderError(
                f"[{self.provider_name}] non-JSON response: {resp.text[:300]}"
            ) from e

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
        """Health-probe shape: judge the flattened prompt as one Noul."""
        state = "\n".join(m.content for m in messages).strip()
        data = await self._post(
            {
                "state": state or "Health check.",
                "model": model,
                "questions": {
                    "probe": {
                        "type": "noul",
                        "instructions": "Does this state read as a normal health check?",
                    }
                },
            },
            api_key,
            timeout_seconds,
        )
        answers = data.get("answers") or {}
        if not isinstance(answers, dict) or "probe" not in answers:
            raise ProviderError(
                f"[{self.provider_name}] unexpected response shape: {str(data)[:300]}"
            )
        return LLMResponse(
            text="ok",
            provider=self.provider_name,
            model=model,
            usage={},
            raw=data,
        )

    async def system_one(
        self,
        state: object,
        questions: dict,
        *,
        api_key: str,
        model: str,
        timeout_seconds: float = 30.0,
    ) -> dict | None:
        """Batched typed judgments: returns the answers dict, or None when
        the API answers with an unexpected shape. Errors raise like the
        generative adapters so callers can distinguish rate limits from
        misconfiguration."""
        data = await self._post(
            {"state": state, "model": model, "questions": questions},
            api_key,
            timeout_seconds,
        )
        answers = data.get("answers")
        return answers if isinstance(answers, dict) else None
