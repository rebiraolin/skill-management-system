"""Raw job description file -> ParsedJob.

Symmetric to resume_parser.py: LLM-only structuring through
shared.llm.json_task (malformed output gets re-prompted with corrective
feedback). There are NO heuristic fallbacks - if no provider is available or
the output stays invalid, the error propagates. JDs rarely contain personal
information, but we still run the cheap regex PII pass by default; LLM PII
verification is off by default here to save calls.

Levels are deliberately NOT parsed here - the job requirement leveler
assigns 1-5 levels after the normalizer has mapped labels onto the skill
graph.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from skill_gap_system.parsing.errors import LLMNotConfiguredError
from skill_gap_system.parsing.file_extract import extract_text
from skill_gap_system.parsing.heuristics import guess_seniority_level
from skill_gap_system.parsing.models import (
    AlternativeGroup,
    AlternativeOption,
    ParsedJob,
    RequiredSkillSignal,
)
from skill_gap_system.parsing.prompts import (
    JD_PARSE_SYSTEM_PROMPT,
    JD_PARSE_USER_TEMPLATE,
)
from skill_gap_system.shared.json_utils import as_text, coerce_list, single_line_text
from skill_gap_system.shared.llm.base import Message
from skill_gap_system.shared.llm.client import LLMClient
from skill_gap_system.shared.llm.json_task import complete_validated_json
from skill_gap_system.shared.llm.registry import Task

logger = logging.getLogger(__name__)


def _clean_str(value: Any) -> str | None:
    if value is None:
        return None
    # as_text unwraps {"text": ...} objects (and the same object JSON-
    # encoded as a string) the model occasionally returns for a string
    # field, instead of leaking the JSON into the value.
    text = as_text(value).strip()
    return text or None


def _clean_title(value: Any) -> str:
    """One line, capped: a role name is never a whole job description.

    A redaction marker ([NAME_REDACTED]) is never a title either - the
    scrubber blanks lines that look like personal names, and the model
    sometimes echoes that line back.
    """
    from skill_gap_system.parsing.pii_scrubber import has_redaction

    title = single_line_text(value, max_len=160)
    if has_redaction(title):
        return ""
    return title


def title_from_text(text: str) -> str:
    """First usable line of ``text`` - skips blanks and redacted lines."""
    for line in (text or "").splitlines():
        title = _clean_title(line)
        if title:
            return title
    return ""


def _build_required_skill(item: Any) -> RequiredSkillSignal | None:
    if isinstance(item, str):
        return RequiredSkillSignal(label=item.strip()) if item.strip() else None
    if isinstance(item, RequiredSkillSignal):
        return item
    if isinstance(item, dict):
        label = _clean_str(item.get("label"))
        if not label:
            return None
        return RequiredSkillSignal(
            label=label,
            evidence=[
                        note
                        for note in (
                            as_text(e).strip() for e in coerce_list(item.get("evidence"))
                        )
                        if note
                    ],
        )
    return None


def _build_mandatory_skills(data: dict) -> list[RequiredSkillSignal]:
    signals = []
    for item in coerce_list(data.get("mandatory_skills")):
        signal = _build_required_skill(item)
        if signal is not None:
            signals.append(signal)
    return signals


def _build_alternative_groups(data: dict) -> list[AlternativeGroup]:
    groups: list[AlternativeGroup] = []
    for group_item in coerce_list(data.get("alternative_groups")):
        if isinstance(group_item, AlternativeGroup):
            groups.append(group_item)
            continue
        if not isinstance(group_item, dict):
            continue
        options: list[AlternativeOption] = []
        for option_item in coerce_list(group_item.get("options")):
            if isinstance(option_item, AlternativeOption):
                options.append(option_item)
                continue
            if not isinstance(option_item, dict):
                continue
            label = _clean_str(option_item.get("label"))
            skills = [s for s in (_build_required_skill(i) for i in coerce_list(option_item.get("skills"))) if s]
            if not label and not skills:
                continue
            options.append(AlternativeOption(label=label or " / ".join(s.label for s in skills), skills=skills))
        group_label = _clean_str(group_item.get("group_label"))
        if not group_label and not options:
            continue
        groups.append(AlternativeGroup(group_label=group_label or f"group_{len(groups) + 1}", options=options))
    return groups


def build_parsed_job(
    job_id: str,
    redacted_text: str,
    data: object,
    *,
    fallback_title: str = "",
) -> ParsedJob:
    """Builder/validator handed to complete_validated_json: converts the raw
    parsed JSON into a ParsedJob, or raises (which triggers a corrective
    re-prompt) when the payload is unusable."""
    if not isinstance(data, dict):
        raise TypeError(f"expected JSON object, got {type(data).__name__}")
    return ParsedJob(
        job_id=job_id,
        title=_clean_title(data.get("title"))
        or title_from_text(fallback_title)
        or title_from_text(redacted_text)
        or "Untitled role",
        department=_clean_str(data.get("department")),
        job_family=_clean_str(data.get("job_family")),
        seniority_level=_clean_str(data.get("seniority_level")) or guess_seniority_level(redacted_text),
        mandatory_skills=_build_mandatory_skills(data),
        alternative_groups=_build_alternative_groups(data),
        responsibilities=[str(x) for x in coerce_list(data.get("responsibilities")) if str(x).strip()],
        stated_years_experience=_clean_str(data.get("stated_years_experience")),
        summary=str(data.get("summary") or ""),
        raw_text=redacted_text,
    )


async def parse_jd(
    file_path: str | Path,
    job_id: str,
    llm_client: LLMClient | None,
    skill_graph=None,
) -> ParsedJob:
    raw_text = extract_text(file_path)
    return await parse_jd_text(raw_text, job_id, llm_client, skill_graph)


async def parse_jd_text(
    raw_text: str,
    job_id: str,
    llm_client: LLMClient | None,
    skill_graph=None,
    decision_only: bool | None = None,
) -> ParsedJob:
    """Extract JD signals from text.

    A job description has no personal data to protect - it is role
    requirements and company copy - so the text is parsed AS-IS. The old
    PII pass blanked lines it judged to be names, and the model echoed
    that marker back as the role title.

    ``decision_only`` (the admin UI's per-request toggle) mirrors the
    resume uploader's skills-only mode: Jev/Drex + code instead of the
    generative LLM. Left unset it falls back to the JEV_ONLY env flag.
    """
    from skill_gap_system.shared.jev import is_jev_only

    if decision_only is None:
        decision_only = is_jev_only()

    if decision_only:
        # Mention sweep for signals (canonical labels), Jev seniority.
        # Requirement detection + leveling happen in resolve_job_requirements.
        from skill_gap_system.parsing.errors import ParsingError
        from skill_gap_system.skill_analysis.jev_only import mention_sweep
        from skill_gap_system.shared.jev import refine_seniority

        if skill_graph is None:
            raise ParsingError(
                "Decision-model-only mode needs the skill graph to parse job descriptions."
            )
        text = raw_text
        mentions = mention_sweep(text, skill_graph)
        title = (title_from_text(text) or "Untitled role")[:160]
        seniority = await refine_seniority(guess_seniority_level(text), title, title, text)
        return ParsedJob(
            job_id=job_id,
            title=title,
            seniority_level=seniority,
            mandatory_skills=[
                RequiredSkillSignal(label=skill_graph.label(key), evidence=list(sentences))
                for key, sentences in sorted(mentions.items())
            ],
            raw_text=text,
        )
    if llm_client is None:
        raise LLMNotConfiguredError(
            "No LLM provider is configured, so the job description cannot be "
            "parsed. Set at least one provider API key (e.g. GROQ_API_KEY) "
            "and retry."
        )
    text = raw_text

    parsed = await complete_validated_json(
        llm_client,
        task=Task.JD_PARSING,
        messages=[
            Message(role="system", content=JD_PARSE_SYSTEM_PROMPT),
            Message(role="user", content=JD_PARSE_USER_TEMPLATE.format(text=text)),
        ],
        # fallback_title: the UNREDACTED first line. The scrubber blanks
        # lines that look like names, and the model sometimes echoes that
        # marker back as the role title.
        build=lambda data: build_parsed_job(job_id, text, data, fallback_title=raw_text),
        temperature=0.1,
    )
    # Jev refinement (no-op unless TYPESAFE_API_KEY is set): see resume_parser.
    from skill_gap_system.shared.jev import refine_seniority

    parsed.seniority_level = await refine_seniority(
        parsed.seniority_level, parsed.title, parsed.title, text
    )
    return parsed
