"""Parse endpoints for resumes and job descriptions.

Both the file-upload and raw-text variants run the exact same pipeline
(skill_gap_system.parsing.*) - file upload just extracts text first.
Parsing is stateless: each call returns the structured ParsedResume /
ParsedJob. Persistence and the analysis pipeline live in the skill_analysis
module / orchestrator layer.

Parsing is LLM-only: with no provider configured these endpoints return 503,
and provider failures surface as errors instead of degraded results.

Every endpoint here spends LLM tokens, so all of them require a valid
Supabase access token (the token is validated, the identity is not used for
persistence in the stateless variants) and are rate limited per user.
"""
from __future__ import annotations

import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel

from skill_gap_system.api.dependencies import (
    get_llm_client,
    get_skill_graph,
    require_user_for_llm,
)
from skill_gap_system.api.rate_limit import PARSE_RATE_LIMIT
from skill_gap_system.api.upload_limits import (
    read_upload_bounded,
    validate_document_suffix,
)
from skill_gap_system.parsing.errors import LLMNotConfiguredError
from skill_gap_system.parsing.file_extract import UnsupportedFileTypeError
from skill_gap_system.parsing.jd_parser import parse_jd_text
from skill_gap_system.parsing.models import ParsedJob, ParsedResume
from skill_gap_system.parsing.resume_parser import parse_resume_text
from skill_gap_system.shared.llm.base import LLMError
from skill_gap_system.shared.llm.client import LLMClient
from skill_gap_system.skill_analysis.skill_graph import SkillGraphContext

router = APIRouter(tags=["parsing"])


class ParseResumeTextRequest(BaseModel):
    text: str
    #: Raw-text parsing spends LLM tokens on behalf of the authenticated
    #: caller; the identity is no longer accepted from the request body.
    employee_id: str = ""


class ParseJobTextRequest(BaseModel):
    text: str


#: Cap free-text payloads too: the LLM prompt is built from this text, so an
#: unbounded body is both a memory and a token-cost problem.
MAX_TEXT_CHARS = 200_000


def _check_text_length(text: str) -> str:
    if len(text) > MAX_TEXT_CHARS:
        raise HTTPException(
            413,
            f"Text payload exceeds the {MAX_TEXT_CHARS // 1000}k character limit.",
        )
    return text


async def _read_upload_text(upload: UploadFile) -> str:
    validate_document_suffix(upload.filename)

    from skill_gap_system.parsing.file_extract import extract_text

    data = await read_upload_bounded(upload)
    suffix = Path(upload.filename or "").suffix.lower()
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=True) as tmp:
        tmp.write(data)
        tmp.flush()
        try:
            return extract_text(tmp.name)
        except UnsupportedFileTypeError as e:
            raise HTTPException(400, str(e)) from e


def _llm_unavailable(exc: LLMNotConfiguredError) -> HTTPException:
    return HTTPException(status_code=503, detail=str(exc))


@router.post("/resumes/parse", response_model=ParsedResume)
async def parse_resume_file(
    file: UploadFile = File(...),
    llm_client: LLMClient | None = Depends(get_llm_client),
    graph: SkillGraphContext = Depends(get_skill_graph),
    _user_id: str = Depends(require_user_for_llm),
    _rl: None = Depends(PARSE_RATE_LIMIT),
):
    text = await _read_upload_text(file)
    try:
        return await parse_resume_text(text, _user_id, llm_client, graph)
    except LLMNotConfiguredError as exc:
        raise _llm_unavailable(exc) from exc


@router.post("/resumes/parse-text", response_model=ParsedResume)
async def parse_resume_text_endpoint(
    body: ParseResumeTextRequest,
    llm_client: LLMClient | None = Depends(get_llm_client),
    graph: SkillGraphContext = Depends(get_skill_graph),
    _user_id: str = Depends(require_user_for_llm),
    _rl: None = Depends(PARSE_RATE_LIMIT),
):
    text = _check_text_length(body.text)
    try:
        return await parse_resume_text(text, _user_id, llm_client, graph)
    except LLMNotConfiguredError as exc:
        raise _llm_unavailable(exc) from exc


@router.post("/jobs/parse", response_model=ParsedJob)
async def parse_job_file(
    file: UploadFile = File(...),
    llm_client: LLMClient | None = Depends(get_llm_client),
    graph: SkillGraphContext = Depends(get_skill_graph),
    _user_id: str = Depends(require_user_for_llm),
    _rl: None = Depends(PARSE_RATE_LIMIT),
):
    text = await _read_upload_text(file)
    try:
        return await parse_jd_text(text, _user_id, llm_client, graph)
    except LLMNotConfiguredError as exc:
        raise _llm_unavailable(exc) from exc


@router.post("/jobs/parse-text", response_model=ParsedJob)
async def parse_job_text_endpoint(
    body: ParseJobTextRequest,
    llm_client: LLMClient | None = Depends(get_llm_client),
    graph: SkillGraphContext = Depends(get_skill_graph),
    _user_id: str = Depends(require_user_for_llm),
    _rl: None = Depends(PARSE_RATE_LIMIT),
):
    text = _check_text_length(body.text)
    try:
        return await parse_jd_text(text, _user_id, llm_client, graph)
    except LLMNotConfiguredError as exc:
        raise _llm_unavailable(exc) from exc
