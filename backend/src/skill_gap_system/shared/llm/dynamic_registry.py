"""DB-driven LLM configuration.

Platform admins manage providers, models, and task assignments from the
Admin UI (tables llm_providers / llm_models / llm_model_tasks, see
supabase_llm_admin.sql). This module reads those tables and builds an
LLMRegistry from them. config/llm_providers.yaml remains the bootstrap
fallback for fresh deployments where the tables don't exist yet.

The service-role client is required: the tables are RLS-locked to admins,
and the pipeline needs API keys that must never round-trip through the
frontend.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any

from skill_gap_system.config import Settings
from skill_gap_system.shared.llm.base import BaseLLMProvider
from skill_gap_system.shared.llm.registry import (
    ADAPTER_REGISTRY,
    DEFAULT_CONFIG_PATH,
    LLMRegistry,
    ModelCandidate,
    Task,
)

logger = logging.getLogger(__name__)

#: Seconds a DB-built registry stays trusted before the next read rebuilds
#: it. Admin saves also invalidate immediately via the API, so this only
#: covers changes made outside the admin UI (SQL edits, re-runs of the seed).
DB_CONFIG_TTL_SECONDS = 300.0

VALID_TASKS = {t.value for t in Task}

#: Platform settings that gate the AI layer. They are read on every rebuild
#: so flipping one in Admin -> AI settings takes effect without a restart.
AI_FLAG_KEYS = ("jev_enabled",)

#: Adapter name that speaks the TypeSafe/Nace System One wire format.
SYSTEM_ONE_ADAPTER = "system_one"


def _mask_key(key: str) -> str:
    return key[-4:] if len(key) >= 4 else "****"


def build_provider(name: str, adapter: str, base_url: str) -> BaseLLMProvider:
    """Instantiate the HTTP adapter named by ``adapter``."""
    adapter_cls = ADAPTER_REGISTRY.get(adapter)
    if adapter_cls is None:
        raise ValueError(
            f"Provider '{name}' references unknown adapter '{adapter}'. "
            f"Known adapters: {list(ADAPTER_REGISTRY)}"
        )
    return adapter_cls(provider_name=name, base_url=base_url)


def _decision_candidates(
    db_config: dict[str, Any],
) -> list[tuple[tuple, dict[str, Any], dict[str, Any]]]:
    """Every eligible (rank, provider, model) decision pair, best rank first.

    Eligible = provider is kind ``decision``, holds a key, and owns the
    enabled model row. Providers themselves are containers (base URL +
    key); only models are toggled, so "disable the model" is the single
    off switch. Rank mirrors the generative registry's rule (and the
    priority field's own tooltip): **lower number = higher priority** -
    models are tried in ascending order, so priority 1 beats priority 10.
    Ties break on provider sort_order, provider name and model name for a
    stable, explainable winner.
    """
    providers = {
        str(provider.get("id") or ""): provider
        for provider in db_config.get("providers", [])
    }
    candidates: list[tuple[tuple, dict[str, Any], dict[str, Any]]] = []
    for entry in db_config.get("models", []):
        model = entry.get("model") or {}
        if not model.get("enabled", True):
            continue
        provider = providers.get(str(model.get("provider_id") or ""))
        if provider is None or provider.get("kind") != "decision":
            continue
        if not str(provider.get("api_key") or "").strip():
            continue
        rank = (
            int(model.get("priority", 100) or 100),
            int(provider.get("sort_order", 100) or 100),
            str(provider.get("name") or ""),
            str(model.get("model_id") or ""),
        )
        candidates.append((rank, provider, model))
    candidates.sort(key=lambda item: item[0])
    return candidates


def resolve_decision_model(
    db_config: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """The (provider, model) decision pair that is actually in use.

    The admin's per-model **priority decides, lower number first** (the
    same ascending rule the generative task routing and the priority
    field's tooltip use): jev/drex at priority 1 beat liquid/d1 at
    priority 10. Returns None when nothing is eligible or the jev_enabled
    platform flag is off.
    """
    if not _ai_flag(db_config, "jev_enabled", True):
        return None
    candidates = _decision_candidates(db_config)
    if not candidates:
        return None
    _, provider, model = candidates[0]
    return provider, model


def resolve_decision_provider(db_config: dict[str, Any]) -> dict[str, Any] | None:
    """The active decision provider: the owner of resolve_decision_model().

    Kept as a thin wrapper for callers that only need the provider row.
    Decision providers (TypeSafe Jev, Nace Drex) don't route through the
    generative client, so exactly one is active at a time: it is applied as
    a runtime override to shared/jev.py. Returns None when the admin has
    none enabled (falls back to TYPESAFE_* env vars only when the admin has
    never configured a keyed decision provider - see jev.set_db_authoritative).
    """
    resolved = resolve_decision_model(db_config)
    return resolved[0] if resolved else None


def _ai_flag(db_config: dict[str, Any], key: str, default: bool) -> bool:
    """Read a boolean platform setting loaded by load_db_config."""
    raw = (db_config.get("flags") or {}).get(key)
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().casefold() not in {"false", "0", "no", "off"}


def apply_decision_provider(db_config: dict[str, Any]) -> dict[str, Any] | None:
    """Apply the active DB decision provider to shared/jev.py.

    The model id comes from the provider's enabled model row (one per
    decision provider by convention; the first enabled one wins). Called
    whenever the registry is (re)built so admin changes take effect without
    a restart. Returns the applied provider row (or None, meaning "no
    decision model is active").

    It also tells ``shared.jev`` whether the admin database - rather than
    the TYPESAFE_* env vars - is the source of truth for decision models:
    once any decision provider holds a key, disabling everything in the UI
    must actually disable Jev/Drex instead of silently falling back to the
    key in .env.
    """
    from skill_gap_system.shared import jev

    keyed = any(
        provider.get("kind") == "decision"
        and str(provider.get("api_key") or "").strip()
        for provider in db_config.get("providers", [])
    )
    jev.set_db_authoritative(keyed)

    if not _ai_flag(db_config, "jev_enabled", True):
        jev.apply_provider_override(None)
        return None

    candidates = _decision_candidates(db_config)
    if not candidates:
        jev.apply_provider_override(None)
        return None

    _, chosen, model = candidates[0]
    if len(candidates) > 1:
        logger.info(
            "Decision model in use: %s/%s (priority %s); %d other enabled "
            "decision model(s) ranked lower",
            chosen.get("name"),
            model.get("model_id"),
            model.get("priority", 100),
            len(candidates) - 1,
        )

    model_id = str(model.get("model_id") or "")
    jev.apply_provider_override(
        jev.DecisionProviderConfig(
            name=str(chosen.get("name") or ""),
            endpoint=str(chosen.get("base_url") or jev.DEFAULT_ENDPOINT),
            model=model_id or jev.DEFAULT_MODEL,
            api_key=str(chosen.get("api_key") or "").strip(),
        )
    )
    return chosen


def load_db_config(client: Any) -> dict[str, Any]:
    """Read the admin config tables into plain dicts.

    Returns {providers: [...], models: [...], flags: {...}} where each model
    row carries its provider fields and task assignments merged in, ready
    for build_registry_from_db. ``flags`` holds the boolean platform
    settings that gate the AI layer (jev_enabled).
    """
    providers = {
        str(row["id"]): row
        for row in client.table("llm_providers").select("*").execute().data or []
    }
    models = list(client.table("llm_models").select("*").execute().data or [])
    assignments = list(
        client.table("llm_model_tasks").select("model_id,task,priority").execute().data or []
    )

    tasks_by_model: dict[str, list[dict]] = {}
    for row in assignments:
        tasks_by_model.setdefault(str(row["model_id"]), []).append(row)

    merged: list[dict[str, Any]] = []
    for model in models:
        provider = providers.get(str(model["provider_id"]))
        if provider is None:
            logger.warning(
                "llm_models row %s references a missing provider; skipping", model["id"]
            )
            continue
        merged.append(
            {
                "model": model,
                "provider": provider,
                "tasks": sorted(
                    tasks_by_model.get(str(model["id"]), []),
                    key=lambda r: r.get("priority", 100),
                ),
            }
        )
    return {
        "providers": list(providers.values()),
        "models": merged,
        "flags": _load_ai_flags(client),
    }


def _load_ai_flags(client: Any) -> dict[str, Any]:
    """Boolean platform settings that gate the AI layer.

    Missing row/table (older database, or a test double without the table)
    means "use the default", never a hard failure: the flag only tightens
    behavior, it must not take the registry down with it.
    """
    flags: dict[str, Any] = {}
    try:
        rows = (
            client.table("platform_settings")
            .select("key,value")
            .in_("key", list(AI_FLAG_KEYS))
            .execute()
            .data
            or []
        )
    except Exception as exc:  # pragma: no cover - depends on DB availability
        logger.debug("Platform AI flags unavailable (%s); using defaults", exc)
        return flags
    for row in rows:
        flags[str(row.get("key"))] = row.get("value")
    return flags


def build_registry_from_db(db_config: dict[str, Any]) -> LLMRegistry:
    """Build an LLMRegistry from load_db_config output.

    Mirrors the YAML semantics: a provider contributes candidates when it
    has a key; a model is a candidate for a task only when the model is
    enabled AND the task is assigned to it. Decision-kind models (e.g. Jev)
    are listed for the admin UI but never become generative candidates (the
    pipeline calls them through shared.jev).
    """
    registry = LLMRegistry.__new__(LLMRegistry)
    registry.config_path = DEFAULT_CONFIG_PATH
    registry._env = {}
    registry._settings = None
    registry._by_task = {t: [] for t in Task}
    registry._all_candidates = []
    registry._skipped_providers = []

    for entry in db_config.get("models", []):
        model = entry["model"]
        provider = entry["provider"]
        # Only models toggle: a provider is just a container for a base URL
        # and a key. A disabled model contributes nothing.
        if not model.get("enabled", True):
            continue
        # Decision models never serve generative tasks.
        if model.get("kind", "llm") != "llm":
            continue

        api_key = str(provider.get("api_key") or "").strip()
        provider_name = str(provider.get("name") or "").strip()
        if not api_key:
            registry._skipped_providers.append(provider_name)
            continue

        try:
            provider_instance = build_provider(
                provider_name,
                str(provider.get("adapter") or "openai_compatible"),
                str(provider.get("base_url") or ""),
            )
        except ValueError as exc:
            logger.warning("Skipping misconfigured provider: %s", exc)
            continue

        try:
            temperature = min(2.0, max(0.0, float(model.get("temperature", 0.2))))
        except (TypeError, ValueError):
            temperature = 0.2
        try:
            max_tokens = int(model.get("max_tokens", 4096))
        except (TypeError, ValueError):
            max_tokens = 4096

        candidate = ModelCandidate(
            provider_name=provider_name,
            model_id=str(model.get("model_id") or ""),
            priority=int(model.get("priority", 100)),
            provider=provider_instance,
            api_key=api_key,
            max_tokens=max_tokens,
            temperature=temperature,
            request_timeout_seconds=45.0,
            max_retries_per_key=1,
        )
        registry._all_candidates.append(candidate)

        for assignment in entry["tasks"]:
            if not assignment.get("enabled", True):
                continue
            try:
                task = Task(str(assignment["task"]))
            except (ValueError, KeyError):
                logger.warning(
                    "Model %s has unknown task assignment %r; skipping",
                    model.get("model_id"),
                    assignment.get("task"),
                )
                continue
            candidate = ModelCandidate(
                provider_name=provider_name,
                model_id=str(model.get("model_id") or ""),
                priority=int(assignment.get("priority", model.get("priority", 100))),
                provider=provider_instance,
                api_key=api_key,
                max_tokens=max_tokens,
                temperature=temperature,
                request_timeout_seconds=45.0,
                max_retries_per_key=1,
            )
            registry._by_task[task].append(candidate)

    for task in registry._by_task:
        registry._by_task[task].sort(key=lambda c: c.priority)

    return registry


class DynamicLLMConfig:
    """Process-wide holder of the DB-driven registry with hot reload.

    get_llm_client() consults this instead of building its own registry so
    an admin's Save takes effect on the next request without a restart.
    Thread-safe: reads are lock-free after a swap, writes hold the lock.
    """

    def __init__(self, settings: Settings):
        self._settings = settings
        self._lock = threading.Lock()
        self._registry: LLMRegistry | None = None
        self._db_registry: LLMRegistry | None = None
        self._built_at: float = 0.0

    def _supabase_client(self):
        if not self._settings.supabase_url or not self._settings.supabase_service_role_key:
            return None
        try:
            from skill_gap_system.supabase_store import create_service_client

            return create_service_client(
                self._settings.supabase_url,
                self._settings.supabase_service_role_key,
            )
        except Exception as exc:
            logger.warning("Unable to create Supabase client for LLM config: %s", exc)
            return None

    def _try_build_db_registry(self) -> LLMRegistry | None:
        """Registry from the admin tables, or None to use the YAML bootstrap.

        None means "the database cannot answer" (no client, tables missing,
        never seeded). Once provider rows exist the database is the single
        source of truth, even when the admin has disabled everything: an
        empty registry there means "routing is off on purpose", not "fall
        back to whatever the environment offers".
        """
        client = self._supabase_client()
        if client is None:
            return None
        try:
            db_config = load_db_config(client)
        except Exception as exc:
            # Tables missing (fresh DB) or unreachable: fall back to YAML.
            logger.info("No DB LLM configuration available (%s); using YAML", exc)
            return None

        # Keep the decision-provider override in sync (TypeSafe Jev /
        # Nace Drex) BEFORE deciding anything: disabling every decision
        # model must clear the override instead of leaving a stale one.
        try:
            apply_decision_provider(db_config)
        except Exception as exc:
            logger.warning("Decision provider override failed: %s", exc)

        if not db_config.get("providers"):
            logger.info("LLM admin tables are empty; using YAML bootstrap config")
            return None
        return build_registry_from_db(db_config)

    def get_registry(self) -> LLMRegistry:
        """The effective registry: DB config when available, else YAML.

        Cached for DB_CONFIG_TTL_SECONDS so a request burst does not re-read
        the config tables; ``invalidate()`` (called on every admin save)
        drops the cache immediately so a change is live on the next request.
        """
        now = time.monotonic()
        with self._lock:
            if self._registry is not None and now - self._built_at < DB_CONFIG_TTL_SECONDS:
                return self._registry
            self._built_at = now

            db_registry = None
            try:
                db_registry = self._try_build_db_registry()
            except Exception as exc:
                logger.warning("DB LLM config build failed; falling back to YAML: %s", exc)

            if db_registry is not None:
                self._db_registry = db_registry
                self._registry = db_registry
                logger.info(
                    "LLM registry: DB config (%d candidates across %d task(s))",
                    len(db_registry.all_candidates()),
                    sum(1 for c in db_registry._by_task.values() if c),
                )
                return db_registry

            registry = LLMRegistry(
                config_path=self._settings.llm_config_path,
                settings=self._settings,
            )
            self._db_registry = None
            self._registry = registry
            logger.info(
                "LLM registry: YAML bootstrap (%d models)",
                len(registry.all_candidates()),
            )
            return registry

    def invalidate(self) -> None:
        """Drop cached registries so the next get_registry() reloads config.

        Called by the admin API after every provider/model/task change.
        """
        with self._lock:
            self._registry = None
            self._db_registry = None
            self._built_at = 0.0

    def status_summary(self) -> dict[str, Any]:
        """Cheap snapshot for the admin status panel (no network calls)."""
        registry = self.get_registry()
        by_provider: dict[str, dict[str, Any]] = {}
        for candidate in registry.all_candidates():
            entry = by_provider.setdefault(
                candidate.provider_name,
                {"models": [], "provider": candidate.provider_name},
            )
            entry["models"].append(
                {
                    "model_id": candidate.model_id,
                    "priority": candidate.priority,
                    "max_tokens": candidate.max_tokens,
                    "temperature": candidate.temperature,
                }
            )
        return {
            "source": "database" if self._registry is self._db_registry else "yaml",
            "configured_providers": sorted(by_provider),
            "skipped_providers": registry.skipped_providers,
            "providers": by_provider,
        }


_dynamic_config: DynamicLLMConfig | None = None
_dynamic_config_lock = threading.Lock()


def get_dynamic_llm_config(settings: Settings | None = None) -> DynamicLLMConfig:
    global _dynamic_config
    if _dynamic_config is None:
        with _dynamic_config_lock:
            if _dynamic_config is None:
                from skill_gap_system.config import Settings as _Settings

                _dynamic_config = DynamicLLMConfig(settings or _Settings())
    return _dynamic_config
