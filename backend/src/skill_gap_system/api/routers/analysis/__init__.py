"""Skill & gap analysis endpoints (``/analysis/*``).

The original single module outgrew itself, so the routes are split by
concern and each submodule registers on the shared ``router`` in
``common``. Public names are re-exported here so callers keep importing
from ``skill_gap_system.api.routers.analysis``.
"""
from skill_gap_system.api.routers.analysis.common import router

# Side-effect import: each submodule decorates `router` with its routes.
from skill_gap_system.api.routers.analysis import (  # noqa: F401
    jd_parse,
    jd_preview,
    parsing,
    plans,
    reports,
    resume_preview,
    skills,
)
from skill_gap_system.api.routers.analysis.intend import (
    IntendAction,
    IntendRequest,
    IntendResponse,
    IntendRoleHit,
    IntendSkillHit,
    intend_endpoint,
)
from skill_gap_system.api.routers.analysis.jd_parse import (
    TriggerJdParseRequest,
    TriggerJdParseResponse,
    trigger_jd_parse,
)
from skill_gap_system.api.routers.analysis.jd_preview import (
    JdPreviewRequest,
    JdPreviewResponse,
    JdPublishRequest,
    JdPublishResponse,
    jd_preview,
    jd_publish,
)
from skill_gap_system.api.routers.analysis.parsing import (
    TriggerParseRequest,
    TriggerParseResponse,
    derive_from_profile,
    test_pipeline_endpoint,
    trigger_resume_parse,
)
from skill_gap_system.api.routers.analysis.resume_preview import (
    ResumeApplyRequest,
    ResumeApplyResponse,
    ResumePreviewRequest,
    ResumePreviewResponse,
    ResumeSkillDraft,
    resume_apply,
    resume_preview,
)
from skill_gap_system.api.routers.analysis.plans import (
    GapRequest,
    LearningPathRequest,
    LearningPathResponse,
    RolePlansRequest,
    RolePlansResponse,
    gap_endpoint,
    learning_path_endpoint,
    role_plans_endpoint,
)
from skill_gap_system.api.routers.analysis.reports import (
    lnd_endpoint,
    role_document_endpoint,
)
from skill_gap_system.api.routers.analysis.skills import (
    BatchSkillLevelRequest,
    CascadeResponse,
    RankCandidateIn,
    RankNextRequest,
    RankNextResponse,
    SetSkillLevelRequest,
    batch_cascade_endpoint,
    cascade_endpoint,
    get_graph,
    rank_next_endpoint,
)

__all__ = [
    "router",
    "BatchSkillLevelRequest",
    "CascadeResponse",
    "GapRequest",
    "IntendAction",
    "IntendRequest",
    "IntendResponse",
    "IntendRoleHit",
    "IntendSkillHit",
    "JdPreviewRequest",
    "JdPreviewResponse",
    "JdPublishRequest",
    "JdPublishResponse",
    "LearningPathRequest",
    "LearningPathResponse",
    "RankCandidateIn",
    "RankNextRequest",
    "RankNextResponse",
    "ResumeApplyRequest",
    "ResumeApplyResponse",
    "ResumePreviewRequest",
    "ResumePreviewResponse",
    "ResumeSkillDraft",
    "RolePlansRequest",
    "RolePlansResponse",
    "SetSkillLevelRequest",
    "TriggerJdParseRequest",
    "TriggerJdParseResponse",
    "TriggerParseRequest",
    "TriggerParseResponse",
    "batch_cascade_endpoint",
    "cascade_endpoint",
    "derive_from_profile",
    "gap_endpoint",
    "get_graph",
    "intend_endpoint",
    "jd_preview",
    "jd_publish",
    "learning_path_endpoint",
    "lnd_endpoint",
    "rank_next_endpoint",
    "resume_apply",
    "resume_preview",
    "role_document_endpoint",
    "role_plans_endpoint",
    "test_pipeline_endpoint",
    "trigger_jd_parse",
    "trigger_resume_parse",
]
