"""Resume parse preview + apply.

Two-step alternative to the one-shot ``/analysis/trigger-parse``:

    POST /analysis/resume-preview   run the pipeline, return the proposed
                                    skill assessments WITHOUT persisting
    POST /analysis/resume-apply     persist the (optionally user-edited)
                                    assessments exactly like the one-shot
                                    path would have

The preview is stored on the parse job row (``completed`` with a
``skill_preview`` payload, ``parsed_employee_id`` left NULL) so a refresh
or a later apply never re-runs the expensive LLM pipeline.
"""
from __future__ import annotations

import asyncio
import logging
import tempfile
from pathlib import Path

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field

from skill_gap_system.api.dependencies import (
    get_current_user_id,
    get_llm_client,
    get_required_supabase_client,
    get_skill_graph,
)
from skill_gap_system.api.rate_limit import PARSE_RATE_LIMIT
from skill_gap_system.api.routers.analysis.common import (
    _claim_parse_job,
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
from skill_gap_system.supabase_store import download_document_bytes


logger = logging.getLogger(__name__)


class ResumeSkillDraft(BaseModel):
    """One editable skill proposal shown to the user before applying."""

    skill: str
    label: str = ""
    level: float = Field(ge=1, le=5)
    evidence: list[str] = Field(default_factory=list)
    source: str = "resume"  # resume | cascade


class ResumePreviewRequest(BaseModel):
    document_id: str
    llm_parse_job_id: str
    skills_only: bool = False


class ResumePreviewResponse(BaseModel):
    job_id: str
    status: str
    skills: list[ResumeSkillDraft] = Field(default_factory=list)
    unmatched_labels: list[str] = Field(default_factory=list)
    grounded_dropped: int = 0
    skills_only: bool = False


class ResumeApplyRequest(BaseModel):
    document_id: str
    llm_parse_job_id: str
    skills: list[ResumeSkillDraft] = Field(default_factory=list)


class ResumeApplyResponse(BaseModel):
    job_id: str
    status: str
    skills_added: int
    skill_levels: dict[str, float] = Field(default_factory=dict)


def _assessment_drafts(outcome, graph: SkillGraphContext) -> list[ResumeSkillDraft]:
    labels = graph.label_by_key
    return [
        ResumeSkillDraft(
            skill=a.skill,
            label=labels.get(a.skill, a.skill),
            level=round(float(a.level), 2),
            evidence=[str(e) for e in a.evidence],
            source=getattr(a, "source", "resume") or "resume",
        )
        for a in outcome.assessments
        if float(a.level) > 0
    ]


@router.post("/resume-preview", response_model=ResumePreviewResponse)
async def resume_preview(
    body: ResumePreviewRequest,
    graph: SkillGraphContext = Depends(get_skill_graph),
    llm_client: LLMClient | None = Depends(get_llm_client),
    employee_id: str = Depends(get_current_user_id),
    supabase=Depends(get_required_supabase_client),
    _rl: None = Depends(PARSE_RATE_LIMIT),
):
    """Run the resume pipeline and return proposed skills WITHOUT saving."""
    def _load() -> tuple[dict, dict]:
        job_response = (
            supabase.table("llm_parse_jobs")
            .select("id,document_id,parse_type,status,parsed_employee_id,raw_response")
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

    job, document = await asyncio.to_thread(_load)

    if str(job["document_id"]) != body.document_id:
        raise HTTPException(status_code=400, detail="Parse job does not belong to this document")
    if str(document["uploaded_by"]) != employee_id:
        raise HTTPException(status_code=403, detail="You cannot parse another user's document")
    if job["parse_type"] != "resume" or document["file_type"] != "resume":
        raise HTTPException(status_code=400, detail="Only resume parse jobs are supported")

    # Already-previewed (or already-applied) jobs replay their stored result.
    if job["status"] == "completed" and (job.get("raw_response") or {}).get("skill_preview"):
        raw = job["raw_response"]
        if job.get("parsed_employee_id"):
            raise HTTPException(
                status_code=409,
                detail="This resume was already applied.",
            )
        return ResumePreviewResponse(
            job_id=body.llm_parse_job_id,
            status="completed",
            skills=[
                ResumeSkillDraft.model_validate(item)
                for item in raw["skill_preview"]
            ],
            unmatched_labels=raw.get("unmatched_labels") or [],
            grounded_dropped=raw.get("grounded_dropped") or 0,
            skills_only=bool(raw.get("parser_mode") == "jev-only"),
        )

    # Checked BEFORE the claim: a 503 raised after claiming would leave the
    # job row stuck in "processing" forever, and every retry would 409.
    if body.skills_only:
        require_decision_model(feature="Skills only parsing")
    else:
        require_generative_tasks(
            llm_client,
            [Task.RESUME_PARSING],
            feature="Resume parsing",
        )

    if not await asyncio.to_thread(_claim_parse_job, supabase, body.llm_parse_job_id):
        raise HTTPException(status_code=409, detail="This resume is already being parsed")

    try:
        suffix = Path(document["file_name"]).suffix.lower()
        if suffix not in (".txt", ".pdf", ".docx"):
            raise ValueError(
                f"Unsupported resume type '{suffix}'. Supported: .txt, .pdf, .docx"
            )

        file_bytes = await asyncio.to_thread(
            download_document_bytes, supabase, document["storage_path"]
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir) / f"resume{suffix}"
            temp_path.write_bytes(file_bytes)
            resume_text = await asyncio.to_thread(extract_text, temp_path)
        if not resume_text.strip():
            raise ValueError("No readable text was found in the uploaded resume")

        from skill_gap_system.parsing.resume_parser import parse_resume_skills
        from skill_gap_system.parsing.pii_scrubber import scrub_pii
        from skill_gap_system.skill_analysis.employee_leveler import assess_employee_skills
        from skill_gap_system.skill_analysis.normalizer import SkillNormalizer

        scrub_result = await scrub_pii(
            resume_text, llm_client, verify_with_llm=True,
            skills_only=body.skills_only,
        )
        leveling_view = await parse_resume_skills(
            scrub_result.redacted_text, employee_id, llm_client, graph,
            skills_only=body.skills_only,
        )
        normalizer = SkillNormalizer(llm_client, graph)
        outcome = await assess_employee_skills(
            leveling_view, normalizer, llm_client, source="resume",
            skills_only=body.skills_only,
        )

        # Derived parents never persist; their levels come from aspects.
        if getattr(graph, "aspects", None):
            outcome.assessments = [
                a for a in outcome.assessments if not graph.has_aspects(a.skill)
            ]

        drafts = _assessment_drafts(outcome, graph)

        # Store the preview on the job row so refresh/apply never re-parse.
        (
            supabase.table("llm_parse_jobs")
            .update({
                "status": "completed",
                "raw_response": {
                    "skill_preview": [d.model_dump(mode="json") for d in drafts],
                    "unmatched_labels": outcome.unmatched_labels,
                    "grounded_dropped": outcome.grounded_dropped,
                    "parser_mode": "jev-only" if body.skills_only else "llm",
                    "awaiting_apply": True,
                },
                "error_message": None,
            })
            .eq("id", body.llm_parse_job_id)
            .execute()
        )
        return ResumePreviewResponse(
            job_id=body.llm_parse_job_id,
            status="completed",
            skills=drafts,
            unmatched_labels=outcome.unmatched_labels,
            grounded_dropped=outcome.grounded_dropped,
            skills_only=body.skills_only,
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception(
            "Resume preview job %s failed for employee %s",
            body.llm_parse_job_id, employee_id,
        )
        (
            supabase.table("llm_parse_jobs")
            .update({
                "status": "failed",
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
            detail=safe_error_detail(exc, "Resume parsing failed")[:600],
        ) from exc


@router.post("/resume-apply", response_model=ResumeApplyResponse)
async def resume_apply(
    body: ResumeApplyRequest,
    graph: SkillGraphContext = Depends(get_skill_graph),
    employee_id: str = Depends(get_current_user_id),
    supabase=Depends(get_required_supabase_client),
    _rl: None = Depends(PARSE_RATE_LIMIT),
):
    """Persist the user-reviewed (possibly edited) skill assessments."""
    def _load() -> dict:
        job_response = (
            supabase.table("llm_parse_jobs")
            .select("id,document_id,parse_type,status,parsed_employee_id,raw_response")
            .eq("id", body.llm_parse_job_id)
            .execute()
        )
        jobs = list(job_response.data or [])
        if not jobs:
            raise HTTPException(status_code=404, detail="Parse job not found")
        return jobs[0]

    job = await asyncio.to_thread(_load)
    if str(job["document_id"]) != body.document_id:
        raise HTTPException(status_code=400, detail="Parse job does not belong to this document")
    if job["parse_type"] != "resume":
        raise HTTPException(status_code=400, detail="Only resume parse jobs are supported")
    if job["status"] == "completed" and job.get("parsed_employee_id"):
        raise HTTPException(status_code=409, detail="This resume was already applied.")
    raw = job.get("raw_response") or {}
    if not raw.get("skill_preview") and not body.skills:
        raise HTTPException(status_code=409, detail="Run the preview first.")

    from skill_gap_system.supabase_store import persist_resume_assessments
    from skill_gap_system.skill_analysis.employee_leveler import EmployeeSkillAssessment

    # Trust, but verify: the client may have edited levels or dropped rows,
    # but every skill key must exist on the graph and levels must be in range.
    lower_to_actual = {key.lower(): key for key in graph.keys}
    assessments = []
    seen: dict[str, EmployeeSkillAssessment] = {}
    for item in body.skills:
        level = round(float(item.level), 2)
        if level <= 0:
            continue
        key = item.skill if graph.known(item.skill) else lower_to_actual.get(item.skill.lower(), "")
        if not key or not graph.known(key):
            raise HTTPException(
                status_code=422,
                detail=f"Unknown skill “{item.skill}”.",
            )
        if getattr(graph, "aspects", None) and graph.has_aspects(key):
            continue  # derived parents derive from aspects, never persist
        level = max(1.0, min(5.0, level))
        existing = seen.get(key)
        if existing is None or level > existing.level:
            seen[key] = EmployeeSkillAssessment(
                skill=key,
                level=level,
                evidence=[str(e) for e in item.evidence if str(e).strip()],
                source="cascade" if item.source == "cascade" else "resume",
            )
    assessments = list(seen.values())

    # Prerequisite cascade: keep the same invariant the one-shot path enforces.
    from skill_gap_system.skill_analysis.cascade import enforce_cascade_for_levels

    assessed_levels = {a.skill: a.level for a in assessments}
    cascaded_levels, _ = enforce_cascade_for_levels(graph, assessed_levels)
    present = set(assessed_levels)
    for skill, level in sorted(cascaded_levels.items()):
        if level > 0 and skill not in present and not (
            getattr(graph, "aspects", None) and graph.has_aspects(skill)
        ):
            assessments.append(EmployeeSkillAssessment(
                skill=skill,
                level=level,
                evidence=["Auto-assigned via prerequisite cascade"],
                source="cascade",
            ))
            present.add(skill)

    try:
        skill_levels = persist_resume_assessments(supabase, employee_id, assessments)
    except Exception as exc:
        logger.exception("Resume apply job %s failed", body.llm_parse_job_id)
        raise HTTPException(
            status_code=500,
            detail=safe_error_detail(exc, "Saving your skills failed")[:600],
        ) from exc

    (
        supabase.table("llm_parse_jobs")
        .update({
            "parsed_employee_id": employee_id,
            "raw_response": {**raw, "applied_skill_levels": skill_levels,
                             "awaiting_apply": False},
        })
        .eq("id", body.llm_parse_job_id)
        .execute()
    )
    return ResumeApplyResponse(
        job_id=body.llm_parse_job_id,
        status="completed",
        skills_added=len(skill_levels),
        skill_levels=skill_levels,
    )
