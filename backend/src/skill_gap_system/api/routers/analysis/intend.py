"""Spotlight Q&A: the ``/intend`` keystroke-oracle endpoint.

The endpoint is thin but long by nature: it is one hierarchical prompt
flow (scope -> action/intent -> entities) with three resolution tiers
(Jev deterministic, LLM tool loop, heuristic). The pure logic it
dispatches to lives in ``skill_analysis/spotlight.py``.
"""
from __future__ import annotations

import asyncio
import logging
import re

from fastapi import Depends
from pydantic import BaseModel, Field

from skill_gap_system.api.demo_mode import effective_user_type
from skill_gap_system.api.dependencies import (
    get_current_user_id,
    get_llm_client,
    get_required_supabase_client,
    get_skill_graph,
)
from skill_gap_system.api.rate_limit import INTEND_RATE_LIMIT
from skill_gap_system.api.routers.analysis.common import router
from skill_gap_system.skill_analysis.skill_graph import SkillGraphContext
from skill_gap_system.shared.llm.client import LLMClient
from skill_gap_system.supabase_store import fetch_all_rows


logger = logging.getLogger(__name__)



class IntendRequest(BaseModel):
    text: str
    limit: int = Field(default=5, ge=1, le=10)
    # Retained for older frontends, but never trusted. The endpoint derives
    # the effective user type from the authenticated employee profile.
    user_type: str = "employee"


class IntendSkillHit(BaseModel):
    skill_key: str
    label: str
    probability: float


class IntendRoleHit(BaseModel):
    role_id: str
    name: str
    probability: float


class IntendAction(BaseModel):
    type: str
    skill_key: str | None = None
    role_id: str | None = None
    section: str | None = None
    tab: str | None = None
    label: str = ""
    detail: str = ""
    link: str = ""
    confidence: float = 0.0
    # Tool-loop answers: citation-checked bullets (plain strings for the UI).
    bullets: list[str] = Field(default_factory=list)


class IntendResponse(BaseModel):
    skills: list[IntendSkillHit] = Field(default_factory=list)
    roles: list[IntendRoleHit] = Field(default_factory=list)
    action: IntendAction | None = None
    confidence: float = 0.0
    method: str  # 'deterministic', 'jev', 'llm', or 'heuristic'


# Intent-routed actions per user type. The Choice criteria are the
# descriptions; code maps the winning type onto navigation/params.
INTEND_ACTIONS: dict[str, dict[str, str]] = {
    "employee": {
        "quiz_skill": "Test myself on a skill with an interactive quiz",
        "open_skill": "Look up a skill: its level, aspects, and unlock path",
        "edit_skills": "Edit my own skill levels",
        "view_plan": "See my learning plan and skill gaps",
        "browse_roles": "Browse the roles catalogue",
        "open_role": "Look up a specific role",
        "open_profile": "Go to my profile (resume upload, derive skills)",
        "open_quiz": "Open the skill quiz page",
        "none": "None of these; just searching",
    },
    "lnd": {
        "lnd_section": "Open an L&D analytics section",
        "browse_roles": "Browse roles and workforce readiness",
        "open_role": "Look up a specific role's workforce readiness",
        "none": "None of these; just searching",
    },
    "admin": {
        "admin_tab": "Open an admin section",
        "browse_roles": "Browse and manage the roles catalogue",
        "open_role": "Look up a specific role to manage it",
        "none": "None of these; just searching",
    },
}

#: Navigation vocabulary lives with the spotlight's page map, so the
#: router's Choice criteria and the list_sections tool can never drift.
from skill_gap_system.skill_analysis.spotlight import (  # noqa: E402
    ADMIN_TABS,
    LND_SECTIONS,
)

#: Minimum action-Choice confidence before the spotlight offers to run it.
ACTION_MIN_CONFIDENCE = 0.55


@router.post("/intend", response_model=IntendResponse)
async def intend_endpoint(
    body: IntendRequest,
    graph: SkillGraphContext = Depends(get_skill_graph),
    _user: str = Depends(get_current_user_id),
    supabase=Depends(get_required_supabase_client),
    llm_client: LLMClient | None = Depends(get_llm_client),
    _rl: None = Depends(INTEND_RATE_LIMIT),
):
    """General spotlight Q&A + action router (keystroke-oracle).

    Understanding belongs to models, answers belong to data:

    1. **Jev fast lane** (two batched calls): scope/area/action/intent
       Choice, then skill/role entity Choice. A valid intent dispatches to
       a pure answer computer (graph, snapshots, roles, directory).
    2. **LLM composed answers** (bounded tool loop): when Jev yields no
       action (or Jev is off), the model answers arbitrary questions by
       calling read-only tools over the same context - list_skills,
       get_skill, find_gaps, list_roles, get_role, search_people, get_me -
       and writes citation-backed bullets. Links/ids/citations are
       validated in code. Fires whenever a provider is configured.
    3. **Heuristic search** (no model): substring + typo-tolerant fuzzy
       matching. Honest degraded mode.

    Hierarchical to stay under the 255-option Choice cap. For <3 chars,
    plain empty results (same shape) so typing never flashes answers.
    """
    from skill_gap_system.shared import jev as jev_module
    from skill_gap_system.skill_analysis import spotlight as spot_mod
    from skill_gap_system.supabase_store import load_analytics_bundle

    text = (body.text or "").strip()
    if len(text) < 3:
        # Bail BEFORE touching the database: the spotlight fires per debounced
        # keystroke, so short queries must cost nothing - not even the
        # user-type lookup below.
        return IntendResponse(skills=[], roles=[], action=None, confidence=0.0, method="heuristic")

    # The Supabase client is synchronous; every call here must stay off the
    # event loop or one slow DB round trip stalls ALL in-flight requests.
    def _user_type_lookup() -> str:
        # Demo-mode aware: an admin viewing as employee/lnd gets that
        # perspective here (and therefore in Spotlight) too.
        stored = effective_user_type(supabase, _user)
        return stored if stored in INTEND_ACTIONS else "employee"

    user_type = await asyncio.to_thread(_user_type_lookup)

    def _role_rows_lookup() -> list:
        # Paged, not .limit(N): the catalogue feeds role answers and entity
        # resolution, so anything past an arbitrary cut would silently vanish
        # from search results.
        try:
            return fetch_all_rows(
                supabase, "roles", "id,name",
                eq={"is_active": True}, order_by="name",
            )
        except Exception:
            return []

    role_rows = await asyncio.to_thread(_role_rows_lookup)

    # --- Spotlight Q&A context (shared by all three resolution tiers) ---
    ctx = spot_mod.SpotlightContext(graph, user_type)
    ctx.role_rows = role_rows
    ctx.supabase = supabase

    async def _load_workforce() -> None:
        """Fill workforce context lazily - only when a tier can use it.

        The cached analytics bundle makes this cheap on repeat keystrokes,
        but it still costs a thread hop, so employees (whose answers never
        include workforce rows) skip the employees part entirely.
        """
        if ctx.employees or ctx.roles:
            return

        def _fetch() -> None:
            try:
                _bundle_emps, _bundle_roles = load_analytics_bundle(supabase, graph)
            except Exception:
                _bundle_emps, _bundle_roles = [], []
            if user_type in ("lnd", "admin"):
                ctx.employees, ctx.roles = _bundle_emps, _bundle_roles
            else:
                ctx.employees, ctx.roles = [], _bundle_roles

        await asyncio.to_thread(_fetch)

    skill_mentions = spot_mod.find_skill_mentions(text, graph)
    role_mentions = spot_mod.find_role_mentions(text, role_rows)

    async def _load_directory():
        if ctx.users:
            return ctx.users

        def _fetch() -> list:
            # Paged, not .limit(N): an admin searching for person #201 must
            # not get an empty answer that looks like "no such person".
            try:
                return fetch_all_rows(
                    supabase, "employees", "id,full_name,email,user_type",
                    order_by="full_name",
                )
            except Exception:
                return []

        ctx.users = await asyncio.to_thread(_fetch)
        return ctx.users

    async def _user_hits_for(intent: str) -> list | None:
        """Directory matches for user intents, loaded lazily.

        None = the query named nobody (navigation owns that case);
        [] = a named search with no match.
        """
        if intent not in ("user_find", "user_disable") or user_type != "admin":
            return []
        matches, had_query = spot_mod.find_user_mentions(text, await _load_directory())
        return [u for u, _ in matches] if had_query else None

    async def _load_personal() -> None:
        if ctx.my_loaded:
            return
        ctx.my_loaded = True
        if user_type != "employee":
            return

        def _fetch() -> tuple[dict, str | None]:
            levels: dict[str, float] = {}
            target: str | None = None
            try:
                from skill_gap_system.supabase_store import load_effective_employee_levels
                levels = load_effective_employee_levels(supabase, _user, graph)
            except Exception:
                levels = {}
            try:
                prof_rows = list(supabase.table("employees").select("target_role_id")
                                 .eq("id", _user).execute().data or [])
                if prof_rows and prof_rows[0].get("target_role_id"):
                    target = str(prof_rows[0]["target_role_id"])
            except Exception:
                pass
            return levels, target

        ctx.my_levels, ctx.my_target_role_id = await asyncio.to_thread(_fetch)

    def _spotlight_response(action_dict: dict, method: str) -> IntendResponse:
        skills = [
            IntendSkillHit(skill_key=k, label=graph.label(k),
                           probability=spot_mod.mention_prob(s))
            for k, s in skill_mentions[:body.limit]
        ]
        roles = [
            IntendRoleHit(role_id=rid, name=name,
                          probability=spot_mod.mention_prob(s))
            for rid, name, s in role_mentions[:3]
        ]
        action = IntendAction(
            type=action_dict.get("type", "answer"),
            label=action_dict.get("label", ""),
            detail=action_dict.get("detail", ""),
            link=action_dict.get("link", "") or "",
            skill_key=action_dict.get("skill_key"),
            role_id=action_dict.get("role_id"),
            confidence=float(action_dict.get("confidence", 0.9)),
        )
        conf = max([action.confidence]
                   + [h.probability for h in skills]
                   + [h.probability for h in roles])
        return IntendResponse(skills=skills, roles=roles, action=action,
                              confidence=round(conf, 3), method=method)

    async def _llm_answer() -> IntendResponse | None:
        """Composed answer: a bounded tool loop. The model starts from a
        one-screen workspace brief and pulls exactly the data a novel
        question needs via read-only tools (list_skills, get_skill,
        find_gaps, list_roles, get_role, search_people, get_me), then
        answers in short bullets. Every bullet must cite tool-result ids;
        code re-checks citations and numbers before display, so arbitrary
        queries get real answers without the model ever inventing data.
        Fires whenever an LLM provider is configured, independent of
        JEV_ONLY (which scopes the *parsing* pipeline, not interactive
        Q&A).
        """
        if llm_client is None or not spot_mod.needs_understanding(text):
            return None
        try:
            # Role views power get_my_target / compare_roles / get_role for
            # everyone; _load_workforce already scopes employees to roles only.
            await _load_workforce()
            if user_type == "employee":
                await _load_personal()
            if user_type == "admin":
                await _load_directory()
            composed = await spot_mod.run_tool_loop(llm_client, ctx, text)
            if composed is None:
                return None
            return IntendResponse(
                skills=[], roles=[],
                action=IntendAction(**composed),
                confidence=0.5, method="llm",
            )
        except Exception as exc:
            logger.warning("Spotlight composed answer skipped: %s", exc)
            return None

    def local_hits():
        folded = text.casefold()
        stop = {
            "skill", "skills", "what", "with", "from", "that", "this",
            "have", "will", "would", "like", "know", "good", "about",
            "your", "want", "need", "help", "learn", "role", "roles",
            "work", "does", "into", "them", "they", "then", "than",
            "show", "tell", "give", "open", "please", "available", "the",
        }
        words = [
            word for word in re.split(r"\W+", folded)
            if len(word) >= 3 and word not in stop
        ]
        skills = [
            IntendSkillHit(skill_key=k, label=graph.label(k), probability=1.0)
            for k in sorted(graph.keys)
            if folded in k.casefold() or folded in graph.label(k).casefold()
        ][: body.limit]
        if not skills:
            # Sentence query with no verbatim hit: fall back to significant
            # word overlap so "how good am i at python" still finds Python.
            scored = []
            for k in sorted(graph.keys):
                hay = f"{k} {graph.label(k)}".casefold()
                hay_words = set(re.split(r"\W+", hay))
                hits = sum(1 for word in words if word in hay_words)
                if hits:
                    scored.append((hits, k))
            scored.sort(key=lambda t: (-t[0], t[1]))
            skills = [
                IntendSkillHit(skill_key=k, label=graph.label(k), probability=0.5)
                for _, k in scored[: body.limit]
            ]
        if not skills:
            # Typo-tolerant last resort ("pythn"): difflib over the skill
            # vocabulary. Same matcher the deterministic tier uses, so
            # offline behavior stays consistent with it.
            skills = [
                IntendSkillHit(skill_key=k, label=graph.label(k),
                               probability=spot_mod.mention_prob(s))
                for k, s in spot_mod.find_skill_mentions(text, graph, body.limit)
                if s >= 1.0
            ]

        role_scores: list[tuple[float, dict]] = []
        for row in role_rows:
            name = str(row.get("name") or "")
            hay = name.casefold()
            if folded == hay:
                score = 1.0
            elif folded in hay or (len(folded) >= 4 and hay in folded):
                score = 0.9
            else:
                hay_words = set(re.split(r"\W+", hay))
                hits = sum(1 for word in words if word in hay_words)
                score = hits / max(len(words), 1) * 0.7 if hits else 0.0
            if score >= 0.35:
                role_scores.append((score, row))
        role_scores.sort(key=lambda item: (-item[0], str(item[1].get("name") or "")))
        roles = [
            IntendRoleHit(
                role_id=str(row["id"]),
                name=str(row.get("name") or "Role"),
                probability=round(score, 3),
            )
            for score, row in role_scores[: body.limit]
        ]
        if not roles:
            # Typo-tolerant last resort for role names ("backned engineer").
            roles = [
                IntendRoleHit(role_id=rid, name=name,
                              probability=spot_mod.mention_prob(s))
                for rid, name, s in spot_mod.find_role_mentions(text, role_rows, 3)
                if s >= 1.0
            ]

        action = None
        def action_out(action_type: str, label: str = "", **params):
            return IntendAction(
                type=action_type, label=label, confidence=1.0, **params,
            )

        # An exact/strong role-name query opens that role for every user type.
        if roles and roles[0].probability >= 0.85:
            action = action_out(
                "open_role", roles[0].name,
                role_id=roles[0].role_id,
            )
        elif user_type == "employee":
            if any(phrase in folded for phrase in ("learning plan", "my plan", "skill gap")):
                action = action_out("view_plan", "My learning plan")
            elif any(phrase in folded for phrase in ("browse roles", "available roles", "what roles", "show roles")):
                action = action_out("browse_roles", "Browse roles")
            elif "profile" in folded or "resume" in folded:
                action = action_out("open_profile", "My profile")
            elif "quiz" in folded or "test my skill" in folded:
                action = action_out("open_quiz", "Skill quiz")
            elif any(phrase in folded for phrase in ("edit skills", "my skills", "add skill")):
                action = action_out("edit_skills", "My skills")
        elif user_type == "lnd":
            sections = [
                (("role readiness", "readiness pipeline"), "readiness", "Role readiness pipeline"),
                (("internal mobility", "mobility"), "mobility", "Internal mobility"),
                (("category coverage", "categories"), "categories", "Category coverage"),
                (("training demand", "training needs", "skill gaps", "skills gap"), "demand", "Target-role training needs"),
                (("leverage", "foundational reach"), "leverage", "Foundational skill reach"),
                (("training priority", "priority"), "priority", "Training priority index"),
                (("coverage risk", "bus factor", "risk"), "risk", "Skill coverage risk"),
                (("level distribution", "distribution"), "distribution", "Skill level distribution"),
                (("strongest skills", "strengths"), "strengths", "Strongest skills"),
                (("workforce overview", "overview"), "overview", "Workforce overview"),
            ]
            for phrases, section, label in sections:
                if any(phrase in folded for phrase in phrases):
                    action = action_out("lnd_section", label, section=section)
                    break
            if action is None and any(phrase in folded for phrase in ("browse roles", "available roles", "what roles", "show roles")):
                action = action_out("browse_roles", "Browse role readiness")
        elif user_type == "admin":
            tabs = [
                (("user management", "manage users", "users"), "users", "User management"),
                (("role management", "manage roles", "available roles", "what roles", "show roles"), "roles", "Role management"),
                (("skill management", "manage skills"), "skills", "Skill management"),
                (("bulk import", "import skills"), "bulk-import", "Bulk import"),
                (("jd upload", "job description", "upload jd"), "jd-upload", "JD upload"),
            ]
            for phrases, tab, label in tabs:
                if any(phrase in folded for phrase in phrases):
                    action = action_out("admin_tab", label, tab=tab)
                    break
            if action is None and any(phrase in folded for phrase in ("browse roles", "available roles", "what roles", "show roles")):
                action = action_out("browse_roles", "Role management")

        confidence = max(
            [hit.probability for hit in skills]
            + [hit.probability for hit in roles]
            + ([action.confidence] if action else [0.0])
        )
        return IntendResponse(
            skills=skills, roles=roles, action=action,
            confidence=confidence, method="heuristic",
        )

    if not jev_module.is_configured():
        # No Jev: instant navigation first (it never needs a model),
        # then one composed LLM answer, else heuristic search.
        local_first = local_hits()
        if local_first.action is not None:
            return local_first
        answered = await _llm_answer()
        if answered is not None:
            answered.skills = answered.skills or local_first.skills
            answered.roles = answered.roles or local_first.roles
            answered.confidence = round(max(
                [answered.confidence]
                + [h.probability for h in answered.skills]
                + [h.probability for h in answered.roles]), 3)
            return answered
        return local_first

    categories = sorted({graph.category_by_key.get(k) or "Uncategorized" for k in graph.keys})

    # Answer menu: candidate truths computed deterministically (workforce
    # aggregates for lnd/admin, personal stats for employees). Jev only
    # matches the query to one of them in stage 1 — it never invents data.
    from skill_gap_system.skill_analysis import lnd_analytics as lnd_mod

    menu: list[dict] = []
    try:
        if user_type in ("lnd", "admin"):
            await _load_workforce()
            menu = lnd_mod.build_answer_menu(graph, ctx.employees, ctx.roles)
        elif user_type == "employee":
            await _load_personal()
            await _load_workforce()  # role rows feed the personal menu
            my_levels = ctx.my_levels
            target_role_id = ctx.my_target_role_id
            menu = lnd_mod.build_answer_menu(
                graph, [], ctx.roles,
                me={"levels": my_levels, "target_role_id": target_role_id},
            )
    except Exception as exc:
        logger.warning("Answer menu skipped: %s", exc)
        menu = []
    stage1_questions: dict = {
        "scope": {
            "type": "choice",
            "instructions": (
                "Is this request about workplace skills, job roles, career development, "
                "the user's workspace, or an available action? Reject unrelated topics "
                "such as weather, news, entertainment, shopping, recipes, or general trivia."
            ),
            "criteria": {
                "in_scope": "Relevant to this skill-management platform.",
                "out_of_scope": "Unrelated to this skill-management platform.",
            },
        },
        "area": {
            "type": "choice",
            "instructions": "What area of professional skills is the user asking about?",
            "criteria": {c: None for c in categories} | {
                "none": "Not about workplace skills at all."},
        },
        "action": {
            "type": "choice",
            "instructions": (
                f"What does the user want to DO? They are logged in as {user_type}. "
                "Pick the matching action, else none."
            ),
            "criteria": INTEND_ACTIONS[user_type],
        },
        # Question answering: WHAT does the user want to KNOW? The
        # options are the spotlight.INTENTS vocabulary; code computes the
        # answer from the matched entities, the model only classifies.
        "intent": {
            "type": "choice",
            "instructions": (
                "What kind of answer does this question need? Match the "
                "user's question to the closest answer kind, else none."
            ),
            "criteria": spot_mod.INTENTS,
        },
    }
    if user_type == "lnd":
        stage1_questions["section"] = {
            "type": "choice",
            "instructions": "Which analytics section does the user want to see?",
            "criteria": {key: label for key, label in LND_SECTIONS} | {
                "none": "No specific section."},
        }
    elif user_type == "admin":
        stage1_questions["tab"] = {
            "type": "choice",
            "instructions": "Which admin section does the user want to open?",
            "criteria": {key: label for key, label in ADMIN_TABS} | {
                "none": "No specific section."},
        }
    if menu:
        stage1_questions["answer"] = {
            "type": "choice",
            "instructions": (
                "Which one of these computed answers best responds to the "
                "user's question? Pick it only if it genuinely addresses "
                "what was asked, else none."
            ),
            "criteria": {item["id"]: item["summary"] for item in menu} | {
                "none": "None of these answers the question."},
        }
    try:
        stage1 = await jev_module.system_one({"query": text}, stage1_questions)
    except Exception as exc:
        logger.warning("Intent stage 1 skipped: %s", exc)
        return local_hits()
    if not stage1:
        return local_hits()

    def _choice(qid: str):
        raw = stage1.get(qid) or {}
        try:
            conf = float(raw.get("confidence", 0.0))
        except (TypeError, ValueError):
            conf = 0.0
        return raw.get("choice"), conf, raw.get("probabilities") or {}

    scope_choice, scope_conf, _scope_probs = _choice("scope")
    # Stage 1 is the only semantic call needed to reject unrelated questions.
    # Older Jev responses/tests may omit `scope`, so only enforce an explicit,
    # reasonably confident out-of-scope decision.
    if scope_choice == "out_of_scope" and scope_conf >= 0.5:
        return local_hits()

    area_choice, confidence, probs = _choice("area")
    action_choice, action_conf, _action_probs = _choice("action")
    intent_choice, intent_conf, _ip = _choice("intent")
    has_intent = bool(intent_choice and intent_choice != "none"
                      and intent_conf >= spot_mod.MODEL_INTENT_FLOOR)
    if not area_choice or area_choice == "none" or confidence < 0.4:
        skill_pool: list[str] = []
    else:
        ranked_cats = sorted(
            ((c, float(probs.get(c, 0.0))) for c in categories),
            key=lambda t: -t[1],
        )
        picked, mass = [], 0.0
        for cat, prob in ranked_cats:
            if len(picked) >= 3 or (picked and mass >= 0.7):
                break
            picked.append(cat)
            mass += prob
        skill_pool = [k for k in sorted(graph.keys)
                      if (graph.category_by_key.get(k) or "Uncategorized") in picked][:150]
    # Prompt-vocabulary caps, NOT data truncation: stage 2 is one Choice with
    # a 255-option ceiling, so only a slice of the catalogue can be offered as
    # selectable entities. Roles/skills past the cut are still resolved - the
    # deterministic mention matchers run over the full catalogue and are used
    # as the backup for exactly this case.
    role_pool = [(str(r["id"]), r.get("name") or "Role") for r in role_rows][:200]

    questions: dict = {}
    if skill_pool:
        questions["skill"] = {
            "type": "choice",
            "instructions": (
                f"Which catalogue skill best matches what the user wants: {text!r}? "
                "Pick the closest semantic match, else none."
            ),
            "criteria": {k: graph.label(k) for k in skill_pool} | {
                "none": "No catalogue skill matches."},
        }
    if role_pool:
        questions["role"] = {
            "type": "choice",
            "instructions": (
                f"Which role best matches what the user wants: {text!r}? "
                "Else none."
            ),
            "criteria": {rid: name for rid, name in role_pool} | {
                "none": "No role matches."},
        }
    stage2: dict = {}
    if questions:
        try:
            stage2 = await jev_module.system_one({"query": text}, questions)
        except Exception as exc:
            logger.warning("Intent stage 2 skipped: %s", exc)
            stage2 = {}
    if not stage2 and skill_pool and not has_intent and not menu:
        # Entity resolution failed with no question intent and no menu to
        # match: nothing downstream can use the pools, so degrade early.
        # A valid intent proceeds (dispatcher backs up with deterministic
        # mentions); a menu proceeds (its Choice may still hit); the LLM
        # composer below needs neither.
        return local_hits()

    def top_hits(answer, valid: set, limit: int):
        if not isinstance(answer, dict):
            return []
        # Jev exposes the full probability distribution even when it chooses
        # `none`. Those residual probabilities are alternatives, not search
        # results, and previously caused unrelated queries to show skills.
        if answer.get("choice") in (None, "none"):
            return []
        probs = answer.get("probabilities") or {}
        ranked = sorted(
            ((k, p) for k, p in probs.items() if k in valid and k != "none"),
            key=lambda t: -t[1],
        )
        return [(k, round(float(p), 3)) for k, p in ranked[:limit] if float(p) >= 0.05]

    skill_keys = set(skill_pool)
    top_skills_for_action = top_hits(stage2.get("skill"), skill_keys, body.limit)
    skills = [
        IntendSkillHit(skill_key=k, label=graph.label(k), probability=p)
        for k, p in top_skills_for_action
    ]
    roles = []
    if role_pool:
        names = {rid: name for rid, name in role_pool}
        roles = [
            IntendRoleHit(role_id=k, name=names[k], probability=p)
            for k, p in top_hits(stage2.get("role"), set(names), 3)
        ]

    # Resolve navigation: confident action Choice required; skill/role
    # params reuse the stage-2 winners so no extra round trip is needed.
    # Question-shaped queries never navigate on a bare page-jump: phrasing
    # like "what skills are recorded in my profile" classifies as
    # open_profile, and navigation would shadow the real answer (deterministic
    # or composed). Analytic navigation (lnd_section, admin_tab, view_plan,
    # browse_roles) IS a valid answer to a question and stays allowed.
    _bare_nav_blocked = spot_mod.is_question_like(text) and action_choice in (
        "open_profile", "open_quiz", "edit_skills",
    )

    nav_action = None
    if (action_choice and action_choice != "none"
            and action_choice in INTEND_ACTIONS[user_type]
            and action_conf >= ACTION_MIN_CONFIDENCE
            and not _bare_nav_blocked):
        params: dict = {"type": action_choice, "confidence": round(action_conf, 3)}
        if action_choice in ("quiz_skill", "open_skill"):
            if top_skills_for_action:
                params["skill_key"] = top_skills_for_action[0][0]
                params["label"] = graph.label(top_skills_for_action[0][0])
            elif action_choice == "quiz_skill":
                pass  # blank quiz page is still useful
            else:
                action_choice = None
        elif action_choice == "open_role":
            role_names = {rid: name for rid, name in role_pool} if role_pool else {}
            role_hits = top_hits(stage2.get("role"), set(role_names), 1) if role_pool else []
            if role_hits:
                params["role_id"] = role_hits[0][0]
                params["label"] = role_names[role_hits[0][0]]
            else:
                action_choice = None
        elif action_choice == "lnd_section":
            section_choice, _conf, _p = _choice("section")
            section_labels = dict(LND_SECTIONS)
            if section_choice in section_labels:
                params["section"] = section_choice
                params["label"] = section_labels[section_choice]
            else:
                action_choice = None
        elif action_choice == "admin_tab":
            tab_choice, _conf, _p = _choice("tab")
            tab_labels = dict(ADMIN_TABS)
            if tab_choice in tab_labels:
                params["tab"] = tab_choice
                params["label"] = tab_labels[tab_choice]
            else:
                action_choice = None
        if action_choice is not None:
            nav_action = IntendAction(**params)

    # Resolve answer: the winning menu item, same confidence gate. A Jev
    # intent classification dispatches through the same deterministic
    # answer computer (entities from stage 2, deterministic mentions as
    # backup). Highest confidence among navigation, menu, and computed
    # answers wins.
    ans_action = None
    if menu:
        ans_choice, ans_conf, _p = _choice("answer")
        hit = next((m for m in menu if m["id"] == ans_choice), None)
        if hit is not None and ans_conf >= ACTION_MIN_CONFIDENCE:
            ans_action = IntendAction(
                type="answer", label=hit["title"], detail=hit["detail"],
                link=hit["link"], confidence=round(ans_conf, 3),
            )
    spot_action = None
    if has_intent:
        _sk = [k for k, _ in top_hits(stage2.get("skill"), skill_keys, 5)] or \
            [k for k, _ in skill_mentions[:2]]
        _rh: list = []
        if role_pool:
            _names = {rid: name for rid, name in role_pool}
            _rh = [(rid, _names[rid]) for rid, _ in top_hits(stage2.get("role"), set(_names), 1)]
        if not _rh:
            _rh = [(rid, name) for rid, name, _ in role_mentions[:1]]
        _uh = await _user_hits_for(intent_choice)
        _res = spot_mod.answer(intent_choice, _sk, _rh, _uh, ctx,
                                limit=spot_mod.extract_count(text),
                                query=text)
        if _res is not None:
            spot_action = IntendAction(
                type=_res.get("type", "answer"),
                label=_res.get("label", ""),
                detail=_res.get("detail", ""),
                link=_res.get("link", "") or "",
                skill_key=_res.get("skill_key"),
                role_id=_res.get("role_id"),
                confidence=round(intent_conf, 3),
            )
    cands = [a for a in (nav_action, ans_action, spot_action) if a is not None]
    action = max(cands, key=lambda a: a.confidence) if cands else None

    # Jev produced no action: let the LLM compose one from the data pack
    # (single call) before degrading to heuristic search.
    if action is None:
        answered = await _llm_answer()
        if answered is not None:
            return answered

    # Deterministic matching is always available and fills gaps when Jev does
    # not confidently resolve a common navigation phrase or catalogue name.
    # It never overrides a confident semantic answer.
    local = local_hits()
    if not skills:
        skills = local.skills
    if not roles:
        roles = local.roles
    if action is None:
        action = local.action

    try:
        area_conf_out = round(float(confidence), 3)
    except (TypeError, ValueError):
        area_conf_out = 0.0
    return IntendResponse(
        skills=skills, roles=roles, action=action,
        confidence=area_conf_out, method="jev",
    )
