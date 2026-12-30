"""Stateless quiz API: the client holds the pool, the server judges."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from skill_gap_system.api.dependencies import (
    get_current_user_id,
    get_llm_client,
    get_skill_graph,
)
from skill_gap_system.api.rate_limit import QUIZ_RATE_LIMIT
from skill_gap_system.quiz.engine import (
    MAX_QUESTIONS_PER_ATTEMPT,
    grade_mcq,
    grade_shorts,
    pick_next,
    synthesize,
)
from skill_gap_system.quiz.generator import (
    MAX_MCQ,
    MAX_SHORT,
    QuizQuestion,
    generate_quiz,
)
from skill_gap_system.shared.llm.client import LLMClient

router = APIRouter(prefix="/quiz", tags=["quiz"])
logger = logging.getLogger(__name__)


class QuizStartRequest(BaseModel):
    skill: str
    n_mcq: int = Field(default=MAX_MCQ, ge=3, le=8)
    n_short: int = Field(default=MAX_SHORT, ge=0, le=3)


class HistoryItem(BaseModel):
    qid: str
    answer: int | str | None = None


class QuizRespondRequest(BaseModel):
    skill: str
    pool: list[QuizQuestion] = Field(min_length=1, max_length=24)
    history: list[HistoryItem] = Field(default_factory=list, max_length=24)


class QuizFinishRequest(BaseModel):
    skill: str
    pool: list[QuizQuestion] = Field(min_length=1, max_length=24)
    history: list[HistoryItem] = Field(default_factory=list, max_length=24)


def _pool_maps(pool: list[QuizQuestion], graph, skill: str):
    """Validate echoed pool: known skill, sane aspect tags. Returns
    (by_id, allowed_aspects). Aspect tags outside the skill's scope are
    nulled so aggregation can never invent relationships."""
    allowed = set(graph.transitive_leaf_aspects(skill)) if graph.has_aspects(skill) else set()
    by_id: dict[str, QuizQuestion] = {}
    for q in pool:
        if not q.id or q.id in by_id:
            continue
        if q.aspect is not None and q.aspect not in allowed:
            q.aspect = None
        by_id[q.id] = q
    return by_id, allowed


def _grade_history(pool_by_id: dict[str, QuizQuestion], history: list[HistoryItem]):
    """MCQ grades in code; returns (graded_flags, shorts_to_grade)."""
    graded: dict[str, bool | None] = {}
    shorts: list[tuple[str, str, str, str]] = []
    for h in history:
        q = pool_by_id.get(h.qid)
        if q is None:
            continue
        if q.kind == "mcq":
            graded[h.qid] = grade_mcq(q.model_dump(), h.answer)
        elif isinstance(h.answer, str) and h.answer.strip():
            shorts.append((h.qid, q.text, q.correct_answer or "", h.answer.strip()))
        else:
            graded[h.qid] = None
    return graded, shorts


@router.post("/start")
async def quiz_start(
    body: QuizStartRequest,
    graph=Depends(get_skill_graph),
    llm_client: LLMClient | None = Depends(get_llm_client),
    _user: str = Depends(get_current_user_id),
    _rl: None = Depends(QUIZ_RATE_LIMIT),
):
    if not graph.known(body.skill):
        raise HTTPException(400, f"unknown skill '{body.skill}'")
    leaves = sorted(graph.transitive_leaf_aspects(body.skill)) if graph.has_aspects(body.skill) else []
    allowed = [(key, graph.label(key)) for key in leaves]
    try:
        pool = await generate_quiz(
            body.skill, graph.label(body.skill), allowed,
            llm_client, n_mcq=body.n_mcq, n_short=body.n_short,
        )
    except Exception as exc:
        logger.warning("Quiz generation failed for %s: %s", body.skill, exc)
        raise HTTPException(
            503,
            "Quiz questions could not be generated right now. "
            "Set an LLM provider key and retry.",
        ) from exc
    return {
        "skill": body.skill,
        "label": graph.label(body.skill),
        "has_aspects": graph.has_aspects(body.skill),
        "aspects": [{"key": k, "label": graph.label(k)} for k in leaves],
        "questions": [q.model_dump() for q in pool],
        "max_questions": MAX_QUESTIONS_PER_ATTEMPT,
    }


@router.post("/respond")
async def quiz_respond(
    body: QuizRespondRequest,
    graph=Depends(get_skill_graph),
    _user: str = Depends(get_current_user_id),
):
    if not graph.known(body.skill):
        raise HTTPException(400, f"unknown skill '{body.skill}'")
    pool_by_id, _allowed = _pool_maps(body.pool, graph, body.skill)
    if not pool_by_id:
        raise HTTPException(400, "empty or invalid question pool")
    graded, shorts = _grade_history(pool_by_id, body.history)
    if shorts:
        graded.update(await grade_shorts(shorts))
    history = [
        {"qid": h.qid, "correct": graded.get(h.qid)}
        for h in body.history if h.qid in pool_by_id
    ]
    answered = {h.qid for h in body.history if h.qid in pool_by_id}
    remaining = [qid for qid in pool_by_id if qid not in answered]
    finished = not remaining or len(answered) >= MAX_QUESTIONS_PER_ATTEMPT
    nxt = None
    if not finished:
        next_id = await pick_next(history, remaining)
        if next_id is not None:
            nxt = pool_by_id[next_id].model_dump()
    return {
        "graded": [{"qid": qid, "correct": graded.get(qid)} for qid in pool_by_id if qid in answered],
        "next": nxt,
        "finished": finished or nxt is None,
        "answered": len(answered),
    }


@router.post("/finish")
async def quiz_finish(
    body: QuizFinishRequest,
    graph=Depends(get_skill_graph),
    _user: str = Depends(get_current_user_id),
):
    if not graph.known(body.skill):
        raise HTTPException(400, f"unknown skill '{body.skill}'")
    pool_by_id, _allowed = _pool_maps(body.pool, graph, body.skill)
    if not pool_by_id:
        raise HTTPException(400, "empty or invalid question pool")
    graded_flags, shorts = _grade_history(pool_by_id, body.history)
    if shorts:
        graded_flags.update(await grade_shorts(shorts))
    graded = [
        {
            "qid": h.qid,
            "level": pool_by_id[h.qid].level,
            "aspect": pool_by_id[h.qid].aspect,
            "correct": graded_flags.get(h.qid),
        }
        for h in body.history if h.qid in pool_by_id
    ]
    aspect_labels = {a: graph.label(a) for a in graph.transitive_leaf_aspects(body.skill)}
    verdict = await synthesize(graph.label(body.skill), graded, aspect_labels)
    return {
        "skill": body.skill,
        "label": graph.label(body.skill),
        "has_aspects": graph.has_aspects(body.skill),
        **verdict,
    }
