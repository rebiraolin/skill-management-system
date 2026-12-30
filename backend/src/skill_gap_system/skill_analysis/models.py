"""Data contracts for the skill & gap analysis pipeline.

Each stage consumes/produces these models so stages stay independently
testable and swappable. Pipeline: parser -> normalizer -> leveler ->
gap_analyzer.

Level scales follow the platform spec exactly:
- Logical scale 0-5 everywhere: 0 no knowledge, 1 beginner,
  3 intermediate / can work independently, 5 expert. Level 0 is a valid
  in-memory value (the gap view renders missing skills as 0).
- Levels are FLOATS (numeric 0..5): leaf skills are usually whole numbers,
  but skills WITH aspects derive a weighted average (e.g. 2.35) from
  their aspects. Display rounds to one decimal; the DB stores numeric.
- Persistence note: the database stores only 1-5 (now numeric, not int) -
  an absent employee_skills row IMPLIES 0. When the Supabase layer lands,
  writers must skip/delete rows at level 0 instead of storing zeros.
  Derived parent levels are NEVER persisted, they are recomputed on read
  from employee_skills + employee_aspect_levels.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

MIN_LEVEL = 0
MAX_LEVEL = 5

# Source vocabulary (spec uses 'resume' for LLM-parsed-from-resume levels;
# 'llm' covers other LLM-inferred assignments).
SkillSource = Literal["resume", "llm", "self_assessed", "cascade", "derived"]


class EmployeeSkillAssessment(BaseModel):
    """One skill the employee demonstrates, with supporting evidence."""

    skill: str  # canonical skill-graph key
    level: float = Field(ge=MIN_LEVEL, le=MAX_LEVEL)
    evidence: list[str] = Field(default_factory=list)
    source: SkillSource = "llm"
    rubric_version: str | None = None
    assessment_reason: str | None = None
    rubric_evidence: dict | None = None


class ResolvedRequirement(BaseModel):
    """A role requirement pinned to a canonical skill-graph key.

    Produced by normalizing a ParsedJob's free-text skill labels; levels
    are then assigned by the job requirement leveler on the same 0-5 scale
    (in practice requirements grade 1-5; 0 would mean "no real demand").
    """

    skill: str  # canonical skill-graph key
    required_level: float = Field(default=0, ge=MIN_LEVEL, le=MAX_LEVEL)
    evidence: list[str] = Field(default_factory=list)


class ResolvedAlternativeOption(BaseModel):
    """One complete stack inside an alternative group, on canonical keys."""

    label: str
    skills: list[ResolvedRequirement] = Field(default_factory=list)


class ResolvedAlternativeGroup(BaseModel):
    group_label: str
    options: list[ResolvedAlternativeOption] = Field(default_factory=list)


class ResolvedRole(BaseModel):
    """A ParsedJob after normalization + requirement leveling: the target
    the gap analyzer compares an employee against."""

    job_id: str
    title: str = ""
    mandatory: list[ResolvedRequirement] = Field(default_factory=list)
    alternative_groups: list[ResolvedAlternativeGroup] = Field(default_factory=list)


# --- Gap analysis outputs -----------------------------------------------------


class SkillGapItem(BaseModel):
    """Comparison of one required skill vs the employee's current level."""

    skill: str
    current_level: float = Field(ge=MIN_LEVEL, le=MAX_LEVEL)
    required_level: float = Field(ge=MIN_LEVEL, le=MAX_LEVEL)
    gap: float  # required_level - current_level; > 0 means a shortfall
    status: Literal["below", "met", "exceeds"]
    evidence: list[str] = Field(default_factory=list)


class OptionEvaluation(BaseModel):
    """How one alternative stack measures up against the employee."""

    option_label: str
    missing_skills: list[str] = Field(default_factory=list)  # keys below level
    total_deficit: int = 0  # sum of per-skill shortfalls across the option
    satisfied: bool = False


class GroupEvaluation(BaseModel):
    group_label: str
    options: list[OptionEvaluation] = Field(default_factory=list)
    best_option_label: str | None = None  # fewest missing, then lowest deficit
    satisfied_by_any_option: bool = False


class SkillGapReport(BaseModel):
    """Final output of the analysis pipeline for one employee vs one role.

    Readiness rule (per spec): all mandatory requirements met AND at least
    one complete option per alternative group satisfied.
    """

    employee_id: str
    job_id: str
    mandatory_gaps: list[SkillGapItem] = Field(default_factory=list)
    groups: list[GroupEvaluation] = Field(default_factory=list)
    unmet_mandatory_count: int = 0
    unmet_group_count: int = 0
    ready: bool = False
    summary: str = ""
