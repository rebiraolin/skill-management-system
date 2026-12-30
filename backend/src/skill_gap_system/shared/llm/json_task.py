"""Validated JSON completion with automatic re-prompting on bad output.

Every LLM call in this system expects STRICT JSON back. Free models break
that contract in predictable ways: markdown fences, prose around the JSON,
wrong shapes, out-of-range values. Rather than each call site hand-rolling
retry logic, wrap the call here:

    result = await complete_validated_json(
        client,
        task=Task.RESUME_PARSING,
        messages=[system_msg, user_msg],
        build=lambda data: MyModel.model_validate(data),
    )

Behavior on failure (invalid JSON, or `build` raising anything):
    1. The model's own bad answer is appended to the conversation as an
       assistant message - necessary because chat APIs are stateless, so
       without this the retry would have no idea what was already tried.
    2. A corrective user message explains WHAT was wrong (the exception's
       message) and demands STRICT JSON again.
    3. The call is retried against the same priority/fallback machinery as
       any other request (key rotation, next model, etc.).

After `max_format_retries` failed attempts, raises LLMFormatError (an
LLMError subclass) carrying the last underlying error, so callers' existing
fallback handling keeps working unchanged.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TypeVar

from skill_gap_system.shared.json_utils import LLMJSONParseError, parse_llm_json
from skill_gap_system.shared.llm.base import LLMError, Message
from skill_gap_system.shared.llm.client import LLMClient
from skill_gap_system.shared.llm.registry import Task

logger = logging.getLogger(__name__)

T = TypeVar("T")

MAX_ECHO_CHARS = 2000

_RETRY_INSTRUCTION = """Your previous response (shown above) could not be used.

Problem: {reason}

Follow the ORIGINAL format instructions exactly and respond again with \
STRICT JSON only - no markdown fences, no commentary, no text before or \
after the JSON."""


class LLMFormatError(LLMError):
    """The model kept producing unusable output past the retry budget."""

    def __init__(self, task: Task, last_error: Exception, attempts: int):
        self.task = task
        self.last_error = last_error
        self.attempts = attempts
        super().__init__(
            f"task '{task.value}': still invalid after {attempts} attempt(s); "
            f"last error: {last_error}"
        )


async def complete_validated_json(
    llm_client: LLMClient,
    *,
    task: Task,
    messages: list[Message],
    build: Callable[[object], T],
    temperature: float | None = None,
    max_tokens: int | None = None,
    max_format_retries: int = 2,
) -> T:
    """Send `messages`, parse STRICT JSON, run `build` on the parsed value.

    `build` converts/validates the raw parsed JSON (e.g. into a Pydantic
    model) and should raise with a descriptive message if the payload is
    unusable - that message is fed back to the model verbatim on retry.

    Returns whatever `build` returns. Raises LLMFormatError once the retry
    budget is spent (other LLMError subclasses propagate immediately - key
    rotation/model fallback stay the client's job).
    """
    conversation = list(messages)
    last_error: Exception = LLMJSONParseError("", ValueError("no attempt made"))
    total_attempts = max_format_retries + 1

    excluded_models = set()
    for attempt in range(1, total_attempts + 1):
        response = await llm_client.complete(
            task=task, messages=conversation, temperature=temperature,
            **({"max_tokens": max_tokens} if max_tokens is not None else {}),
            **({"excluded_models": excluded_models} if excluded_models else {})
        )
        try:
            parsed = parse_llm_json(response.text)
            return build(parsed)
        except (LLMJSONParseError, ValueError, TypeError) as e:
            last_error = e
            # A successful HTTP response can still be unusable. Try a different
            # configured model on the repair request instead of repeating it.
            registry = getattr(llm_client, "registry", None)
            if registry is not None:
                remaining = [c for c in registry.candidates_for_task(task)
                    if (c.provider_name, c.model_id) not in excluded_models
                    and (c.provider_name, c.model_id) != (response.provider, response.model)]
                if remaining:
                    excluded_models.add((response.provider, response.model))
            logger.info(
                "LLM output rejected (task=%s attempt=%d/%d): %s",
                task.value, attempt, total_attempts, e,
            )
            # Echo the model's bad answer only when there is one: several
            # providers (e.g. Mistral) reject assistant messages with empty
            # content, so an empty echo would 400 the retry.
            if response.text.strip():
                conversation.append(
                    Message(role="assistant", content=response.text[:MAX_ECHO_CHARS]),
                )
            conversation.append(
                Message(
                    role="user",
                    content=_RETRY_INSTRUCTION.format(reason=e),
                ),
            )

    raise LLMFormatError(task, last_error, total_attempts)
