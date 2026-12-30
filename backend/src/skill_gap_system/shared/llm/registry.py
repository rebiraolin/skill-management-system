"""Loads the LLM provider/model configuration and wires up provider adapters.

Configuration is DB-driven when the admin tables exist (see
llm/dynamic_registry.py): platform admins manage providers, models, and
task assignments from the Admin UI. This module loads the static
config/llm_providers.yaml and is used as the bootstrap/fallback source when
the database has no configuration yet.

To add a new adapter type (i.e. a provider whose wire format isn't OpenAI-
compatible and isn't Cohere's or Anthropic's), write a class implementing
BaseLLMProvider and add one line to ADAPTER_REGISTRY below.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

import yaml
from skill_gap_system.config import Settings
from skill_gap_system.shared.llm.base import BaseLLMProvider
from skill_gap_system.shared.llm.providers.anthropic_provider import AnthropicProvider
from skill_gap_system.shared.llm.providers.cohere_provider import CohereProvider
from skill_gap_system.shared.llm.providers.openai_compatible import OpenAICompatibleProvider
from skill_gap_system.shared.llm.providers.system_one_provider import SystemOneProvider

DEFAULT_CONFIG_PATH = (
    Path(__file__).resolve().parents[4] / "config" / "llm_providers.yaml"
)

# Add new adapter classes here to make them selectable from the YAML config.
ADAPTER_REGISTRY: dict[str, type[BaseLLMProvider]] = {
    "openai_compatible": OpenAICompatibleProvider,
    "cohere": CohereProvider,
    "anthropic": AnthropicProvider,
    "system_one": SystemOneProvider,
}


class Task(str, Enum):
    """Keep in sync with the `tasks:` lists in config/llm_providers.yaml."""

    # Parsing tasks
    RESUME_PARSING = "resume_parsing"
    JD_PARSING = "jd_parsing"
    PII_VERIFICATION = "pii_verification"

    # Skill & gap analysis tasks
    EMPLOYEE_SKILL_LEVELING = "employee_skill_leveling"
    JOB_REQUIREMENT_LEVELING = "job_requirement_leveling"
    SKILL_NORMALIZATION = "skill_normalization"

    # Interactive skill-check quizzes
    QUIZ_GENERATION = "quiz_generation"

    # Spotlight open-question tail (bounded tool loop, strict-JSON turns)
    SPOTLIGHT_ANSWER = "spotlight_answer"


#: Display names used in user-facing error messages ("which box do I tick?").
TASK_LABELS: dict[str, str] = {
    Task.RESUME_PARSING.value: "Resume parsing",
    Task.JD_PARSING.value: "JD parsing",
    Task.PII_VERIFICATION.value: "PII verification",
    Task.EMPLOYEE_SKILL_LEVELING.value: "Employee skill leveling",
    Task.JOB_REQUIREMENT_LEVELING.value: "Job requirement leveling",
    Task.SKILL_NORMALIZATION.value: "Skill normalization",
    Task.QUIZ_GENERATION.value: "Quiz generation",
    Task.SPOTLIGHT_ANSWER.value: "Spotlight answers",
}


def has_task_route(client, task: Task) -> bool:
    """Whether ``client`` can actually call ``task``.

    ``None`` (nothing configured) means no. A client that does not expose a
    registry - a duck-typed stand-in in tests - is assumed able to serve:
    this checks the wiring, not the implementation.
    """
    if client is None:
        return False
    registry = getattr(client, "registry", None)
    if registry is None:
        return True
    return bool(registry.candidates_for_task(task))


def task_label(task: Task | str) -> str:
    """Human name for a task, falling back to its raw identifier."""
    key = task.value if isinstance(task, Task) else str(task)
    return TASK_LABELS.get(key, key)


@dataclass
class ModelCandidate:
    provider_name: str
    model_id: str
    priority: int
    provider: BaseLLMProvider
    api_key: str
    max_tokens: int
    temperature: float
    request_timeout_seconds: float
    max_retries_per_key: int


class LLMRegistry:
    """Holds every enabled (provider, model) pair, grouped by task, sorted
    by priority. Built once at startup from the YAML config + environment
    variables (for API keys)."""

    def __init__(
        self,
        config_path: str | Path = DEFAULT_CONFIG_PATH,
        env: dict | None = None,
        settings: Settings | None = None,
    ):
        self.config_path = Path(config_path)
        self._env = env if env is not None else os.environ
        self._settings = settings
        self._by_task: dict[Task, list[ModelCandidate]] = {t: [] for t in Task}
        self._all_candidates: list[ModelCandidate] = []
        self._skipped_providers: list[
            str
        ] = []  # providers with no key set - not an error
        self._load()

    def _load(self) -> None:
        with open(self.config_path, "r") as f:
            raw = yaml.safe_load(f)

        defaults = raw.get("defaults", {})
        default_temp = defaults.get("temperature", 0.2)
        default_max_tokens = defaults.get("max_tokens", 1024)
        default_timeout = defaults.get("request_timeout_seconds", 45)
        default_retries = defaults.get("max_retries_per_key", 1)

        for provider_name, pconf in raw.get("providers", {}).items():
            if not pconf.get("enabled", True):
                continue

            adapter_key = pconf["adapter"]
            adapter_cls = ADAPTER_REGISTRY.get(adapter_key)
            if adapter_cls is None:
                raise ValueError(
                    f"Provider '{provider_name}' references unknown adapter "
                    f"'{adapter_key}'. Known adapters: {list(ADAPTER_REGISTRY)}"
                )

            api_key_env = pconf["api_key_env"]
            api_key = self._env.get(api_key_env, "").strip()
            if not api_key:
                # No key configured for this provider -> silently skip it.
                # This is expected: users will only fill in the providers
                # they've actually signed up for.
                self._skipped_providers.append(provider_name)
                continue

            provider_instance = adapter_cls(
                provider_name=provider_name, base_url=pconf["base_url"]
            )

            for mconf in pconf.get("models", []):
                if not mconf.get("enabled", True):
                    continue
                candidate = ModelCandidate(
                    provider_name=provider_name,
                    model_id=mconf["id"],
                    priority=mconf.get("priority", 100),
                    provider=provider_instance,
                    api_key=api_key,
                    max_tokens=mconf.get("max_tokens", default_max_tokens),
                    temperature=mconf.get("temperature", default_temp),
                    request_timeout_seconds=pconf.get(
                        "request_timeout_seconds", default_timeout
                    ),
                    max_retries_per_key=pconf.get(
                        "max_retries_per_key", default_retries
                    ),
                )
                self._all_candidates.append(candidate)
                for task_str in mconf.get("tasks", []):
                    try:
                        task = Task(task_str)
                    except ValueError:
                        raise ValueError(
                            f"Model '{provider_name}/{candidate.model_id}' references "
                            f"unknown task '{task_str}'. Known tasks: {[t.value for t in Task]}"
                        )
                    self._by_task[task].append(candidate)

        for task in self._by_task:
            self._by_task[task].sort(key=lambda c: c.priority)

    def candidates_for_task(self, task: Task) -> list[ModelCandidate]:
        return list(self._by_task.get(task, []))

    def all_candidates(self) -> list[ModelCandidate]:
        return list(self._all_candidates)

    @property
    def skipped_providers(self) -> list[str]:
        """Providers present in the config but with no API key set in the
        environment - useful for a startup log line, not an error."""
        return list(self._skipped_providers)

    def is_empty(self) -> bool:
        """True when no pipeline task has a candidate to call.

        Models that exist but serve no task (the admin has not wired them
        up yet, or they were disabled) do not count: the caller would only
        hit "no candidate" on the first request, so treating the registry as
        configured would hide the real problem.
        """
        return not any(candidates for candidates in self._by_task.values())
