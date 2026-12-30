"""Health/readiness endpoint - also surfaces which LLM providers are
actually configured, which is the fastest way to sanity-check a deployment
("did my env vars actually get picked up?") without digging through logs."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from skill_gap_system.api.dependencies import get_llm_registry, get_settings
from skill_gap_system.config import Settings
from skill_gap_system.shared.llm.registry import LLMRegistry

router = APIRouter(tags=["health"])


@router.get("/health")
def health(
    registry: LLMRegistry = Depends(get_llm_registry),
    settings: Settings = Depends(get_settings),
):
    configured = sorted({c.provider_name for c in registry.all_candidates()})
    return {
        "status": "ok",
        "llm_providers_configured": configured,
        "llm_providers_skipped_no_key": registry.skipped_providers,
        "llm_state_backend": settings.llm_state_backend,
        "llm_cache_backend": settings.llm_cache_backend,
        "database_configured": bool(settings.database_url),
    }
