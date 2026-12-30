"""Quiz engine: Jev grades, routes, and synthesizes; code owns everything else.

- MCQ answers grade deterministically in code (exact index match).
- Short answers grade via ONE batched Jev Noul call per batch (correct?).
- Next-question routing is a Jev Choice over remaining pool ids, with a
  sequential fallback that needs no model at all.
- The final verdict (suggested 0-5 level + per-aspect levels) comes from
  batched Jev Scores, with a deterministic accuracy-based fallback.

The API layer is stateless: the client echoes the pool + answers each call.
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

_LEVEL_CRITERIA = [
    "No working knowledge; cannot answer even basic questions.",
    "Beginner; answers only basic recall questions.",
    "Developing; handles routine scenarios with guidance-level gaps.",
    "Independent; solves real scenarios reliably.",
    "Advanced; handles complex trade-offs end to end.",
    "Expert; flawless including edge cases and mentoring-level depth.",
]

MAX_QUESTIONS_PER_ATTEMPT = 8


def grade_mcq(question: dict, answer) -> bool | None:
    """Exact index match. None when the answer is missing/unparseable."""
    try:
        expected = int(question.get("answer_index"))
        given = int(answer)
    except (TypeError, ValueError):
        return None
    if not 0 <= expected <= 3 or not 0 <= given <= 3:
        return None
    return given == expected


async def grade_shorts(
    items: list[tuple[str, str, str, str]],
) -> dict[str, bool | None]:
    """Grade short answers: {(qid): correct?} via ONE batched Jev Noul call.

    Each item: (qid, question_text, reference_answer, employee_answer).
    p >= 0.5 counts as correct. Unconfigured/failure yields None per item
    (ungraded, excluded from accuracy, never counted wrong).
    """
    from skill_gap_system.shared import jev as jev_module

    if not items or not jev_module.is_configured():
        return {qid: None for qid, _, _, _ in items}
    state = {
        "answers": [
            {"qid": qid, "question": q, "reference": ref, "answer": ans}
            for qid, q, ref, ans in items
        ]
    }
    questions = {
        f"grade_{i}": {
            "type": "noul",
            "instructions": (
                f"Is the employee answer in `answers[{i}]` a correct and "
                f"adequate response to its question, given the reference "
                f"answer? Minor omissions are fine; wrong approach is not."
            ),
        }
        for i in range(len(items))
    }
    try:
        answers = await jev_module.system_one(state, questions)
    except Exception as exc:
        logger.warning("Jev short-answer grading failed: %s", exc)
        return {qid: None for qid, _, _, _ in items}
    out: dict[str, bool | None] = {}
    for i, (qid, _, _, _) in enumerate(items):
        raw = (answers or {}).get(f"grade_{i}") or {}
        try:
            prob = float(raw.get("noul", 0.5))
        except (TypeError, ValueError):
            out[qid] = None
            continue
        out[qid] = prob >= 0.5
    return out


async def pick_next(
    history: list[dict],
    remaining_ids: list[str],
) -> str | None:
    """Jev Choice over remaining question ids given graded history so far.
    Falls back to the first remaining id (sequential) on any doubt."""
    from skill_gap_system.shared import jev as jev_module

    if not remaining_ids:
        return None
    if len(remaining_ids) == 1 or not jev_module.is_configured():
        return remaining_ids[0]
    summary = "; ".join(
        f"{h.get('qid')}: {'correct' if h.get('correct') else 'wrong' if h.get('correct') is False else 'ungraded'}"
        for h in history
    )
    state = {"history": summary or "(no answers yet)", "remaining": remaining_ids}
    criteria = {qid: None for qid in remaining_ids}
    try:
        answers = await jev_module.system_one(
            state,
            {"next": {
                "type": "choice",
                "instructions": (
                    "Which remaining question best probes what the employee "
                    "has not yet shown, follow up on misses, then confirm "
                    "the highest level they might hold?"
                ),
                "criteria": criteria,
            }},
        )
        choice = ((answers or {}).get("next") or {}).get("choice")
    except Exception as exc:
        logger.warning("Jev routing failed: %s", exc)
        return remaining_ids[0]
    return choice if choice in remaining_ids else remaining_ids[0]


def accuracy_fallback_level(graded: list[tuple[int, bool]]) -> int:
    """Deterministic level estimate: mean difficulty of passed questions."""
    passed = [lvl for lvl, ok in graded if ok]
    if not passed:
        return 1
    return max(1, min(5, round(sum(passed) / len(passed))))


async def synthesize(
    skill_label: str,
    graded: list[dict],
    aspect_labels: dict[str, str],
) -> dict:
    """Final verdict: suggested 0-5 level + per-aspect levels + focus order.

    `graded`: [{qid, level, aspect, correct(bool|None)}]. Ungraded items
    shape focus (attempted) but never accuracy. One batched Jev call;
    per-item deterministic fallback below confidence.
    """
    from skill_gap_system.shared import jev as jev_module

    usable = [(g["level"], g["correct"]) for g in graded if g.get("correct") is not None]
    fallback_level = accuracy_fallback_level(
        [(lvl, ok) for lvl, ok in usable]
    ) if usable else 1

    per_aspect: dict[str, dict] = {}
    for g in graded:
        aspect = g.get("aspect")
        if not aspect:
            continue
        cell = per_aspect.setdefault(aspect, {"correct": 0, "total": 0, "levels": []})
        cell["total"] += 1
        cell["levels"].append(g.get("level", 1))
        if g.get("correct") is True:
            cell["correct"] += 1

    def fallback_aspect_level(cell: dict) -> int:
        if cell["correct"]:
            return max(1, min(5, round(sum(cell["levels"]) / len(cell["levels"]))))
        return 1

    result = {
        "suggested_level": fallback_level,
        "level_method": "heuristic",
        "aspect_levels": {a: fallback_aspect_level(c) for a, c in per_aspect.items()},
        "focus": sorted(
            per_aspect,
            key=lambda a: (
                per_aspect[a]["correct"] / max(1, per_aspect[a]["total"]),
                -per_aspect[a]["total"],
            ),
        ),
        "correct": sum(1 for _, ok in usable if ok),
        "answered": len(usable),
    }
    if not jev_module.is_configured() or not usable:
        return result

    history = "; ".join(
        f"{g['qid']} (L{g.get('level', '?')}, "
        f"{aspect_labels.get(g.get('aspect'), 'general')}): "
        f"{'correct' if g.get('correct') else 'wrong'}"
        for g in graded if g.get("correct") is not None
    )
    state = {"skill": skill_label, "history": history}
    questions = {
        "level": {
            "type": "score",
            "instructions": (
                f"What level (0-5) has the employee demonstrated in {skill_label}, "
                f"given `history`?"
            ),
            "criteria": _LEVEL_CRITERIA,
        }
    }
    qid_for_aspect: dict[str, str] = {}
    for i, aspect in enumerate(sorted(per_aspect)):
        qid = f"asp_{i}"
        qid_for_aspect[qid] = aspect
        questions[qid] = {
            "type": "score",
            "instructions": (
                f"What level (0-5) in {aspect_labels.get(aspect, aspect)} "
                f"(within {skill_label}) does `history` demonstrate?"
            ),
            "criteria": _LEVEL_CRITERIA,
        }
    try:
        answers = await jev_module.system_one(state, questions)
    except Exception as exc:
        logger.warning("Jev synthesis failed: %s", exc)
        return result
    if not answers:
        return result
    try:
        level_score = float((answers.get("level") or {}).get("score", fallback_level))
        level_conf = float((answers.get("level") or {}).get("confidence", 0.0))
    except (TypeError, ValueError):
        level_score, level_conf = fallback_level, 0.0
    if level_conf >= 0.5:
        result["suggested_level"] = max(0, min(5, round(level_score)))
        result["level_method"] = "jev"
    for qid, aspect in qid_for_aspect.items():
        raw = answers.get(qid) or {}
        try:
            score = float(raw.get("score", 0))
            conf = float(raw.get("confidence", 0.0))
        except (TypeError, ValueError):
            continue
        if conf >= 0.5:
            result["aspect_levels"][aspect] = max(0, min(5, round(score)))
    return result
