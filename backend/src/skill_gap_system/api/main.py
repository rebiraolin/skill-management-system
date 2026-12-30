"""FastAPI entrypoint. Thin on purpose - see api/dependencies.py and
api/routers/* for the actual wiring; everything those import from
skill_gap_system.* has no FastAPI dependency at all, so it's usable outside
this web layer (CLI scripts, tests, or embedding this component directly
into a larger platform service later).

Run locally with:
    uvicorn skill_gap_system.api.main:app --reload
"""
from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from skill_gap_system.api.dependencies import (
    get_llm_registry,
    get_settings,
    get_skill_graph,
    validate_runtime_config,
)
from skill_gap_system.api.routers import admin, analysis, aspects, demo, dev, health, parse, quiz
from skill_gap_system.parsing.errors import LLMNotConfiguredError
from skill_gap_system.shared.llm.base import AllProvidersExhaustedError

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # LLM providers
    registry = get_llm_registry()
    configured = sorted({c.provider_name for c in registry.all_candidates()})
    logger.info("LLM providers configured (have an API key set): %s", configured or "none")
    if registry.skipped_providers:
        logger.info(
            "LLM providers in config but skipped (no API key set): %s",
            registry.skipped_providers,
        )
    if registry.is_empty():
        logger.warning(
            "No AI model is assigned to any pipeline task - parsing, "
            "leveling and quizzes will refuse to run until an admin assigns "
            "an enabled model to each task in the admin UI "
            "(Admin -> AI Models & Settings)."
        )

    for problem in validate_runtime_config(get_settings()):
        logger.warning("CONFIG: %s", problem)

    # Skill graph, eagerly build so cycle/link errors surface at startup,
    # not on the first request that touches the graph.
    try:
        graph = get_skill_graph()
        logger.info(
            "Skill graph loaded: %d skills, %d prerequisite edges, max tier %d",
            len(graph.keys),
            len(graph.links),
            graph.max_tier,
        )
    except Exception as e:
        logger.error("Failed to load skill graph: %s", e)

    yield


app = FastAPI(
    title="Skill & Gap Analysis System",
    description=(
        "Parses resumes and job descriptions into structured objects; "
        "assigns skill levels to employees and requirements to jobs, then "
        "produces deterministic skill gap reports against a target job."
    ),
    version="0.1.0",
    lifespan=lifespan,
)

# Browser callers are restricted to the frontend origins listed in the
# CORS_ORIGINS env var (comma-separated, e.g.
# "https://app.example.com,https://staging.example.com"). "*" keeps the old
# permissive behavior for local development only; never ship it.
_cors_origins = [
    origin.strip()
    for origin in os.environ.get("CORS_ORIGINS", "*").split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins or ["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(parse.router)
app.include_router(analysis.router)
app.include_router(aspects.router)
app.include_router(quiz.router)
app.include_router(admin.router)
app.include_router(dev.router)
app.include_router(demo.router)


# ---------------------------------------------------------------------------
# AI-layer failures get a status code the UI can act on.
# ---------------------------------------------------------------------------
# These exceptions carry messages we wrote ourselves (never raw provider
# bodies), so they are safe to return verbatim: without a handler every one
# of them collapsed into a bare 500 "Internal Server Error" and the admin
# had no idea a task simply had no model assigned.
@app.exception_handler(LLMNotConfiguredError)
async def _llm_not_configured_handler(request: Request, exc: LLMNotConfiguredError):
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.exception_handler(AllProvidersExhaustedError)
async def _all_providers_exhausted_handler(
    request: Request, exc: AllProvidersExhaustedError
):
    # No attempts = configuration gap (503, fix the wiring); attempts =
    # every assigned model failed (502, likely transient).
    status = 503 if not exc.attempts else 502
    return JSONResponse(status_code=status, content={"detail": str(exc)})


@app.exception_handler(httpx.TimeoutException)
async def _http_timeout_handler(request: Request, exc: httpx.TimeoutException) -> JSONResponse:
    # Raised by Supabase/storage/LLM HTTP calls that are NOT wrapped by a
    # caller (DB read mid-parse, storage download, ...). Without this they
    # escaped as an opaque 500 "Resume parsing failed (ConnectTimeout)".
    logger.warning("Request timed out for %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(
        status_code=503,
        content={
            "detail": (
                "A request timed out while reaching the platform's services. "
                "Please try again in a moment."
            )
        },
    )


@app.exception_handler(httpx.TransportError)
async def _http_transport_handler(request: Request, exc: httpx.TransportError) -> JSONResponse:
    logger.warning("Transport failure for %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(
        status_code=503,
        content={
            "detail": (
                "Could not reach the platform's services right now "
                "(network problem). Please try again in a moment."
            )
        },
    )