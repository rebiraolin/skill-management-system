"""Resume Assessment Rubric v3. Same accepted evidence always gives the same level."""
import hashlib
import json
import re
import unicodedata
from pydantic import BaseModel, ConfigDict, Field

#: v3 restores the "independent complex work" tier: the v2 rewrite dropped
#: the level-4 assignment while keeping its reason string, so a complete
#: advanced example (challenge + approach + outcome) scored 3 and only the
#: two-example influence tier could reach 5. Bumping invalidates the parse
#: cache (the fingerprint includes this version) so stale level-3 rows are
#: recomputed on the next upload.
RUBRIC_VERSION = "resume-rubric-v3"

class Example(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # A short description identifying one distinct task/project.
    context: str
    practical: list[str] = Field(default_factory=list)
    independent: list[str] = Field(default_factory=list)
    challenge: list[str] = Field(default_factory=list)
    approach: list[str] = Field(default_factory=list)
    outcome: list[str] = Field(default_factory=list)

class SkillEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    skill_key: str
    familiarity: list[str] = Field(default_factory=list)
    examples: list[Example] = Field(default_factory=list)
    influence: list[str] = Field(default_factory=list)

class EvidenceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assessed: list[SkillEvidence]

def normalize_text(text):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).strip()

def score_evidence(item, resume_text):
    """Score a skill from the checklist structure alone; never reject evidence.

    Evidence notes may be short quotes or paraphrases - the extractor is
    responsible for grounding them in the resume. Verbatim matching proved
    provenance, not truth (a copied passage says nothing about the claimed
    level), while rejecting whole parses whenever a free model reworded
    anything, so it is no longer enforced. The one guard kept is for the
    expert tier: repeated or overlapping contexts cannot establish two
    distinct examples. `resume_text` is kept for signature stability only.
    """
    level = 1 if item.familiarity else 0
    advanced_contexts = []
    for example in item.examples:
        if not example.practical:
            continue
        level = max(level, 2)
        if not example.independent:
            continue
        level = max(level, 3)
        if not (example.challenge and example.approach and example.outcome):
            continue
        level = max(level, 4)
        advanced_contexts.append(_content_tokens(example.context))
    if item.influence and _distinct_example_count(advanced_contexts) >= 2:
        level = 5
    reasons = ["Insufficient resume evidence", "Explicit familiarity or learning", "Concrete practical use",
               "Independent delivery or responsibility", "Independent complex work with approach and outcome",
               "Multiple advanced examples and supported influence on others"]
    return level, reasons[level]


def _content_tokens(text):
    return set(normalize_text(text).casefold().split())


def _distinct_example_count(token_sets):
    """Count contexts that are neither duplicates nor nested subsets of one
    another - the token-level stand-in for the old exact-substring overlap
    check, so the same work reworded twice still counts as one example."""
    distinct = []
    for tokens in token_sets:
        if any(tokens <= kept or kept <= tokens for kept in distinct):
            continue
        distinct.append(tokens)
    return len(distinct)

def assessment_fingerprint(resume_text, catalogue, policy):
    payload = [RUBRIC_VERSION, normalize_text(resume_text), catalogue, policy]
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
