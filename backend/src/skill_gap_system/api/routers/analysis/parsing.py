"""Resume parsing endpoints: the upload pipeline, profile derivation and
the admin test pipeline.

Every endpoint here spends LLM tokens, so each one requires a validated
Supabase token, is rate limited per user, and claims its parse job with a
conditional update so concurrent requests cannot double-spend.
"""
from __future__ import annotations

import asyncio
import logging
import os
import tempfile
from pathlib import Path
from typing import Optional

from fastapi import Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from skill_gap_system.api.demo_mode import effective_user_type
from skill_gap_system.api.dependencies import (
    get_current_user_id,
    get_llm_client,
    get_required_supabase_client,
    get_skill_graph,
    require_user_for_llm,
)
from skill_gap_system.api.rate_limit import PARSE_RATE_LIMIT, TEST_PIPELINE_RATE_LIMIT
from skill_gap_system.api.routers.analysis.common import (
    _cascade_requirement_list,
    _claim_parse_job,
    llm_error_to_http,
    require_decision_model,
    require_generative_tasks,
    router,
)
from skill_gap_system.api.upload_limits import (
    max_upload_bytes,
    read_upload_bounded,
    safe_error_detail,
    validate_document_suffix,
)
from skill_gap_system.parsing.file_extract import UnsupportedFileTypeError, extract_text
from skill_gap_system.skill_analysis.cascade import enforce_cascade_for_levels
from skill_gap_system.skill_analysis.gap_analyzer import analyze_skill_gap
from skill_gap_system.skill_analysis.models import EmployeeSkillAssessment
from skill_gap_system.skill_analysis.skill_graph import SkillGraphContext
from skill_gap_system.shared.llm.client import LLMClient
from skill_gap_system.shared.llm.registry import Task
from skill_gap_system.supabase_store import (
    persist_resume_assessments,
    persist_resume_profile,
)
from skill_gap_system.supabase_store import download_document_bytes


logger = logging.getLogger(__name__)



class TriggerParseRequest(BaseModel):
    document_id: str
    llm_parse_job_id: str
    #: User's "Skills only" choice: Jev extracts skills, profile auto-fill
    #: is skipped. Per-request, replacing the old env-driven JEV_ONLY for
    #: resume parsing.
    skills_only: bool = False


class TriggerParseResponse(BaseModel):
    job_id: str
    status: str
    skills_added: int
    skill_levels: dict[str, float] = Field(default_factory=dict)
    unmatched_labels: list[str] = Field(default_factory=list)
    profile_items_added: dict[str, int] = Field(default_factory=dict)
    profile_warning: str | None = None
    aspects_added: int = 0
    grounded_dropped: int = 0


@router.get("/limits")
def upload_limits_endpoint(
    user_id: str = Depends(get_current_user_id),
) -> dict:
    """The caps this API enforces, so the upload cards never hardcode them."""
    return {"max_upload_mb": max_upload_bytes() // (1024 * 1024)}


@router.post("/trigger-parse", response_model=TriggerParseResponse)
async def trigger_resume_parse(
    body: TriggerParseRequest,
    graph: SkillGraphContext = Depends(get_skill_graph),
    llm_client: LLMClient | None = Depends(get_llm_client),
    employee_id: str = Depends(get_current_user_id),
    supabase=Depends(get_required_supabase_client),
):
    """Parse one authenticated user's private resume and persist its skills."""

    def _load_job_and_document() -> tuple[dict, dict]:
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

    job, document = await asyncio.to_thread(_load_job_and_document)

    if str(job["document_id"]) != body.document_id:
        raise HTTPException(status_code=400, detail="Parse job does not belong to this document")
    if str(document["uploaded_by"]) != employee_id:
        raise HTTPException(status_code=403, detail="You cannot parse another user's document")
    if job["parse_type"] != "resume" or document["file_type"] != "resume":
        raise HTTPException(status_code=400, detail="Only resume parse jobs are supported")
    # Idempotent replay: a completed job returns its stored result instead of
    # re-running the (expensive) pipeline.
    if job["status"] == "completed":
        raw = job.get("raw_response") or {}
        levels = raw.get("skill_levels") or {}
        return TriggerParseResponse(
            job_id=body.llm_parse_job_id,
            status="completed",
            skills_added=len(levels),
            skill_levels=levels,
            unmatched_labels=raw.get("unmatched_labels") or [],
            profile_items_added=raw.get("profile_items_added") or {},
            profile_warning=raw.get("profile_warning"),
            aspects_added=raw.get("aspects_added") or 0,
            grounded_dropped=raw.get("grounded_dropped") or 0,
        )
    # Checked BEFORE the claim: a 503 raised after claiming would leave the
    # job row stuck in "processing" forever (no try/except covers it), and
    # every retry would then 409.
    if body.skills_only:
        require_decision_model(feature="Skills only parsing")
    else:
        # Extraction is the only stage with no substitute: PII checks,
        # normalization and leveling all fall back to the decision model (or
        # their deterministic path) when no LLM serves their task, so they
        # must never block a parse that can run.
        require_generative_tasks(
            llm_client,
            [Task.RESUME_PARSING],
            feature="Resume parsing",
        )

    # Atomic claim: only ONE concurrent request can flip pending/failed ->
    # processing. Everyone else gets 409 instead of double-spending LLM
    # tokens on the same document.
    if not await asyncio.to_thread(
        _claim_parse_job, supabase, body.llm_parse_job_id
    ):
        raise HTTPException(status_code=409, detail="This resume is already being parsed")

    profile_items: dict[str, int] = {}
    try:
        suffix = Path(document["file_name"]).suffix.lower()
        if suffix not in (".txt", ".pdf", ".docx"):
            raise ValueError(
                f"Unsupported resume type '{suffix}'. Supported: .txt, .pdf, .docx"
            )

        file_bytes = await asyncio.to_thread(
            download_document_bytes,
            supabase,
            document["storage_path"],
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir) / f"resume{suffix}"
            temp_path.write_bytes(file_bytes)
            resume_text = await asyncio.to_thread(extract_text, temp_path)
        if not resume_text.strip():
            raise ValueError("No readable text was found in the uploaded resume")

        from skill_gap_system.parsing.resume_parser import parse_resume_text, parse_resume_skills, SKILLS_ONLY_PROMPT
        from skill_gap_system.parsing.pii_scrubber import scrub_pii
        from skill_gap_system.skill_analysis.employee_leveler import assess_employee_skills
        from skill_gap_system.skill_analysis.normalizer import SkillNormalizer

        from skill_gap_system.skill_analysis.resume_rubric import assessment_fingerprint, RUBRIC_VERSION
        from skill_gap_system.skill_analysis.prompts import EMPLOYEE_LEVELING_SYSTEM_PROMPT, NORMALIZE_SKILLS_SYSTEM_PROMPT
        from skill_gap_system.parsing.prompts import PII_VERIFY_SYSTEM_PROMPT
        from skill_gap_system.skill_analysis.employee_leveler import EmployeeAssessmentOutcome
        fingerprint = assessment_fingerprint(resume_text, graph.render_for_prompt(), [
            "skills-first-v1", SKILLS_ONLY_PROMPT, PII_VERIFY_SYSTEM_PROMPT,
            NORMALIZE_SKILLS_SYSTEM_PROMPT, EMPLOYEE_LEVELING_SYSTEM_PROMPT]
            + (["jev-only-v1"] if body.skills_only else []))
        # Persistent, employee-scoped reuse survives server restarts. Never reuse
        # an older rubric or a result from another employee or skill catalogue.
        cached_jobs = list(supabase.table("llm_parse_jobs").select("raw_response")
            .eq("parsed_employee_id", employee_id).eq("parse_type", "resume")
            .eq("status", "completed").eq("raw_response->>assessment_fingerprint", fingerprint)
            .order("created_at", desc=False).limit(1).execute().data or [])
        cached_assessment = cached_jobs[0]["raw_response"] if cached_jobs else None

        # Skills are the primary result. Profile enrichment is attempted only
        # after validated assessments have been saved.
        from skill_gap_system.parsing.models import ParsedResume
        from skill_gap_system.parsing.pii_scrubber import PIIScrubResult
        if cached_assessment is not None:
            leveling_view = ParsedResume.model_validate(cached_assessment["parsed_resume"])
            scrub_result = PIIScrubResult(redacted_text=leveling_view.raw_text,
                **cached_assessment.get("pii_scrub", {}))
            outcome = EmployeeAssessmentOutcome(
                assessments=[EmployeeSkillAssessment.model_validate(item) for item in cached_assessment["assessments"]],
                unmatched_labels=cached_assessment.get("unmatched_labels", []),
                matched_map=cached_assessment.get("matched_map", {}),
            )
        else:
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

        # Skills WITH aspects are never AI-assigned directly, their levels
        # derive from aspect sub-skills. Drop any such assessments the LLM
        # produced so only leaf skills persist (prevents stale direct rows
        # from shadowing the derived average).
        if getattr(graph, "aspects", None):
            before = len(outcome.assessments)
            outcome.assessments = [
                a for a in outcome.assessments if not graph.has_aspects(a.skill)
            ]
            dropped = before - len(outcome.assessments)
            if dropped:
                logger.info(
                    "Resume parse job %s: dropped %d derived-parent assessment(s); "
                    "their levels will be computed from aspects",
                    body.llm_parse_job_id, dropped,
                )
        # Prerequisite cascade (same enforcement the test pipeline applies):
        # any graph prerequisite the LLM's level assignments imply but did not
        # extract is filled in deterministically before anything is persisted.
        # Idempotent on the cached path, where cascade rows are already present.
        assessed_levels = {a.skill: a.level for a in outcome.assessments}
        cascaded_levels, _ = enforce_cascade_for_levels(graph, assessed_levels)
        assessed_skills = set(assessed_levels)
        added_by_cascade = 0
        for skill, level in sorted(cascaded_levels.items()):
            if level > 0 and skill not in assessed_skills:
                outcome.assessments.append(EmployeeSkillAssessment(
                    skill=skill,
                    level=level,
                    evidence=["Auto-assigned via prerequisite cascade"],
                    source="cascade",
                ))
                added_by_cascade += 1
        if added_by_cascade:
            logger.info(
                "Resume parse job %s: prerequisite cascade added %d skill(s) for employee %s",
                body.llm_parse_job_id, added_by_cascade, employee_id,
            )

        skill_levels = persist_resume_assessments(
            supabase,
            employee_id,
            outcome.assessments,
        )

        # Jev aspect profiler runs as a background task overlapping the
        # profile-enrichment LLM parse below (they share only the resume
        # text). No-op fast path when unconfigured or aspect-less.
        prof_task = None
        if getattr(graph, "aspects", None):
            try:
                from skill_gap_system.shared.jev import profile_aspects

                prof_task = asyncio.create_task(
                    profile_aspects(leveling_view.raw_text, graph)
                )
            except Exception as exc:
                logger.warning("Aspect profiler did not start for job %s: %s",
                               body.llm_parse_job_id, exc)

        profile_warning = None
        try:
            if body.skills_only:
                # No free-text extractor in this mode - skills are complete,
                # profile sections are intentionally left untouched.
                profile_warning = (
                    "Skills only: skills were assessed with Jev; profile "
                    "auto-fill (work history, education, bio) was skipped."
                )
            else:
                parsed_resume = await parse_resume_text(
                    resume_text, employee_id, llm_client, graph,
                    skills_only=body.skills_only,
                )
                profile_items = persist_resume_profile(supabase, employee_id, parsed_resume)
        except Exception:
            logger.warning("Skills saved; optional profile enrichment failed for job %s", body.llm_parse_job_id)
            profile_warning = "Skills saved. Profile auto-fill could not finish; existing profile details were kept."

        # Collect the profiler (ran concurrently with the parse above) and
        # persist parent-scoped Scores as contextual levels.
        aspects_added = 0
        if prof_task is not None:
            try:
                from types import SimpleNamespace

                from skill_gap_system.supabase_store import (
                    persist_employee_aspect_changes,
                )

                profiled = await prof_task
                if profiled:
                    persist_employee_aspect_changes(
                        supabase,
                        employee_id,
                        [
                            SimpleNamespace(parent=p, aspect=a, new_level=lvl)
                            for (p, a), lvl in sorted(profiled.items())
                        ],
                        source="llm",
                    )
                    aspects_added = len(profiled)
                    logger.info(
                        "Resume parse job %s: Jev profiled %d aspect level(s) for employee %s",
                        body.llm_parse_job_id, aspects_added, employee_id,
                    )
            except Exception as exc:
                logger.warning("Aspect profiling skipped for job %s: %s",
                               body.llm_parse_job_id, exc)

        # Store the redacted (not raw) text in the debug payload.
        stored_resume = leveling_view.model_dump(mode="json")
        raw_response = {
            "assessment_fingerprint": fingerprint,
            "rubric_version": RUBRIC_VERSION,
            "parser_mode": "jev-only" if body.skills_only else "llm",
            "assessment_reused": cached_assessment is not None,
            "parsed_resume": stored_resume,
            "pii_scrub": {
                "regex_findings": scrub_result.regex_findings,
                "llm_found_categories": scrub_result.llm_found_categories,
            },
            "assessments": [
                assessment.model_dump(mode="json")
                for assessment in outcome.assessments
            ],
            "matched_map": outcome.matched_map,
            "unmatched_labels": outcome.unmatched_labels,
            "skill_levels": skill_levels,
            "aspects_added": aspects_added,
            "grounded_dropped": outcome.grounded_dropped,
            "fallback_used": outcome.fallback_used,
            "leveler_warnings": outcome.leveler_warnings,
            "profile_items_added": profile_items,
            "profile_warning": profile_warning,
        }
        (
            supabase.table("llm_parse_jobs")
            .update({
                "status": "completed",
                "raw_response": raw_response,
                "parsed_employee_id": employee_id,
                "error_message": None,
            })
            .eq("id", body.llm_parse_job_id)
            .execute()
        )
        return TriggerParseResponse(
            job_id=body.llm_parse_job_id,
            status="completed",
            skills_added=len(skill_levels),
            skill_levels=skill_levels,
            unmatched_labels=outcome.unmatched_labels,
            profile_items_added=profile_items,
            profile_warning=profile_warning,
            aspects_added=aspects_added,
            grounded_dropped=outcome.grounded_dropped,
        )
    except HTTPException:
        # Guards raised outside/inside the pipeline: already a clean status
        # code, never wrap it (and never overwrite the job with a 500).
        raise
    except Exception as exc:
        logger.exception(
            "Resume parse job %s failed for employee %s",
            body.llm_parse_job_id,
            employee_id,
        )
        (
            supabase.table("llm_parse_jobs")
            .update({
                "status": "failed",
                "parsed_employee_id": employee_id,
                "error_message": str(exc)[:2000],
            })
            .eq("id", body.llm_parse_job_id)
            .execute()
        )
        # Configuration gaps are the admin's to fix, so they get the real,
        # actionable message instead of a generic 500.
        llm_http = llm_error_to_http(exc)
        if llm_http is not None:
            raise llm_http from exc
        # Report any profile rows saved before a subsequent persistence
        # failure. The raw exception text is NOT echoed to the client: it can
        # contain filesystem paths or provider API error bodies. The stored
        # error_message on the job row keeps the full detail for admins.
        saved = ", ".join(f"{count} {kind}" for kind, count in profile_items.items())
        detail = safe_error_detail(exc, "Resume parsing failed")
        if saved:
            detail += (
                f" Profile details WERE saved before the failure ({saved}); "
                "re-uploading will not duplicate them."
            )
        raise HTTPException(
            status_code=500,
            detail=detail[:600],
        ) from exc


@router.post("/derive-from-profile", response_model=TriggerParseResponse)
async def derive_from_profile(
    graph: SkillGraphContext = Depends(get_skill_graph),
    llm_client: LLMClient | None = Depends(get_llm_client),
    employee_id: str = Depends(get_current_user_id),
    supabase=Depends(get_required_supabase_client),
    _rl: None = Depends(PARSE_RATE_LIMIT),
):
    """Derive skill levels from the employee's structured profile instead of
    a resume file: experience, education, certifications, and achievements
    become the assessment text. Persists exactly like a resume parse
    (source='resume', self-assessed levels preserved, cascade-filled)."""
    from skill_gap_system.parsing.resume_parser import parse_resume_skills
    from skill_gap_system.skill_analysis.employee_leveler import assess_employee_skills
    from skill_gap_system.skill_analysis.normalizer import SkillNormalizer
    from skill_gap_system.shared.jev import is_jev_only

    if is_jev_only():
        require_decision_model(feature="Profile-based skill derivation")
    else:
        require_generative_tasks(
            llm_client,
            [Task.RESUME_PARSING],
            feature="Profile-based skill derivation",
        )

    def _rows(table: str):
        try:
            return list(
                supabase.table(table).select("*").eq("employee_id", employee_id).execute().data or []
            )
        except Exception:
            return []

    try:
        me = (
            supabase.table("employees").select("full_name,bio,location")
            .eq("id", employee_id).execute()
        )
        profile = (list(me.data or []) or [{}])[0]
        parts = []
        if profile.get("full_name"):
            parts.append(f"Name: {profile['full_name']}")
        for key in ("bio", "location"):
            if profile.get(key):
                parts.append(f"{key.capitalize()}: {profile[key]}")
        for row in _rows("employee_experience"):
            parts.append(
                f"Experience: {row.get('job_title', '')} at {row.get('company', '')} "
                f"({row.get('start_date') or '?'} to {row.get('end_date') or 'present'}). "
                f"{row.get('description') or ''}".strip()
            )
        for row in _rows("employee_education"):
            parts.append(
                f"Education: {row.get('degree') or ''} {row.get('field_of_study') or ''} "
                f"at {row.get('institution', '')}".strip()
            )
        for row in _rows("employee_certifications"):
            parts.append(f"Certification: {row.get('name', '')} by {row.get('issuer') or 'unknown issuer'}")
        for row in _rows("employee_publications"):
            parts.append(f"Publication: {row.get('title', '')}. {row.get('summary') or ''}".strip())
        for row in _rows("employee_awards"):
            parts.append(f"Award: {row.get('title', '')}. {row.get('description') or ''}".strip())
        for row in _rows("employee_achievements"):
            parts.append(f"Achievement: {row.get('title', '')}. {row.get('description') or ''}".strip())
        profile_text = "\n".join(p for p in parts if p.strip())
        if len(profile_text.strip()) < 40:
            raise HTTPException(
                400,
                "Your profile is nearly empty, add experience or education first.",
            )

        leveling_view = await parse_resume_skills(profile_text, employee_id, llm_client, graph)
        normalizer = SkillNormalizer(llm_client, graph)
        outcome = await assess_employee_skills(leveling_view, normalizer, llm_client, source="resume")

        if getattr(graph, "aspects", None):
            before = len(outcome.assessments)
            outcome.assessments = [
                a for a in outcome.assessments if not graph.has_aspects(a.skill)
            ]
            if len(outcome.assessments) != before:
                logger.info("Profile derive: dropped derived-parent assessments")

        assessed_levels = {a.skill: a.level for a in outcome.assessments}
        cascaded_levels, _ = enforce_cascade_for_levels(graph, assessed_levels)
        assessed_skills = set(assessed_levels)
        for skill, level in sorted(cascaded_levels.items()):
            if level > 0 and skill not in assessed_skills:
                outcome.assessments.append(EmployeeSkillAssessment(
                    skill=skill, level=level,
                    evidence=["Auto-assigned via prerequisite cascade"],
                    source="cascade",
                ))
        skill_levels = persist_resume_assessments(supabase, employee_id, outcome.assessments)

        aspects_added = 0
        if getattr(graph, "aspects", None):
            try:
                from types import SimpleNamespace

                from skill_gap_system.shared.jev import profile_aspects
                from skill_gap_system.supabase_store import persist_employee_aspect_changes

                profiled = await profile_aspects(profile_text, graph)
                if profiled:
                    persist_employee_aspect_changes(
                        supabase, employee_id,
                        [SimpleNamespace(parent=p, aspect=a, new_level=lvl)
                         for (p, a), lvl in sorted(profiled.items())],
                        source="llm",
                    )
                    aspects_added = len(profiled)
            except Exception as exc:
                logger.warning("Profile aspect profiling skipped: %s", exc)

        return TriggerParseResponse(
            job_id="profile",
            status="completed",
            skills_added=len(skill_levels),
            skill_levels=skill_levels,
            unmatched_labels=outcome.unmatched_labels,
            profile_items_added={},
            profile_warning=None,
            aspects_added=aspects_added,
            grounded_dropped=outcome.grounded_dropped,
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Profile skill derivation failed for %s", employee_id)
        llm_http = llm_error_to_http(exc)
        if llm_http is not None:
            raise llm_http from exc
        raise HTTPException(
            500, safe_error_detail(exc, "Skill derivation failed")
        ) from exc


@router.post("/test-pipeline")
async def test_pipeline_endpoint(    graph: SkillGraphContext = Depends(get_skill_graph),
    llm_client: LLMClient | None = Depends(get_llm_client),
    resume_file: Optional[UploadFile] = File(None),
    job_file: Optional[UploadFile] = File(None),
    admin_id: str = Depends(require_user_for_llm),
    supabase=Depends(get_required_supabase_client),
    _rl: None = Depends(TEST_PIPELINE_RATE_LIMIT),
):
    """Runs the full LLM pipeline step-by-step for the test UI.

    Admin-only: this endpoint makes real LLM calls with the platform's API
    keys, so an unauthenticated caller would be an open token-drain. The
    frontend already gates the page behind the admin profile; now the API
    enforces it too."""
    if effective_user_type(supabase, admin_id) != "admin":
        raise HTTPException(status_code=403, detail="Administrator access required")
    from skill_gap_system.parsing.resume_parser import parse_resume_text
    from skill_gap_system.parsing.jd_parser import parse_jd_text
    from skill_gap_system.parsing.pii_scrubber import (
        redact_resume_for_leveling,
        scrub_pii,
    )
    from skill_gap_system.skill_analysis.normalizer import SkillNormalizer
    from skill_gap_system.skill_analysis.employee_leveler import assess_employee_skills
    from skill_gap_system.skill_analysis.job_requirement_leveler import resolve_job_requirements
    from skill_gap_system.shared.jev import is_jev_only

    if not resume_file and not job_file:
        raise HTTPException(400, "Must upload at least one file (resume or job description).")

    async def _extract_text(upload: UploadFile) -> str:
        suffix = validate_document_suffix(upload.filename)
        data = await read_upload_bounded(upload)
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(data)
            tmp_path = tmp.name
        try:
            return extract_text(tmp_path)
        except UnsupportedFileTypeError as e:
            raise HTTPException(400, str(e))
        finally:
            os.unlink(tmp_path)

    if is_jev_only():
        require_decision_model(
            feature="The test pipeline", audience="admin"
        )
    else:
        needed: list[Task] = []
        if resume_file:
            needed.append(Task.RESUME_PARSING)
        if job_file:
            needed.append(Task.JD_PARSING)
        require_generative_tasks(
            llm_client, needed, feature="The test pipeline", audience="admin"
        )

    normalizer = SkillNormalizer(llm_client, graph)

    parsed_resume = None
    emp_outcome = None
    if resume_file:
        resume_raw = await _extract_text(resume_file)
        if resume_raw.strip():
            # Parse unredacted (the test UI shows the real extraction), then
            # redact only what feeds normalization/leveling.
            parsed_resume = await parse_resume_text(resume_raw, "test-emp", llm_client, graph)
            scrub_result = await scrub_pii(resume_raw, llm_client, verify_with_llm=True)
            leveling_view = redact_resume_for_leveling(parsed_resume, scrub_result.redacted_text)
            emp_outcome = await assess_employee_skills(leveling_view, normalizer, llm_client)

    parsed_job = None
    job_outcome = None
    if job_file:
        job_raw = await _extract_text(job_file)
        if job_raw.strip():
            parsed_job = await parse_jd_text(job_raw, "test-job", llm_client, graph)
            job_outcome = await resolve_job_requirements(parsed_job, normalizer, llm_client)

    # 3.5 Cascade Enforcement
    # Fill in missing prerequisites deterministically based on the skill graph
    emp_cascade_changes = []
    emp_assessments = []
    if emp_outcome:
        emp_levels = {a.skill: a.level for a in emp_outcome.assessments}
        emp_cascade_levels, emp_cascade_changes = enforce_cascade_for_levels(graph, emp_levels)
        
        # Merge cascaded skills back into the employee assessments
        emp_assessments = list(emp_outcome.assessments)
        emp_skill_keys = {a.skill for a in emp_assessments}
        for skill, level in emp_cascade_levels.items():
            if skill not in emp_skill_keys:
                emp_assessments.append(EmployeeSkillAssessment(
                    skill=skill,
                    level=level,
                    evidence=["Auto-assigned via prerequisite cascade"],
                    source="cascade"
                ))

    job_cascade_changes = []
    resolved_role = None
    if job_outcome and job_outcome.role:
        resolved_role = job_outcome.role

        # Mandatory requirements form one independent cascade branch.
        resolved_role.mandatory, mandatory_changes = _cascade_requirement_list(
            graph, resolved_role.mandatory
        )
        job_cascade_changes.extend(mandatory_changes)
        mandatory_levels = {
            requirement.skill: requirement.required_level
            for requirement in resolved_role.mandatory
        }

        # Every alternative option is cascaded independently on top of the
        # mandatory baseline. Option-only prerequisites remain in that option.
        for g in resolved_role.alternative_groups:
            for opt in g.options:
                opt.skills, option_changes = _cascade_requirement_list(
                    graph, opt.skills, mandatory_levels
                )
                job_cascade_changes.extend(option_changes)

    # 4. Gap Analysis (only if both were successfully processed)
    gap_report = None
    if emp_outcome and resolved_role:
        gap_report = analyze_skill_gap(
            employee_id="test-emp",
            role=resolved_role,
            employee_skills=emp_assessments,
        )

    return {
        "step1_parsed_resume": parsed_resume.model_dump() if parsed_resume else None,
        "step1_parsed_job": parsed_job.model_dump() if parsed_job else None,
        "step2_employee_normalization": {
            "matched": emp_outcome.matched_map if emp_outcome else {},
            "unmatched": emp_outcome.unmatched_labels if emp_outcome else [],
        },
        "step3_employee_leveling": [a.model_dump() for a in emp_assessments] if emp_outcome else [],
        "step2_job_normalization": {
            "unmatched": job_outcome.unmatched_labels if job_outcome else [],
        },
        "step3_job_leveling": resolved_role.model_dump() if resolved_role else None,
        "step3_5_cascade": {
            "employee_changes": [{"skill": c.skill, "new_level": c.new_level, "reason": c.reason} for c in emp_cascade_changes] if emp_outcome else [],
            "job_changes": [{"skill": c.skill, "new_level": c.new_level, "reason": c.reason} for c in job_cascade_changes] if job_outcome and job_outcome.role else [],
        },
        "step4_gap_report": gap_report.model_dump() if gap_report else None,
    }
