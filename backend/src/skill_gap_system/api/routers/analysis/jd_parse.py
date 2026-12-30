"""JD parsing and role publishing."""
from __future__ import annotations

import asyncio
import logging
import tempfile
import uuid
from pathlib import Path

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field

from skill_gap_system.api.demo_mode import effective_user_type
from skill_gap_system.api.dependencies import (
    get_current_user_id,
    get_llm_client,
    get_required_supabase_client,
    get_skill_graph,
)
from skill_gap_system.api.rate_limit import PARSE_RATE_LIMIT
from skill_gap_system.api.routers.analysis.common import (
    _cascade_requirement_list,
    _claim_parse_job,
    _positive_requirements,
    _role_key,
    llm_error_to_http,
    require_decision_model,
    require_generative_tasks,
    router,
)
from skill_gap_system.api.upload_limits import safe_error_detail
from skill_gap_system.parsing.file_extract import extract_text
from skill_gap_system.skill_analysis.skill_graph import SkillGraphContext
from skill_gap_system.shared.llm.client import LLMClient
from skill_gap_system.shared.llm.registry import Task
from skill_gap_system.supabase_store import create_published_role
from skill_gap_system.supabase_store import download_document_bytes


logger = logging.getLogger(__name__)



class TriggerJdParseRequest(BaseModel):
    document_id: str
    llm_parse_job_id: str


class TriggerJdParseResponse(BaseModel):
    job_id: str
    status: str
    role_id: str
    role_key: str
    role_name: str
    unmatched_labels: list[str] = Field(default_factory=list)
    unsupported_requirements: list[str] = Field(default_factory=list)


@router.post("/trigger-jd-parse", response_model=TriggerJdParseResponse)
async def trigger_jd_parse(
    body: TriggerJdParseRequest,
    graph: SkillGraphContext = Depends(get_skill_graph),
    llm_client: LLMClient | None = Depends(get_llm_client),
    admin_id: str = Depends(get_current_user_id),
    supabase=Depends(get_required_supabase_client),
    _rl: None = Depends(PARSE_RATE_LIMIT),
):
    """Parse an admin-owned JD and publish the resulting role directly."""

    def _load_context() -> tuple[dict, dict]:
        if effective_user_type(supabase, admin_id) != "admin":
            raise HTTPException(status_code=403, detail="Administrator access required")
        job_response = (
            supabase.table("llm_parse_jobs")
            .select("id,document_id,parse_type,status,parsed_role_id,raw_response")
            .eq("id", body.llm_parse_job_id)
            .execute()
        )
        jobs = list(job_response.data or [])
        if not jobs:
            raise HTTPException(status_code=404, detail="Parse job not found")
        document_response = (
            supabase.table("documents")
            .select("id,uploaded_by,file_name,file_type,storage_path")
            .eq("id", body.document_id)
            .execute()
        )
        documents = list(document_response.data or [])
        if not documents:
            raise HTTPException(status_code=404, detail="Document not found")
        return jobs[0], documents[0]

    job, document = await asyncio.to_thread(_load_context)

    if str(job["document_id"]) != body.document_id:
        raise HTTPException(status_code=400, detail="Parse job does not belong to this document")
    if str(document["uploaded_by"]) != admin_id:
        raise HTTPException(status_code=403, detail="You cannot parse another user's document")
    if job["parse_type"] != "job_description" or document["file_type"] != "job_description":
        raise HTTPException(status_code=400, detail="A job-description parse job is required")
    if job["status"] == "processing":
        raise HTTPException(status_code=409, detail="This job description is already being parsed")
    if job["status"] == "completed" and job.get("parsed_role_id"):
        raw = job.get("raw_response") or {}
        return TriggerJdParseResponse(
            job_id=body.llm_parse_job_id,
            status="completed",
            role_id=str(job["parsed_role_id"]),
            role_key=raw.get("role_key") or "",
            role_name=raw.get("role_name") or "Draft role",
            unmatched_labels=raw.get("unmatched_labels") or [],
            unsupported_requirements=raw.get("unsupported_requirements") or [],
        )
    from skill_gap_system.shared.jev import is_jev_only

    # Checked BEFORE the claim: a 503 raised after claiming would leave the
    # row stuck in "processing" and every retry would then 409.
    if is_jev_only():
        require_decision_model(feature="JD parsing", audience="admin")
    else:
        require_generative_tasks(
            llm_client,
            [Task.JD_PARSING],
            feature="JD parsing",
            audience="admin",
        )

    # Same race protection as the resume path: one conditional update claims
    # the pending job; losers get 409 instead of double-parsing.
    if not await asyncio.to_thread(
        _claim_parse_job, supabase, body.llm_parse_job_id, allow_failed=False
    ):
        raise HTTPException(status_code=409, detail="This job description is already being parsed or is not pending anymore")

    created_role_id: str | None = None
    try:
        suffix = Path(document["file_name"]).suffix.lower()
        if suffix not in (".txt", ".pdf", ".docx"):
            raise ValueError(f"Unsupported JD type '{suffix}'. Supported: .txt, .pdf, .docx")

        file_bytes = await asyncio.to_thread(
            download_document_bytes,
            supabase,
            document["storage_path"],
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir) / f"job-description{suffix}"
            temp_path.write_bytes(file_bytes)
            job_text = await asyncio.to_thread(extract_text, temp_path)
        if not job_text.strip():
            raise ValueError("No readable text was found in the uploaded job description")

        from skill_gap_system.parsing.jd_parser import parse_jd_text
        from skill_gap_system.skill_analysis.job_requirement_leveler import resolve_job_requirements
        from skill_gap_system.skill_analysis.normalizer import SkillNormalizer

        parsed_job = await parse_jd_text(
            job_text,
            body.llm_parse_job_id,
            llm_client,
            graph,
        )
        outcome = await resolve_job_requirements(
            parsed_job,
            SkillNormalizer(llm_client, graph),
            llm_client,
        )
        if outcome.role is None:
            raise ValueError(
                "The JD did not contain any skills that could be mapped to the skill graph"
            )

        resolved_role = outcome.role
        resolved_role.mandatory, _ = _cascade_requirement_list(
            graph,
            _positive_requirements(resolved_role.mandatory),
        )
        mandatory_levels = {
            requirement.skill: requirement.required_level
            for requirement in resolved_role.mandatory
        }
        for group in resolved_role.alternative_groups:
            for option in group.options:
                option.skills, _ = _cascade_requirement_list(
                    graph,
                    _positive_requirements(option.skills),
                    baseline_levels=mandatory_levels,
                )

        role_key = _role_key(resolved_role.title, uuid.uuid4().hex)
        role_row = create_published_role(
            supabase,
            document_id=body.document_id,
            role_key=role_key,
            role=resolved_role,
        )
        created_role_id = str(role_row["id"])
        raw_response = {
            "parsed_job": parsed_job.model_dump(mode="json"),
            "resolved_role": resolved_role.model_dump(mode="json"),
            "parser_mode": "jev-only" if is_jev_only() else "llm",
            "unmatched_labels": outcome.unmatched_labels,
            "unsupported_requirements": outcome.unsupported_requirements,
            "role_key": role_key,
            "role_name": role_row["name"],
        }
        (
            supabase.table("llm_parse_jobs")
            .update({
                "status": "completed",
                "raw_response": raw_response,
                "parsed_role_id": created_role_id,
                "error_message": None,
            })
            .eq("id", body.llm_parse_job_id)
            .execute()
        )
        return TriggerJdParseResponse(
            job_id=body.llm_parse_job_id,
            status="completed",
            role_id=created_role_id,
            role_key=role_key,
            role_name=role_row["name"],
            unmatched_labels=outcome.unmatched_labels,
            unsupported_requirements=outcome.unsupported_requirements,
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("JD parse job %s failed", body.llm_parse_job_id)
        if created_role_id:
            supabase.table("roles").delete().eq("id", created_role_id).execute()
        (
            supabase.table("llm_parse_jobs")
            .update({
                "status": "failed",
                "parsed_role_id": None,
                "error_message": str(exc)[:2000],
            })
            .eq("id", body.llm_parse_job_id)
            .execute()
        )
        llm_http = llm_error_to_http(exc)
        if llm_http is not None:
            raise llm_http from exc
        raise HTTPException(
            status_code=500,
            detail=(
                safe_error_detail(exc, "JD parsing failed")
                + " The role was not published."
            )[:500],
        ) from exc
