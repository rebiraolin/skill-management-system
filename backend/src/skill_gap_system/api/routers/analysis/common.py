"""Shared plumbing for the ``/analysis`` router package.

The router object, the module logger and the helpers used by more than one
endpoint family live here. Every sibling module imports ``router`` from this
module and registers its routes on it, so ``main.py`` still mounts a single
``analysis.router``.
"""
from __future__ import annotations

import logging
import re

from fastapi import APIRouter, HTTPException

from skill_gap_system.shared.llm.registry import Task, has_task_route, task_label
from skill_gap_system.skill_analysis.cascade import enforce_cascade_for_levels
from skill_gap_system.skill_analysis.models import ResolvedRequirement
from skill_gap_system.skill_analysis.skill_graph import SkillGraphContext

router = APIRouter(prefix="/analysis", tags=["analysis"])
logger = logging.getLogger(__name__)


# ==================================================================
# Helpers
# ==================================================================

#: Where the admin wires models to pipeline tasks. Only ever shown to admin
#: callers: employee-facing errors must never read like admin instructions.
AI_SETTINGS_HINT = "Admin → AI Models & Settings"
#: What an employee sees instead: their error explains the state, not the fix.
EMPLOYEE_HINT = "Please try again later or contact your administrator."


def _hint(audience: str) -> str:
    if audience == "admin":
        return AI_SETTINGS_HINT
    return EMPLOYEE_HINT


def require_generative_tasks(
    llm_client,
    tasks: list[Task],
    *,
    feature: str,
    audience: str = "employee",
) -> None:
    """Fail fast with a 503 when a pipeline task has no model.

    Checked BEFORE a parse job is claimed: raising after the claim would
    leave the row stuck in "processing" and every retry would then 409.

    ``audience`` decides how much detail leaves the server: admins get the
    missing task names plus where to fix them, employees get a plain
    "temporarily unavailable" (no admin instructions in employee UI).
    """
    missing = [
        task_label(task)
        # dict.fromkeys dedupes while preserving the caller's order.
        for task in dict.fromkeys(tasks)
        if not has_task_route(llm_client, task)
    ]
    if not missing:
        return
    if audience == "admin":
        detail = (
            f"{feature} has no AI model assigned ({', '.join(missing)}). "
            f"Open {AI_SETTINGS_HINT} and assign an enabled model to each "
            "of those tasks."
        )
    else:
        detail = f"{feature} is temporarily unavailable. {EMPLOYEE_HINT}"
    raise HTTPException(status_code=503, detail=detail)


def require_decision_model(*, feature: str, audience: str = "employee") -> None:
    """Fail fast when a decision-model-only mode has no decision model.

    Skills-only parsing, aspect profiling and label mapping run through
    Jev/Drex with no generative fallback, so a disabled decision model must
    surface here - not as an empty parse.
    """
    from skill_gap_system.shared.jev import is_configured as jev_configured

    if jev_configured():
        return
    if audience == "admin":
        detail = (
            f"{feature} needs a decision model (Jev/Drex), but none is "
            f"enabled. Open {AI_SETTINGS_HINT} and enable a decision model, "
            f"or switch {feature} off."
        )
    else:
        detail = f"{feature} is temporarily unavailable. {EMPLOYEE_HINT}"
    raise HTTPException(status_code=503, detail=detail)


def _transport_problem(exc: Exception) -> str | None:
    """Message for a failure to reach Supabase/storage (or any HTTP host).

    These surface as raw ``httpx`` exceptions out of the persistence layer,
    and reporting them as "Resume parsing failed (ConnectTimeout)" told the
    user their parse broke when actually a request timed out.
    """
    try:
        import httpx
    except ImportError:  # pragma: no cover - httpx is a declared dependency
        return None
    if isinstance(exc, httpx.TimeoutException):
        return (
            "A request timed out while reaching the platform's services. "
            "Please try again in a moment."
        )
    if isinstance(exc, httpx.TransportError):
        return (
            "Could not reach the platform's services right now "
            "(network problem). Please try again in a moment."
        )
    return None


def error_to_http(exc: Exception) -> HTTPException | None:
    """Map AI-layer and transport errors onto a status worth showing.

    Returns None for everything else so callers can fall back to their
    generic "something broke" handler. The messages on these exceptions are
    authored here (never raw provider bodies), so they are safe to echo.
    """
    from skill_gap_system.parsing.errors import LLMNotConfiguredError
    from skill_gap_system.shared.llm.base import AllProvidersExhaustedError

    if isinstance(exc, LLMNotConfiguredError):
        return HTTPException(status_code=503, detail=str(exc))
    if isinstance(exc, AllProvidersExhaustedError):
        return HTTPException(
            status_code=503 if not exc.attempts else 502,
            detail=str(exc),
        )
    transport = _transport_problem(exc)
    if transport:
        return HTTPException(status_code=503, detail=transport)
    return None


#: Old name kept so call sites read as before.
llm_error_to_http = error_to_http


def _claim_parse_job(supabase, job_id: str, *, allow_failed: bool = True) -> bool:
    """Atomically claim a parse job for this worker.

    An unconditional check-then-update had a race: two concurrent requests
    could both read ``pending`` and both run the (expensive, LLM-backed)
    parse. A conditional update with a status filter only succeeds for one
    of them; the loser gets a 409 instead of double-spending LLM tokens.

    Failed jobs are re-claimable by default so admins/employees can retry a
    failed parse without recreating the job row.
    """
    statuses = ["failed", "pending"] if allow_failed else ["pending"]
    response = (
        supabase.table("llm_parse_jobs")
        .update({"status": "processing", "error_message": None})
        .eq("id", job_id)
        .in_("status", statuses)
        .execute()
    )
    return bool(response.data)


def _cascade_requirement_list(
    graph: SkillGraphContext,
    requirements: list[ResolvedRequirement],
    baseline_levels: dict[str, float] | None = None,
) -> tuple[list[ResolvedRequirement], list]:
    """Cascade one independent role-requirement branch.

    ``baseline_levels`` contains requirements already guaranteed by the
    mandatory branch. Only levels above that baseline are returned for an
    alternative option, preventing option-only prerequisites from leaking
    into the role's mandatory requirements.
    """
    baseline = dict(baseline_levels or {})
    levels = dict(baseline)
    evidence_by_skill: dict[str, list[str]] = {}

    for requirement in requirements:
        levels[requirement.skill] = max(
            levels.get(requirement.skill, 0), requirement.required_level
        )
        evidence_by_skill.setdefault(requirement.skill, []).extend(
            requirement.evidence
        )

    cascaded_levels, changes = enforce_cascade_for_levels(graph, levels)
    resolved: list[ResolvedRequirement] = []
    for skill in sorted(cascaded_levels, key=graph.topo_index):
        level = cascaded_levels[skill]
        if level <= baseline.get(skill, 0):
            continue
        evidence = list(dict.fromkeys(evidence_by_skill.get(skill, [])))
        if not evidence:
            evidence = ["Auto-required via prerequisite cascade"]
        resolved.append(
            ResolvedRequirement(
                skill=skill,
                required_level=level,
                evidence=evidence,
            )
        )
    return resolved, changes


def _positive_requirements(requirements: list[ResolvedRequirement]) -> list[ResolvedRequirement]:
    """Keep a draft valid when an LLM omits a level or returns level zero."""
    return [
        ResolvedRequirement(
            skill=requirement.skill,
            required_level=max(1.0, min(5.0, float(requirement.required_level or 1))),
            evidence=requirement.evidence,
        )
        for requirement in requirements
    ]


def _role_key(title: str, job_id: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") or "draft-role"
    return f"{base}-{job_id.replace('-', '')[:8]}"
