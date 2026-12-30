"""Structured, canonical outputs of the parsing module.

These are the contract between the parser and everything downstream (the
skill_analysis module's normalizer/levelers/gap analyzer, API responses,
and any future persistence layer). Parsing implementation details -
heuristics vs LLM vs hybrid - never leak past these models.

Deliberately NOT here: skill-graph keys, skill levels, required levels.
Parsing captures WHAT the document says (labels + supporting evidence,
including skills only implied by accomplishments); mapping labels onto the
current skill graph is the normalizer's job, and assigning 0-5 / 1-5
levels is the levelers' job.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

from skill_gap_system.shared.json_utils import single_line_text


class WorkExperience(BaseModel):
    title: str
    company: str | None = None  # real company name - auto-filled into the profile
    start_date: str | None = None  # free-text, e.g. "2021-06" or "Jun 2021"
    end_date: str | None = None  # None/"" allowed; "present" for current role
    description: str = ""
    skills_used: list[str] = Field(default_factory=list)


class Education(BaseModel):
    degree: str | None = None
    field_of_study: str | None = None
    institution: str | None = None  # real school name - auto-filled into the profile
    graduation_year: str | None = None


class Publication(BaseModel):
    title: str
    publisher: str | None = None
    publication_date: str | None = None
    url: str | None = None
    summary: str = ""


class Award(BaseModel):
    title: str
    issuer: str | None = None
    date: str | None = None
    description: str = ""


class Achievement(BaseModel):
    title: str
    description: str = ""
    context: str | None = None
    date: str | None = None


class ExtractedSkill(BaseModel):
    """A skill signal found in a resume.

    Not limited to skills named verbatim: the parser is instructed to also
    INFER skills demonstrated by the text (e.g. "built REST APIs with
    Django" implies API Design and Python). `label` is free text at this
    stage; `evidence` carries short supporting notes - brief quotes or
    paraphrases - so downstream leveling can justify its level assignments.
    """

    label: str
    evidence: list[str] = Field(default_factory=list)
    mentioned_explicitly: bool = True


class ParsedResume(BaseModel):
    """A resume after LLM structuring.

    Parsed from the UNREDACTED text so profile sections (employers, schools)
    get real values. PII redaction happens later and only for the
    skill-extraction/leveling stage - see pii_scrubber.redact_resume_for_leveling.

    `employee_id` is assigned by the caller. Contact details (name/email/
    phone) are managed via the platform's account/profile features, and the
    parse prompt is instructed never to copy them into these fields.
    """

    employee_id: str
    headline: str | None = None  # e.g. "Backend Engineer, 5 yrs"
    current_title: str | None = None

    @field_validator("headline", "current_title", mode="before")
    @classmethod
    def _one_line_title(cls, value):
        # A model that answers with {"text": "..."} (object OR JSON-encoded
        # string) must never surface as a raw blob in the profile.
        if value is None:
            return None
        return single_line_text(value) or None
    total_years_experience: float | None = None
    seniority_level: str | None = (
        None  # e.g. junior/mid/senior/staff/lead - heuristic estimate
    )
    skills: list[ExtractedSkill] = Field(default_factory=list)
    work_experience: list[WorkExperience] = Field(default_factory=list)
    education: list[Education] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    publications: list[Publication] = Field(default_factory=list)
    awards: list[Award] = Field(default_factory=list)
    achievements: list[Achievement] = Field(default_factory=list)
    summary: str = ""  # short LLM-generated / extracted summary
    raw_text: str = ""  # the text this resume was parsed from


# --- Job description -> role requirement structure ---------------------------
# Mirrors the platform's role model: mandatory requirements every candidate
# must meet, plus alternative groups where satisfying ONE complete option
# per group is enough. Levels are intentionally absent here - the job
# requirement leveler assigns them after normalization.


class RequiredSkillSignal(BaseModel):
    """A skill demanded by the JD, with a note (quote or paraphrase) locating
    the demand in the text."""

    label: str
    evidence: list[str] = Field(default_factory=list)


class AlternativeOption(BaseModel):
    """One complete stack inside an alternative group, e.g. 'Python / Django'."""

    label: str
    skills: list[RequiredSkillSignal] = Field(default_factory=list)


class AlternativeGroup(BaseModel):
    group_label: str
    options: list[AlternativeOption] = Field(default_factory=list)


class ParsedJob(BaseModel):
    """A job description after extraction, PII scrubbing, and structuring.

    Skills are captured as free-text signals (explicitly listed OR inferred
    from responsibilities); normalization to graph keys happens next in the
    pipeline.
    """

    job_id: str
    title: str
    department: str | None = None

    @field_validator("title", mode="before")
    @classmethod
    def _one_line_title(cls, value) -> str:
        """Role titles are one line, never an echoed job description.

        Models answer this field with objects ({"text": "..."}), with that
        object JSON-encoded as a string, with the whole JD, or with a PII
        marker the scrubber substituted for a name - none of which is a
        role name.
        """
        from skill_gap_system.parsing.pii_scrubber import has_redaction

        title = single_line_text(value, max_len=160)
        if not title or has_redaction(title):
            return "Untitled role"
        return title
    job_family: str | None = None  # e.g. "Backend Engineering", "Product Design"
    seniority_level: str | None = None  # e.g. junior/mid/senior/staff/lead
    mandatory_skills: list[RequiredSkillSignal] = Field(default_factory=list)
    alternative_groups: list[AlternativeGroup] = Field(default_factory=list)
    responsibilities: list[str] = Field(default_factory=list)
    # Years-of-experience style "hard" cutoffs are intentionally NOT modeled
    # as filters anywhere in this system. We still capture the stated number
    # for display/context only.
    stated_years_experience: str | None = None
    summary: str = ""
    raw_text: str = ""
