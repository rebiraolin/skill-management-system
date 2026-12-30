"""Shared app-level singletons, built once at startup and handed to routes
via FastAPI's dependency injection. Keeping construction here (rather than
inline in each route) is what makes this layer a "thin wrapper" - all the
actual logic lives in skill_gap_system.* and doesn't import FastAPI at all,
so it's reusable from CLI scripts, tests, or a future different web
framework without change.
"""
from __future__ import annotations

import base64
import json
import logging
import time
from functools import lru_cache
from typing import Any

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from skill_gap_system.config import Settings
from skill_gap_system.shared.llm.client import LLMClient
from skill_gap_system.shared.llm.registry import LLMRegistry
from skill_gap_system.shared.llm.dynamic_registry import (
    DynamicLLMConfig,
    get_dynamic_llm_config as _build_dynamic_llm_config,
)
from skill_gap_system.supabase_store import create_service_client, load_skill_graph
from skill_gap_system.skill_analysis.skill_graph import SkillGraphContext
from skill_gap_system.skill_analysis.skill_graph_loader import from_seed_file

logger = logging.getLogger(__name__)
bearer_scheme = HTTPBearer(auto_error=False)


@lru_cache
def get_settings() -> Settings:
    return Settings()


def validate_runtime_config(settings: Settings) -> list[str]:
    """Fail-fast checks for unsafe/contradictory startup configuration.

    Returns a list of human-readable problems (empty when clean). Called
    from the lifespan so misconfiguration surfaces at boot with a clear
    message instead of as odd behavior at request time.
    """
    problems: list[str] = []
    if settings.dev_auth_links:
        problems.append(
            "DEV_AUTH_LINKS is enabled: unauthenticated auth-link generation "
            "is OPEN. Never enable this in production."
        )
    if settings.dev_auto_confirm_signups:
        problems.append(
            "DEV_AUTO_CONFIRM_SIGNUPS is enabled: anyone can create "
            "confirmed accounts. Never enable this in production."
        )
    if settings.supabase_url and not settings.supabase_service_role_key:
        problems.append(
            "SUPABASE_URL is set but SUPABASE_SERVICE_ROLE_KEY is empty: "
            "persistence is disabled."
        )
    if settings.skill_graph_source == "supabase" and not (
        settings.supabase_url and settings.supabase_service_role_key
    ):
        problems.append(
            "SKILL_GRAPH_SOURCE=supabase requires SUPABASE_URL and "
            "SUPABASE_SERVICE_ROLE_KEY."
        )
    return problems


@lru_cache
def get_dynamic_llm_config() -> "DynamicLLMConfig":
    return _build_dynamic_llm_config(get_settings())


def get_llm_registry() -> LLMRegistry:
    """The effective registry: admin DB config when present, else YAML.

    Admin saves call get_dynamic_llm_config().invalidate(), so changes take
    effect on the next request without a restart.
    """
    return get_dynamic_llm_config().get_registry()


@lru_cache
def get_llm_cache():
    from skill_gap_system.shared.llm.shared_state import build_cache_store

    settings = get_settings()
    return build_cache_store(
        backend=settings.llm_cache_backend,
        database_url=settings.database_url,
    )


def get_llm_client() -> LLMClient | None:
    """A client bound to the *current* registry, resolved per request.

    Deliberately not cached: get_llm_registry() hot-reloads when an admin
    saves providers/models/tasks, and a process-level cache here pinned the
    first answer forever - configuring the first model after boot still
    served "no LLM provider configured" until a restart. Constructing a
    client is just two attribute assignments, so there is nothing to save.
    """
    registry = get_llm_registry()
    if registry.is_empty():
        return None
    return LLMClient(registry, cache=get_llm_cache())


@lru_cache
def get_supabase_client():
    settings = get_settings()
    if not settings.supabase_url or not settings.supabase_service_role_key:
        return None
    return create_service_client(
        settings.supabase_url,
        settings.supabase_service_role_key,
    )


def get_required_supabase_client():
    client = get_supabase_client()
    if client is None:
        raise HTTPException(
            status_code=503,
            detail="Supabase persistence is not configured on the backend",
        )
    return client


#: Statuses GoTrue answers with when the TOKEN itself is the problem.
_AUTH_REJECTION_STATUSES = (400, 401, 403)


def _jwt_expired(token: str) -> bool | None:
    """True when the JWT's own `exp` has passed, None when undecodable.

    Lets the failure path tell "your session really ended" apart from "the
    identity check blipped" - only the first is an authentication failure,
    and reporting the second as one made valid sessions look expired.
    """
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload))
        exp = claims.get("exp")
        return bool(exp) and float(exp) < time.time()
    except Exception:
        return None


def _validated_user_id(
    credentials: HTTPAuthorizationCredentials | None,
    client: Any,
) -> str:
    """Validate a Supabase access token and return its authenticated user ID.

    A rejected/expired token is a 401. A failure that is NOT an auth
    rejection (network blip, GoTrue hiccup) is retried once and then
    reported as a retryable 503 - never as "Invalid or expired access
    token", which told people with perfectly good sessions to sign in again.
    """
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="Authentication required")

    try:
        response = client.auth.get_user(credentials.credentials)
        user = response.user
    except Exception as exc:
        status = getattr(exc, "status_code", None)
        if status in _AUTH_REJECTION_STATUSES or _jwt_expired(credentials.credentials):
            logger.info("Access token rejected: %s", exc)
            raise HTTPException(
                status_code=401,
                detail="Your session has expired. Please sign in again.",
            ) from exc
        logger.warning("Session validation failed (%s); retrying once", exc)
        try:
            user = client.auth.get_user(credentials.credentials).user
        except Exception as retry_exc:
            logger.warning("Session validation retry failed: %s", retry_exc)
            raise HTTPException(
                status_code=503,
                detail="Could not validate your session right now. Please try again.",
            ) from retry_exc

    if user is None or not user.id:
        raise HTTPException(status_code=401, detail="Invalid access token")
    return str(user.id)


def get_current_user_id(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    client: Any = Depends(get_required_supabase_client),
) -> str:
    """Validate a Supabase access token and return its authenticated user ID.

    Also records the id on ``request.state`` so the rate limiter can key
    per-user buckets without re-validating the token a second time.
    """
    user_id = _validated_user_id(credentials, client)
    request.state.user_id = user_id
    return user_id


def require_user_for_llm(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    client: Any = Depends(get_required_supabase_client),
) -> str:
    """Auth for token-spending (LLM) endpoints that have no other use for a
    user id. Same validation as get_current_user_id; a separate name keeps
    each endpoint's intent readable."""
    user_id = _validated_user_id(credentials, client)
    request.state.user_id = user_id
    return user_id


def reload_skill_graph() -> SkillGraphContext:
    """Drop the cached graph and rebuild it from the source of truth.

    ``get_skill_graph`` is process-lifetime cached; without this call any
    admin bulk-import of new skills/edges would not be visible to the
    backend until a restart (the DB would have the rows, the running app
    would keep serving the stale graph).
    """
    get_skill_graph.cache_clear()
    return get_skill_graph()


@lru_cache
def get_skill_graph() -> SkillGraphContext:
    """App-wide SkillGraphContext.

    Uses Supabase when configured. ``auto`` retains a fixture fallback for
    local development; ``supabase`` fails fast instead of silently serving
    stale fixture data when persistence is unavailable.

    If the seed file doesn't exist, returns a minimal one-skill graph so
    the app still boots (admins will import the real graph via the
    bulk-import endpoint).
    """
    settings = get_settings()
    source = settings.skill_graph_source

    if source != "fixture":
        client = get_supabase_client()
        if client is None:
            if source == "supabase":
                raise RuntimeError(
                    "SKILL_GRAPH_SOURCE=supabase requires SUPABASE_URL and "
                    "SUPABASE_SERVICE_ROLE_KEY"
                )
        else:
            try:
                return load_skill_graph(client)
            except Exception:
                if source == "supabase":
                    raise
                logger.warning(
                    "Supabase graph load failed; using local fixture because "
                    "SKILL_GRAPH_SOURCE=auto",
                    exc_info=True,
                )

    seed_path = settings.skill_graph_seed_path
    if not seed_path.exists():
        return SkillGraphContext.from_pairs(
            [("placeholder", "Placeholder skill")]
        )
    return from_seed_file(seed_path)
