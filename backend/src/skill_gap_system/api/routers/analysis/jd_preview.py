"""JD parse preview + publish.

Two-step alternative to the one-shot ``/trigger-jd-parse``:

    POST /analysis/jd-preview    parse a JD, return the proposed role draft
                                 WITHOUT writing anything to the database
    POST /analysis/jd-publish    persist an (optionally admin-edited) draft
                                 as a real role

The preview is stored on the parse job row (status ``completed`` with
``raw_response`` and ``parsed_role_id`` left NULL), so a browser refresh
or a publish minutes later does not need to re-run the expensive parse.
"""
from __future__ import annotations

import asyncio
import logging
import tempfile
import uuid
from pathlib import Path

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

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
from skill_gap_system.shared.json_utils import single_line_text
from skill_gap_system.parsing.file_extract import extract_text
from skill_gap_system.skill_analysis.skill_graph import SkillGraphContext
from skill_gap_system.shared.llm.client import LLMClient
from skill_gap_system.shared.llm.registry import Task
from skill_gap_system.supabase_store import create_published_role
from skill_gap_system.supabase_store import download_document_bytes


logger = logging.getLogger(__name__)


class JdRequirementDraft(BaseModel):
    skill: str
    label: str = ""
    required_level: int = Field(ge=1, le=5)
    evidence: list[str] = Field(default_factory=list)


class JdOptionDraft(BaseModel):
    label: str
    skills: list[JdRequirementDraft] = Field(default_factory=list)


class JdGroupDraft(BaseModel):
    group_label: str
    options: list[JdOptionDraft] = Field(default_factory=list)


class JdRoleDraft(BaseModel):
    """The editable role proposal shown to the admin before publishing."""

    role_name: str

    @field_validator("role_name", mode="before")
    @classmethod
    def _one_line_role_name(cls, value) -> str:
        """Clean even drafts cached before the parser was fixed: a role name
        is one line, never {"text": "..."} or an echoed job description."""
        return single_line_text(value, max_len=160) or "Untitled role"
    mandatory: list[JdRequirementDraft] = Field(default_factory=list)
    alternative_groups: list[JdGroupDraft] = Field(default_factory=list)
    unmatched_labels: list[str] = Field(default_factory=list)
    unsupported_requirements: list[str] = Field(default_factory=list)
    parser_mode: str = "llm"


class JdPreviewRequest(BaseModel):
    document_id: str
    llm_parse_job_id: str
    #: Decision-model-only parse (mirrors the resume uploader's
    #: skills_only): skip generative LLM leveling, use Jev/Drex for levels.
    decision_only: bool = False


class JdPreviewResponse(BaseModel):
    job_id: str
    status: str
    draft: JdRoleDraft | None = None


class JdPublishRequest(BaseModel):
    document_id: str
    llm_parse_job_id: str
    draft: JdRoleDraft


class JdPublishResponse(BaseModel):
    job_id: str
    role_id: str
    role_key: str
    role_name: str


def _parse_to_draft(
    job_text: str,
    job_id: str,
    graph: SkillGraphContext,
    llm_client: LLMClient | None,
    *,
    decision_only: bool = False,
) -> JdRoleDraft:
    """Run the JD pipeline over extracted text and produce the editable draft.

    With ``decision_only`` the leveling runs through the decision model
    (Jev/Drex) exactly like the resume uploader's skills-only mode.
    """
    from skill_gap_system.parsing.jd_parser import parse_jd_text
    from skill_gap_system.skill_analysis.job_requirement_leveler import resolve_job_requirements
    from skill_gap_system.skill_analysis.normalizer import SkillNormalizer

    async def _run() -> JdRoleDraft:
        parsed_job = await parse_jd_text(
            job_text, job_id, llm_client, graph,
            decision_only=decision_only,
        )
        outcome = await resolve_job_requirements(
            parsed_job,
            SkillNormalizer(llm_client, graph),
            llm_client,
            decision_only=decision_only,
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

        # Attach graph labels so the UI can show names, not raw keys.
        labels = graph.label_by_key

        def with_label(req) -> JdRequirementDraft:
            return JdRequirementDraft(
                skill=req.skill,
                label=labels.get(req.skill, req.skill),
                required_level=max(1, min(5, round(float(req.required_level)))),
                evidence=[str(e) for e in req.evidence],
            )

        return JdRoleDraft(
            role_name=resolved_role.title.strip() or "Draft role",
            mandatory=[with_label(r) for r in resolved_role.mandatory],
            alternative_groups=[
                JdGroupDraft(
                    group_label=g.group_label,
                    options=[
                        JdOptionDraft(
                            label=o.label,
                            skills=[with_label(r) for r in o.skills],
                        )
                        for o in g.options
                    ],
                )
                for g in resolved_role.alternative_groups
            ],
            unmatched_labels=outcome.unmatched_labels,
            unsupported_requirements=outcome.unsupported_requirements,
            parser_mode="jev-only" if decision_only else "llm",
        )

    return _run()


async def _extract_job_text(supabase, document: dict) -> str:
    """Download the JD from storage and pull out its text."""
    suffix = Path(document["file_name"]).suffix.lower()
    if suffix not in (".txt", ".pdf", ".docx"):
        raise ValueError(f"Unsupported JD type '{suffix}'. Supported: .txt, .pdf, .docx")

    file_bytes = await asyncio.to_thread(
        download_document_bytes, supabase, document["storage_path"]
    )
    with tempfile.TemporaryDirectory() as temp_dir:
        temp_path = Path(temp_dir) / f"job-description{suffix}"
        temp_path.write_bytes(file_bytes)
        job_text = await asyncio.to_thread(extract_text, temp_path)
    if not job_text.strip():
        raise ValueError("No readable text was found in the uploaded job description")
    return job_text


async def _load_job_and_document(supabase, document_id: str, job_id: str, admin_id: str):
    """Shared ownership/consistency checks for preview and publish."""
    job_response = (
        supabase.table("llm_parse_jobs")
        .select("id,document_id,parse_type,status,parsed_role_id,raw_response")
        .eq("id", job_id)
        .execute()
    )
    jobs = list(job_response.data or [])
    if not jobs:
        raise HTTPException(status_code=404, detail="Parse job not found")
    job = jobs[0]
    document_response = (
        supabase.table("documents")
        .select("id,uploaded_by,file_name,file_type,storage_path")
        .eq("id", document_id)
        .execute()
    )
    documents = list(document_response.data or [])
    if not documents:
        raise HTTPException(status_code=404, detail="Document not found")
    document = documents[0]
    if str(job["document_id"]) != document_id:
        raise HTTPException(status_code=400, detail="Parse job does not belong to this document")
    if str(document["uploaded_by"]) != admin_id:
        raise HTTPException(status_code=403, detail="You cannot parse another user's document")
    if job["parse_type"] != "job_description" or document["file_type"] != "job_description":
        raise HTTPException(status_code=400, detail="A job-description parse job is required")
    return job, document


async def _preview_draft(
    supabase,
    job: dict,
    document: dict,
    graph,
    llm_client,
    *,
    decision_only: bool = False,
) -> JdRoleDraft:
    """Return the stored draft when the job already completed, else parse."""
    if job["status"] == "completed" and (job.get("raw_response") or {}).get("role_draft"):
        return JdRoleDraft.model_validate(job["raw_response"]["role_draft"])

    # Checked BEFORE the claim: a 503 raised after claiming would leave the
    # row stuck in "processing" and every retry would then 409.
    if decision_only:
        require_decision_model(
            feature="Decision-model-only JD parsing", audience="admin"
        )
    else:
        require_generative_tasks(
            llm_client,
            [Task.JD_PARSING],
            feature="JD parsing",
            audience="admin",
        )

    if not await asyncio.to_thread(_claim_parse_job, supabase, job["id"], allow_failed=True):
        raise HTTPException(status_code=409, detail="This job description is already being parsed")

    try:
        job_text = await _extract_job_text(supabase, document)
        draft = await _parse_to_draft(
            job_text, job["id"], graph, llm_client,
            decision_only=decision_only,
        )
    except Exception as exc:
        # Release the claim so the admin can retry the preview.
        (
            supabase.table("llm_parse_jobs")
            .update({
                "status": "failed",
                "error_message": str(exc)[:2000],
            })
            .eq("id", job["id"])
            .execute()
        )
        raise

    # Persist the draft so a refresh or later publish never re-parses.
    previous_raw = job.get("raw_response") or {}
    (
        supabase.table("llm_parse_jobs")
        .update({
            "status": "completed",
            "raw_response": {**previous_raw, "role_draft": draft.model_dump(mode="json")},
            "error_message": None,
        })
        .eq("id", job["id"])
        .execute()
    )
    return draft


@router.post("/jd-preview", response_model=JdPreviewResponse)
async def jd_preview(
    body: JdPreviewRequest,
    graph: SkillGraphContext = Depends(get_skill_graph),
    llm_client: LLMClient | None = Depends(get_llm_client),
    admin_id: str = Depends(get_current_user_id),
    supabase=Depends(get_required_supabase_client),
    _rl: None = Depends(PARSE_RATE_LIMIT),
):
    """Parse a JD and return the proposed role WITHOUT publishing it."""
    def _check_admin() -> None:
        if effective_user_type(supabase, admin_id) != "admin":
            raise HTTPException(status_code=403, detail="Administrator access required")

    await asyncio.to_thread(_check_admin)
    job, document = await _load_job_and_document(supabase, body.document_id, body.llm_parse_job_id, admin_id)

    try:
        draft = await _preview_draft(
            supabase,
            job,
            document,
            graph,
            llm_client,
            decision_only=body.decision_only,
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("JD preview for job %s failed", body.llm_parse_job_id)
        llm_http = llm_error_to_http(exc)
        if llm_http is not None:
            raise llm_http from exc
        raise HTTPException(
            status_code=500,
            detail=safe_error_detail(exc, "JD parsing failed"),
        ) from exc
    return JdPreviewResponse(job_id=body.llm_parse_job_id, status="completed", draft=draft)


@router.post("/jd-publish", response_model=JdPublishResponse)
async def jd_publish(
    body: JdPublishRequest,
    graph: SkillGraphContext = Depends(get_skill_graph),
    admin_id: str = Depends(get_current_user_id),
    supabase=Depends(get_required_supabase_client),
    _rl: None = Depends(PARSE_RATE_LIMIT),
):
    """Persist an admin-reviewed (possibly edited) role draft."""
    def _check_admin() -> None:
        if effective_user_type(supabase, admin_id) != "admin":
            raise HTTPException(status_code=403, detail="Administrator access required")

    await asyncio.to_thread(_check_admin)
    job, _document = await _load_job_and_document(supabase, body.document_id, body.llm_parse_job_id, admin_id)

    if job["status"] == "completed" and job.get("parsed_role_id"):
        raise HTTPException(
            status_code=409,
            detail="This job description was already published.",
        )

    draft = body.draft
    if not draft.role_name.strip():
        raise HTTPException(status_code=422, detail="The role needs a name.")
    if not draft.mandatory and not any(
        option.skills for group in draft.alternative_groups for option in group.options
    ):
        raise HTTPException(
            status_code=422,
            detail="Add at least one required skill before publishing.",
        )

    # Validate every skill key against the graph and re-apply the cascade so
    # admin edits keep the prerequisite invariant.
    lower_to_actual = {key.lower(): key for key in graph.keys}

    def resolve_skill(key: str) -> str:
        actual = key if graph.known(key) else lower_to_actual.get(key.lower(), "")
        if not actual or not graph.known(actual):
            raise HTTPException(
                status_code=422,
                detail=f"Unknown skill “{key}”. Create it in the Skills tab first.",
            )
        return actual

    from skill_gap_system.skill_analysis.models import (
        ResolvedAlternativeGroup,
        ResolvedAlternativeOption,
        ResolvedRequirement,
        ResolvedRole,
    )

    def build_requirements(items: list[JdRequirementDraft]) -> list[ResolvedRequirement]:
        merged: dict[str, ResolvedRequirement] = {}
        for item in items:
            skill = resolve_skill(item.skill)
            level = max(1, min(5, int(item.required_level or 1)))
            existing = merged.get(skill)
            if existing is None or level > existing.required_level:
                merged[skill] = ResolvedRequirement(
                    skill=skill, required_level=float(level), evidence=item.evidence,
                )
        return list(merged.values())

    try:
        resolved = ResolvedRole(
            job_id=body.llm_parse_job_id,
            title=draft.role_name.strip(),
            mandatory=build_requirements(draft.mandatory),
            alternative_groups=[
                ResolvedAlternativeGroup(
                    group_label=group.group_label.strip() or "Options",
                    options=[
                        ResolvedAlternativeOption(
                            label=option.label.strip() or "Option",
                            skills=build_requirements(option.skills),
                        )
                        for option in group.options
                        if option.skills
                    ],
                )
                for group in draft.alternative_groups
                if group.options
            ],
        )
        # De-duplicate empty options/groups produced by the filtering above.
        resolved.alternative_groups = [
            group for group in resolved.alternative_groups if group.options
        ]
        resolved.mandatory, _ = _cascade_requirement_list(
            graph, _positive_requirements(resolved.mandatory),
        )
        mandatory_levels = {
            requirement.skill: requirement.required_level
            for requirement in resolved.mandatory
        }
        for group in resolved.alternative_groups:
            for option in group.options:
                option.skills, _ = _cascade_requirement_list(
                    graph,
                    _positive_requirements(option.skills),
                    baseline_levels=mandatory_levels,
                )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=422,
            detail=safe_error_detail(exc, "The edited role draft is invalid."),
        ) from exc

    if not resolved.mandatory and not resolved.alternative_groups:
        raise HTTPException(
            status_code=422,
            detail="Add at least one required skill before publishing.",
        )

    role_key = _role_key(resolved.title, uuid.uuid4().hex)
    try:
        role_row = create_published_role(
            supabase,
            document_id=body.document_id,
            role_key=role_key,
            role=resolved,
        )
    except Exception as exc:
        logger.exception("JD publish for job %s failed", body.llm_parse_job_id)
        raise HTTPException(
            status_code=500,
            detail=safe_error_detail(exc, "Publishing the role failed"),
        ) from exc

    role_id = str(role_row["id"])
    previous_raw = job.get("raw_response") or {}
    (
        supabase.table("llm_parse_jobs")
        .update({
            "parsed_role_id": role_id,
            "raw_response": {
                **previous_raw,
                "role_key": role_key,
                "role_name": role_row["name"],
                "published_from_draft": True,
            },
        })
        .eq("id", body.llm_parse_job_id)
        .execute()
    )
    return JdPublishResponse(
        job_id=body.llm_parse_job_id,
        role_id=role_id,
        role_key=role_key,
        role_name=role_row["name"],
    )
