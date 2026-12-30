"""Two-pass PII scrubbing, per product decision:

  Pass 1 (always, regex): fast, free, deterministic. Catches emails, phone
  numbers, URLs (LinkedIn/GitHub/personal sites/portfolios), and common ID
  number patterns.

  Pass 2 (when verify_with_llm=True, LLM): catches what regex structurally
  can't, chiefly full names in body text and physical addresses. Runs on the
  ALREADY regex-redacted text (never the raw text) and is only allowed to
  add MORE redactions - never to "correct" or reveal what pass 1 already
  removed.

Redaction is applied AFTER the resume is parsed (the profile auto-fill needs
real employer/school names) and ONLY to the text that feeds skill
normalization and leveling - see redact_resume_for_leveling below.

When verification is requested and a model FAILS, the error propagates
instead of quietly continuing with regex-only output. Only a task with no
model assigned falls back - to the decision model's line scan when one is
configured, else to the regex pass - and each fallback is logged.

Scope note: company/school names are NOT treated as PII here (they're
organizational, not personal, and the profile intentionally stores the real
ones).
"""
from __future__ import annotations

import logging

import re
from dataclasses import dataclass, field

from skill_gap_system.parsing.models import ParsedResume
from skill_gap_system.parsing.prompts import PII_VERIFY_SYSTEM_PROMPT, PII_VERIFY_USER_TEMPLATE
from skill_gap_system.shared.json_utils import coerce_list
from skill_gap_system.shared.llm.base import LLMError, Message
from skill_gap_system.shared.llm.client import LLMClient
from skill_gap_system.shared.llm.json_task import complete_validated_json
from skill_gap_system.shared.llm.registry import Task

logger = logging.getLogger(__name__)

# --- Regex pass --------------------------------------------------------------
# Deliberately conservative/broad: false positives (over-redacting) are far
# cheaper than false negatives (leaking PII) for this use case.

#: Markers this module substitutes for personal data. A model that echoes
#: the redacted text back as a role name/label must not show them.
REDACTION_RE = re.compile(r"\[(?:NAME|PHONE|EMAIL|URL|ID)_REDACTED\]")


def has_redaction(text: str | None) -> bool:
    """True when ``text`` is (or contains) a PII redaction marker."""
    return bool(text) and bool(REDACTION_RE.search(str(text)))


_EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")

_PHONE_RE = re.compile(
    r"(?:\+?\d{1,3}[\s.\-]?)?(?:\(?\d{2,4}\)?[\s.\-]?){2,4}\d{2,4}"
)
# Phone numbers are the noisiest pattern to regex reliably (easy to
# collide with dates, years of experience, addresses). We guard with a
# minimum-digit-count check in _redact_phones() below rather than trying to
# perfect the regex itself.

_URL_RE = re.compile(
    r"(?:https?://)?(?:www\.)?(?:linkedin\.com|github\.com)/[A-Za-z0-9_\-./]+"
    r"|https?://[^\s,;]+"
)

_ID_NUMBER_RE = re.compile(
    r"\b(?:\d{3}-\d{2}-\d{4}|\d{9}|\d{4}[\s-]\d{4}[\s-]\d{4}[\s-]\d{4})\b"
)


def _redact_phones(text: str) -> str:
    def _sub(match: re.Match) -> str:
        digits = re.sub(r"\D", "", match.group(0))
        return "[PHONE_REDACTED]" if len(digits) >= 7 else match.group(0)

    return _PHONE_RE.sub(_sub, text)


def scrub_pii_regex(text: str) -> tuple[str, dict[str, int]]:
    """Pure regex pass. Always safe to call with no dependencies."""
    findings = {"emails": 0, "phones": 0, "urls": 0, "id_numbers": 0}

    findings["emails"] = len(_EMAIL_RE.findall(text))
    text = _EMAIL_RE.sub("[EMAIL_REDACTED]", text)

    findings["urls"] = len(_URL_RE.findall(text))
    text = _URL_RE.sub("[URL_REDACTED]", text)

    findings["id_numbers"] = len(_ID_NUMBER_RE.findall(text))
    text = _ID_NUMBER_RE.sub("[ID_REDACTED]", text)

    before_marker_count = text.count("[PHONE_REDACTED]")
    text = _redact_phones(text)
    findings["phones"] = text.count("[PHONE_REDACTED]") - before_marker_count

    return text, findings


@dataclass
class PIIScrubResult:
    redacted_text: str
    regex_findings: dict[str, int] = field(default_factory=dict)
    llm_found_categories: list[str] = field(default_factory=list)
    llm_verification_used: bool = False


async def scrub_pii(
    text: str,
    llm_client: LLMClient | None = None,
    verify_with_llm: bool = True,
    skills_only: bool | None = None,
) -> PIIScrubResult:
    """Run the regex pass, then (if requested) the LLM verification pass.

    Verification is strict: when ``verify_with_llm`` is true the caller is
    relying on it, so an LLM failure raises instead of silently continuing
    with regex-only redaction.

    With ``skills_only`` (or ``JEV_ONLY=true`` when the caller leaves the
    flag unset) the generative verification pass never runs. Instead the
    regex floor is supplemented by a Jev Noul line scan
    (names/street addresses), which degrades to regex-only with a warning
    when Jev cannot answer.

    The same decision-model scan is used when the PII-verification task has
    no generative model assigned, so a missing model never fails the parse.
    """
    from skill_gap_system.shared.jev import is_jev_only

    if skills_only is None:
        skills_only = is_jev_only()

    redacted, findings = scrub_pii_regex(text)
    result = PIIScrubResult(redacted_text=redacted, regex_findings=findings)

    if not verify_with_llm:
        return result

    from skill_gap_system.shared import jev as jev_module
    from skill_gap_system.skill_analysis.jev_only import jev_scrub_lines
    from skill_gap_system.shared.llm.registry import Task as _Task
    from skill_gap_system.shared.llm.registry import has_task_route

    async def _decision_scan() -> PIIScrubResult:
        """Jev Noul line scan: the decision-model path for verification."""
        result.redacted_text, pii_lines = await jev_scrub_lines(redacted)
        scanned = dict(findings)
        scanned["jev_lines"] = pii_lines
        result.regex_findings = scanned
        result.llm_found_categories = ["jev-line-scan"]
        result.llm_verification_used = True
        return result

    if skills_only:
        jev_module.require_jev()
        return await _decision_scan()

    if llm_client is None:
        return result

    if not has_task_route(llm_client, _Task.PII_VERIFICATION):
        # No model assigned to verification: the decision model takes the
        # pass (same scan skills-only mode uses) instead of failing the
        # parse. With neither available the regex floor still applies.
        if jev_module.is_configured():
            logger.warning(
                "No model for PII verification; using the decision model"
            )
            return await _decision_scan()
        logger.warning(
            "No model for PII verification and no decision model; keeping "
            "regex-only redaction"
        )
        return result

    def _build(data: object) -> PIIScrubResult:
        if not isinstance(data, dict):
            raise TypeError(f"expected JSON object, got {type(data).__name__}")
        llm_text = data.get("redacted_text")
        if not isinstance(llm_text, str) or not llm_text.strip():
            raise ValueError("'redacted_text' must be a non-empty string containing the full redacted text")
        verified = PIIScrubResult(redacted_text=llm_text)
        verified.llm_found_categories = [
            str(x) for x in coerce_list(data.get("found_categories")) if str(x).strip()
        ]
        verified.llm_verification_used = True
        return verified

    result = await complete_validated_json(
        llm_client,
        task=Task.PII_VERIFICATION,
        messages=[
            Message(role="system", content=PII_VERIFY_SYSTEM_PROMPT),
            Message(role="user", content=PII_VERIFY_USER_TEMPLATE.format(text=redacted)),
        ],
        build=_build,
        temperature=0.0,
    )
    result.regex_findings = findings
    return result


def redact_resume_for_leveling(
    parsed_resume: ParsedResume,
    redacted_text: str,
) -> ParsedResume:
    """Build the PII-redacted copy of a parsed resume used ONLY for skill
    normalization and leveling.

    The full resume text is replaced with the already-scrubbed text (from
    ``scrub_pii``), and every skill evidence quote - short excerpts that go
    straight into the leveling prompt - is regex-scrubbed individually.
    Profile fields are left untouched; they are persisted before this point.
    """
    leveling_view = parsed_resume.model_copy(deep=True)
    leveling_view.raw_text = redacted_text
    for skill in leveling_view.skills:
        skill.evidence = [scrub_pii_regex(quote)[0] for quote in skill.evidence]
    return leveling_view
