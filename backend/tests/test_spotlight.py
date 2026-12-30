import unittest
from types import SimpleNamespace

from skill_gap_system.skill_analysis.learning_paths import RoleView
from skill_gap_system.skill_analysis.skill_graph import SkillGraphContext
from skill_gap_system.skill_analysis import spotlight as spot


def _graph():
    return SkillGraphContext.from_records(
        [
            {"key": "python", "label": "Python", "category": "Eng"},
            {"key": "django", "label": "Django", "category": "Eng"},
            {"key": "flask", "label": "Flask", "category": "Eng"},
            {"key": "sql", "label": "SQL", "category": "Data"},
        ],
        [
            {"source": "python", "target": "django", "kind": "requires"},
            {"source": "python", "target": "flask", "kind": "requires"},
        ],
    )


def _ctx(user_type="lnd"):
    ctx = spot.SpotlightContext(_graph(), user_type)
    ctx.employees = [
        SimpleNamespace(levels={"python": 4.0, "django": 3.0, "sql": 2.0}),
        SimpleNamespace(levels={"python": 2.0, "sql": 4.0}),
        SimpleNamespace(levels={"sql": 1.0}),
    ]
    ctx.roles = [
        RoleView(role_id="r1", name="Backend Engineer",
                 mandatory={"python": 3, "django": 2}, alternative_groups={}),
        RoleView(role_id="r2", name="Data Analyst",
                 mandatory={"sql": 3}, alternative_groups={}),
    ]
    ctx.role_rows = [{"id": "r1", "name": "Backend Engineer"},
                     {"id": "r2", "name": "Data Analyst"}]
    return ctx


class EntityTests(unittest.TestCase):
    def test_skill_exact_and_fuzzy(self):
        graph = _graph()
        self.assertEqual(spot.find_skill_mentions("python", graph)[0][0], "python")
        hits = spot.find_skill_mentions("how many skills will Python unlock?", graph)
        self.assertEqual(hits[0][0], "python")
        hits = spot.find_skill_mentions("compare django vs flask", graph)
        self.assertEqual([k for k, _ in hits[:2]], ["django", "flask"])

    def test_skill_no_match(self):
        self.assertEqual(spot.find_skill_mentions("weather today", _graph()), [])

    def test_role_mentions(self):
        rows = [{"id": "r1", "name": "Backend Engineer"}]
        hits = spot.find_role_mentions("am i ready for backend engineer", rows)
        self.assertEqual(hits[0][:2], ("r1", "Backend Engineer"))

    def test_user_mentions_strip_verbs(self):
        users = [{"full_name": "Abebe Kebede", "email": "abebe@co.com", "user_type": "employee"}]
        matches, had_query = spot.find_user_mentions("disable user abebe", users)
        self.assertTrue(had_query)
        self.assertEqual(matches[0][0]["email"], "abebe@co.com")
        self.assertEqual(spot.find_user_mentions("show users", users), ([], False))


class RouterContractTests(unittest.TestCase):
    """The intent vocabulary is the Jev fast lane's contract; the LLM
    composes directly from the data pack (no vocabulary needed)."""

    def test_vocabulary_covers_example_queries(self):
        for intent in ("skill_unlock_count", "wf_strongest", "wf_train_next",
                       "user_disable", "my_gap", "learn_next", "quiz_skill",
                       "skill_holders", "role_ready_count", "wf_bus_risk"):
            self.assertIn(intent, spot.INTENTS)
        self.assertIn("none", spot.INTENTS)

    def test_needs_understanding_gate(self):
        self.assertFalse(spot.needs_understanding("python"))
        self.assertFalse(spot.needs_understanding("py"))
        self.assertTrue(spot.needs_understanding("how many skills will python unlock"))
        self.assertTrue(spot.needs_understanding("python?"))

    def test_extract_count(self):
        self.assertEqual(spot.extract_count("what are our 3 weakest skills"), 3)
        self.assertEqual(spot.extract_count("top three risks"), 3)
        self.assertEqual(spot.extract_count("top 10 strongest skills"), 5)  # capped
        self.assertEqual(spot.extract_count("my python L3 level"), 1)  # level tag, not count
        self.assertEqual(spot.extract_count("weakest"), 1)
        self.assertEqual(spot.extract_count(""), 1)

    def test_validate_composed_answer(self):
        ctx = _ctx()
        good = spot.validate_llm_answer(
            {"answer": {"title": "Python unlocks 2 skills", "bullets": [],
                        "link": "/lnd/leverage", "skill_key": "python",
                        "role_id": None}}, ctx)
        self.assertEqual(good["skill_key"], "python")
        # Unknown ids and off-allowlist links are scrubbed, not passed through.
        scrubbed = spot.validate_llm_answer(
            {"answer": {"title": "Hi", "bullets": [],
                        "link": "https://evil.example",
                        "skill_key": "nope", "role_id": "nope"}}, ctx)
        self.assertEqual(scrubbed["link"], "")
        self.assertIsNone(scrubbed["skill_key"])
        self.assertIsNone(scrubbed["role_id"])
        self.assertIsNone(spot.validate_llm_answer({"nope": 1}, ctx))
        self.assertIsNone(spot.validate_llm_answer("text", ctx))
        # Overlong fields are truncated to row size.
        long_title = spot.validate_llm_answer(
            {"answer": {"title": "x" * 200, "bullets": []}}, ctx)
        self.assertEqual(len(long_title["label"]), 90)

    def test_mention_typos_resolve(self):
        graph = _graph()
        self.assertEqual(spot.find_skill_mentions("pythn", graph)[0][0], "python")
        hits = spot.find_skill_mentions("how many skills will pythn unlock?", graph)
        self.assertEqual(hits[0][0], "python")
        # Exact mentions still outrank fuzzy noise.
        hits = spot.find_skill_mentions("python and pythn", graph)
        self.assertEqual(hits[0], ("python", 3.0))

    def test_role_and_user_typo_resolve(self):
        rows = [{"id": "r1", "name": "Backend Engineer"}]
        hits = spot.find_role_mentions("backned engineer", rows)
        self.assertEqual(hits[0][0], "r1")
        users = [{"full_name": "Abebe Kebede", "email": "abebe@co.com",
                  "user_type": "employee"}]
        matches, had_query = spot.find_user_mentions("disable user abbee", users)
        self.assertTrue(had_query)
        self.assertEqual(matches[0][0]["email"], "abebe@co.com")


class AnswerTests(unittest.TestCase):
    def test_unlock_count(self):
        ctx = _ctx()
        out = spot.answer("skill_unlock_count", ["python"], [], [], ctx)
        self.assertEqual(out["type"], "answer")
        self.assertIn("unlocks 2", out["label"])
        self.assertEqual(out["link"], "/lnd/leverage")

    def test_unlock_employee_opens_skill(self):
        ctx = _ctx("employee")
        out = spot.answer("skill_unlock_count", ["python"], [], [], ctx)
        self.assertEqual(out["type"], "open_skill")
        self.assertEqual(out["skill_key"], "python")

    def test_unlock_list(self):
        ctx = _ctx()
        out = spot.answer("skill_unlock_list", ["python"], [], [], ctx)
        self.assertIn("Django", out["label"])
        self.assertIn("Flask", out["label"])

    def test_prereqs(self):
        ctx = _ctx()
        out = spot.answer("skill_prereqs", ["django"], [], [], ctx)
        self.assertIn("Python", out["label"])

    def test_holders(self):
        ctx = _ctx()
        out = spot.answer("skill_holders", ["python"], [], [], ctx)
        self.assertIn("2 hold", out["label"])
        self.assertIn("1 at L3", out["detail"])

    def test_demand(self):
        ctx = _ctx()
        out = spot.answer("skill_demand", ["python"], [], [], ctx)
        self.assertIn("1 role", out["label"])
        self.assertIn("Backend Engineer", out["detail"])

    def test_level_needed_with_role(self):
        ctx = _ctx()
        out = spot.answer("skill_level_needed", ["python"],
                          [("r1", "Backend Engineer")], [], ctx)
        self.assertIn("L3", out["label"])

    def test_my_level(self):
        ctx = _ctx("employee")
        ctx.my_levels = {"python": 3.0}
        out = spot.answer("skill_my_level", ["python"], [], [], ctx)
        self.assertEqual(out["type"], "open_skill")
        self.assertIn("L3", out["label"])

    def test_compare(self):
        ctx = _ctx()
        out = spot.answer("skill_compare", ["django", "flask"], [], [], ctx)
        self.assertIn("Django", out["label"])
        self.assertIn("Flask", out["label"])

    def test_workforce_tops(self):
        ctx = _ctx()
        strongest = spot.answer("wf_strongest", [], [], [], ctx)
        self.assertIn("Python", strongest["label"])  # avg 3.0 over 2 holders
        weakest = spot.answer("wf_weakest", [], [], [], ctx)
        self.assertIsNotNone(weakest)
        most_held = spot.answer("wf_most_held", [], [], [], ctx)
        self.assertIn("SQL", most_held["label"])  # 3 holders
        biggest = spot.answer("wf_biggest_gap", [], [], [], ctx)
        self.assertIsNotNone(biggest)
        train = spot.answer("wf_train_next", [], [], [], ctx)
        self.assertTrue(train["label"].startswith("Train next:"))
        counts = spot.answer("wf_counts", [], [], [], ctx)
        self.assertIn("3 employees", counts["label"])
        risk = spot.answer("wf_bus_risk", [], [], [], ctx)
        self.assertIsNotNone(risk)

    def test_weakest_top_n(self):
        ctx = _ctx()
        one = spot.answer("wf_weakest", [], [], [], ctx)
        self.assertIn("Weakest link:", one["label"])
        three = spot.answer("wf_weakest", [], [], [], ctx, limit=3)
        self.assertTrue(three["label"].startswith("3 weakest:"))
        # All three ranked skills named across label + detail.
        blob = three["label"] + three["detail"]
        self.assertGreaterEqual(sum(n in blob for n in ("Python", "Django", "SQL", "Flask")), 3)

    def test_strongest_top_n_keeps_single_shape(self):
        ctx = _ctx()
        one = spot.answer("wf_strongest", [], [], [], ctx)
        self.assertTrue(one["label"].startswith("Strongest:"))
        two = spot.answer("wf_strongest", [], [], [], ctx, limit=2)
        self.assertTrue(two["label"].startswith("2 strongest:"))

    def test_personal(self):
        ctx = _ctx("employee")
        ctx.my_levels = {"python": 2.0, "sql": 1.0}
        ctx.my_target_role_id = "r1"
        strongest = spot.answer("my_strongest", [], [], [], ctx)
        self.assertIn("Python", strongest["label"])
        gap = spot.answer("my_gap", [], [("r1", "Backend Engineer")], [], ctx)
        self.assertIn("Django", gap["label"])  # missing entirely = biggest gap
        nxt = spot.answer("learn_next", [], [("r1", "Backend Engineer")], [], ctx)
        self.assertIn("Learn next:", nxt["label"])

    def test_role_answers(self):
        ctx = _ctx()
        reqs = spot.answer("role_requirements", [], [("r1", "Backend Engineer")], [], ctx)
        self.assertIn("2 skills", reqs["label"])
        ready = spot.answer("role_ready_count", [], [("r1", "Backend Engineer")], [], ctx)
        self.assertIn("1/3 ready", ready["label"])  # e1 meets python 3 + django 2

    def test_user_disable_admin(self):
        ctx = _ctx("admin")
        users = [{"full_name": "Abebe Kebede", "email": "abebe@co.com",
                  "user_type": "employee"}]
        out = spot.answer("user_disable", [], [], users, ctx)
        self.assertIn("/admin/users?search=", out["link"])
        self.assertIn("Abebe", out["label"])
        # Never executes: no ban flag, just a deep link.
        self.assertNotIn("banned", out["detail"].lower())

    def test_user_disable_non_admin(self):
        ctx = _ctx("employee")
        out = spot.answer("user_disable", [], [], None, ctx)
        self.assertIn("admin", out["label"].lower())
        self.assertEqual(out["link"], "")

    def test_user_find_no_match(self):
        ctx = _ctx("admin")
        out = spot.answer("user_find", [], [], [], ctx)
        self.assertIn("No matching", out["label"])

    def test_missing_entities_return_none(self):
        ctx = _ctx()
        self.assertIsNone(spot.answer("skill_unlock_count", [], [], [], ctx))
        self.assertIsNone(spot.answer("role_requirements", [], [], [], ctx))
        # Employees get no workforce aggregates: the endpoint serves them an
        # empty bundle (privacy), so global answers stay silent for them.
        emp = _ctx("employee")
        emp.employees = []
        self.assertIsNone(spot.answer("wf_strongest", [], [], [], emp))


class LlmValidationTests(unittest.TestCase):
    def test_allowlisted_link_kept_bad_dropped(self):
        ctx = _ctx()
        good = spot.validate_llm_answer(
            {"answer": {"title": "Train Python", "bullets": [],
                        "link": "/lnd/priority"}}, ctx)
        self.assertEqual(good["link"], "/lnd/priority")
        bad = spot.validate_llm_answer(
            {"answer": {"title": "Hi", "bullets": [],
                        "link": "https://evil.example"}}, ctx)
        self.assertEqual(bad["link"], "")
        unknown_skill = spot.validate_llm_answer(
            {"answer": {"title": "Hi", "bullets": [],
                        "skill_key": "nope"}}, ctx)
        self.assertIsNone(unknown_skill["skill_key"])
        self.assertIsNone(spot.validate_llm_answer({"nope": 1}, ctx))
        self.assertIsNone(spot.validate_llm_answer("text", ctx))

    def test_bullets_must_cite_ledger(self):
        ctx = _ctx()
        ledger = spot.ToolLedger()
        ledger.add(["g1: Python (python) | 1/2 at L3 | 4 missing levels"])
        good = spot._validate_answer_payload(
            {"answer": {"title": "Weakest", "bullets": [
                {"text": "Python: 1/2 at L3", "cites": ["g1"]}]}},
            ctx, ledger=ledger)
        self.assertEqual(good["bullets"], ["Python: 1/2 at L3"])
        self.assertIn("Python: 1/2 at L3", good["detail"])
        # Fabricated id: bullet dropped, answer rejected (none left).
        fake = spot._validate_answer_payload(
            {"answer": {"title": "Weakest", "bullets": [
                {"text": "Python: 1/2 at L3", "cites": ["g9"]}]}},
            ctx, ledger=ledger)
        self.assertIsNone(fake)
        # Unsupported number: dropped, answer rejected.
        unsupported = spot._validate_answer_payload(
            {"answer": {"title": "Weakest", "bullets": [
                {"text": "Python: 9 missing levels", "cites": ["g1"]}]}},
            ctx, ledger=ledger)
        self.assertIsNone(unsupported)

    def test_question_gate(self):
        self.assertTrue(spot.is_question_like("which skill should we train next?"))
        self.assertTrue(spot.is_question_like("tell me about python levels here"))
        self.assertFalse(spot.is_question_like("python"))
        self.assertFalse(spot.is_question_like("py"))


class ToolTests(unittest.TestCase):
    def test_list_skills_and_get_skill(self):
        ctx = _ctx()
        listing = spot.execute_tool("list_skills", {}, ctx)
        self.assertTrue(any(l.startswith("sk") and "python | Python | Eng" in l
                            for l in listing))
        dossier = spot.execute_tool("get_skill", {"skill_id": "python"}, ctx)
        self.assertTrue(any(l.startswith("s2: holders 2") for l in dossier))
        self.assertTrue(any("unlocks 2" in l for l in dossier))
        self.assertTrue(spot.execute_tool("get_skill", {"skill_id": "nope"}, ctx)[0]
                        .startswith("Unknown skill_id"))

    def test_find_gaps_sorts(self):
        ctx = _ctx()
        by_gap = spot.execute_tool("find_gaps", {"sort": "gaps"}, ctx)
        self.assertTrue(by_gap[0].startswith("g1: "))
        by_holders = spot.execute_tool("find_gaps", {"sort": "holders"}, ctx)
        self.assertIn("SQL (sql)", by_holders[0])
        # Employees get an empty bundle (privacy), so aggregates are absent.
        emp_ctx = _ctx("employee")
        emp_ctx.employees = []
        empty = spot.execute_tool("find_gaps", {}, emp_ctx)
        self.assertIn("No workforce data", empty[0])

    def test_roles_and_people(self):
        ctx = _ctx()
        roles = spot.execute_tool("list_roles", {}, ctx)
        self.assertTrue(any("Backend Engineer" in l for l in roles))
        detail = spot.execute_tool("get_role", {"role_id": "r1"}, ctx)
        self.assertTrue(any("Python L3" in l for l in detail))
        self.assertTrue(any("ready 1/3" in l for l in detail))
        self.assertTrue(spot.execute_tool("get_role", {"role_id": "nope"}, ctx)[0]
                        .startswith("Unknown role_id"))
        # Directory search is admin-only.
        ctx_admin = _ctx("admin")
        ctx_admin.users = [{"full_name": "Abebe Kebede",
                            "email": "abebe@co.com", "user_type": "employee"}]
        people = spot.execute_tool("search_people", {"query": "abebe"}, ctx_admin)
        self.assertTrue(any("abebe@co.com" in l for l in people))
        self.assertIn("admin-only", spot.execute_tool(
            "search_people", {"query": "abebe"}, _ctx("lnd"))[0])

    def test_get_me_and_brief(self):
        ctx = _ctx("employee")
        ctx.my_levels = {"python": 2.0}
        mine = spot.execute_tool("get_me", {}, ctx)
        self.assertTrue(any("Python (python) L2" in l for l in mine))
        brief = spot.workspace_brief(ctx)
        self.assertIn("4 skills", brief)
        self.assertIn("recorded skill level", brief)
        # Employee viewer with an emptied bundle (endpoint privacy model):
        # the brief hides aggregates so the model never promises them.
        ctx.employees = []
        self.assertIn("not available", spot.workspace_brief(ctx))

    def test_unknown_tool_is_safe(self):
        out = spot.execute_tool("delete_everything", {}, _ctx())
        self.assertIn("Unknown tool", out[0])

    def test_ledger_citations(self):
        ledger = spot.ToolLedger()
        ledger.add(["s1: python dossier line", "g1: weakest line"])
        self.assertEqual(len(ledger.cited_lines(["s1"])), 1)
        self.assertEqual(len(ledger.cited_lines(["g1"])), 1)
        self.assertEqual(ledger.cited_lines(["zz"]), [])
        self.assertEqual(ledger.cited_lines([]), [])


class ToolLoopAsyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_roundtrip(self):
        from unittest.mock import AsyncMock
        from skill_gap_system.shared.llm.base import LLMResponse
        import json

        ctx = _ctx()
        llm = SimpleNamespace(
            complete=AsyncMock(side_effect=[
                LLMResponse(text=json.dumps({"tool": "get_skill",
                                             "args": {"skill_id": "python"}}),
                            provider="t", model="t", usage={}, raw={}),
                LLMResponse(text=json.dumps({"answer": {
                    "title": "Python unlocks 2 skills",
                    "bullets": [{"text": "holders 2, 1 at L3",
                                 "cites": ["s2"]}],
                    "link": None, "skill_key": "python",
                    "role_id": None}}),
                    provider="t", model="t", usage={}, raw={}),
            ]),
        )
        out = await spot.run_tool_loop(llm, ctx, "how strong is python here")
        self.assertIsNotNone(out)
        self.assertEqual(out["type"], "answer")
        self.assertIn("holders 2", out["bullets"][0])

    async def test_gives_up_after_budget(self):
        from unittest.mock import AsyncMock
        from skill_gap_system.shared.llm.base import LLMResponse
        import json

        tool_call = json.dumps({"tool": "list_skills", "args": {}})
        llm = SimpleNamespace(complete=AsyncMock(return_value=LLMResponse(
            text=tool_call, provider="t", model="t", usage={}, raw={})))
        out = await spot.run_tool_loop(llm, _ctx(), "anything")
        self.assertIsNone(out)
        self.assertEqual(llm.complete.await_count, spot.TOOL_BUDGET + 1)

    async def test_every_tool_spec_reaches_the_system_prompt(self):
        """The catalog must be substituted, not just built.

        __TOOLS__ went unsubstituted for a while, so the model only ever saw
        the two tool names spelled out in the rules and guessed the argument
        shape of the other five - each guess burning a budget turn.
        """
        from unittest.mock import AsyncMock
        from skill_gap_system.shared.llm.base import LLMResponse
        import json

        llm = SimpleNamespace(complete=AsyncMock(return_value=LLMResponse(
            text=json.dumps({"answer": {"title": "idk", "bullets": [],
                                        "link": None, "skill_key": None,
                                        "role_id": None}}),
            provider="t", model="t", usage={}, raw={})))
        await spot.run_tool_loop(llm, _ctx(), "anything")

        system_prompt = llm.complete.call_args.kwargs["messages"][0].content
        for name, description in spot.TOOL_SPECS.items():
            self.assertIn(name, system_prompt)
            self.assertIn(description[:40], system_prompt)
        self.assertNotIn("__TOOLS__", system_prompt)
        self.assertNotIn("__BUDGET__", system_prompt)


if __name__ == "__main__":
    unittest.main()


class _Chain:
    def __init__(self, rows):
        self._rows = list(rows)
        self._filters = []

    def select(self, *a, **k):
        return self

    def eq(self, key, value):
        self._filters.append((key, value))
        return self

    def limit(self, *a, **k):
        return self

    def order(self, *a, **k):
        return self

    def range(self, *a, **k):
        return self

    def execute(self):
        rows = self._rows
        for key, value in self._filters:
            rows = [r for r in rows if r.get(key) == value]
        return SimpleNamespace(data=list(rows))


class _FakeSupabase:
    def __init__(self, tables):
        self._tables = tables

    def table(self, name):
        return _Chain(self._tables.get(name, []))


def _bundle_tables(user_type="lnd"):
    skill_ids = {"python": "s1", "django": "s2", "flask": "s3", "sql": "s4"}
    return {
        "employees": [
            {"id": "u", "user_type": user_type, "full_name": "Viewer",
             "email": "v@co.com", "target_role_id": "r1"},
            {"id": "e1", "user_type": "employee", "full_name": "Asha",
             "email": "a@co.com", "target_role_id": None},
            {"id": "e2", "user_type": "employee", "full_name": "Abebe Kebede",
             "email": "abebe@co.com", "target_role_id": None},
        ],
        "skills": [{"id": sid, "skill_key": key} for key, sid in skill_ids.items()],
        "employee_skills": [
            {"employee_id": "e1", "skill_id": "s1", "level": 4.0, "source": "resume"},
            {"employee_id": "e1", "skill_id": "s2", "level": 3.0, "source": "resume"},
            {"employee_id": "e2", "skill_id": "s1", "level": 2.0, "source": "resume"},
        ],
        "roles": [{"id": "r1", "name": "Backend Engineer"}],
        "role_requirements": [
            {"role_id": "r1", "skill_id": "s1", "required_level": 3},
            {"role_id": "r1", "skill_id": "s2", "required_level": 2},
        ],
        "role_alternative_groups": [],
        "role_alternative_options": [],
        "role_alternative_option_skills": [],
    }


def _graph4():
    return SkillGraphContext.from_records(
        [
            {"key": "python", "label": "Python", "category": "Eng"},
            {"key": "django", "label": "Django", "category": "Eng"},
            {"key": "flask", "label": "Flask", "category": "Eng"},
            {"key": "sql", "label": "SQL", "category": "Data"},
        ],
        [
            {"source": "python", "target": "django", "kind": "requires"},
            {"source": "python", "target": "flask", "kind": "requires"},
        ],
    )


def _stage1(intent="none", intent_conf=0.9):
    return {
        "scope": {"choice": "in_scope", "probabilities": {}, "confidence": 0.9},
        "area": {"choice": "Eng", "probabilities": {"Eng": 0.7}, "confidence": 0.7},
        "action": {"choice": "none", "probabilities": {}, "confidence": 0.9},
        "intent": {"choice": intent, "probabilities": {intent: intent_conf},
                   "confidence": intent_conf},
    }


def _stage2none():
    return {}


def _fake_llm(text):
    from unittest.mock import AsyncMock
    from skill_gap_system.shared.llm.base import LLMResponse
    return SimpleNamespace(
        complete=AsyncMock(return_value=LLMResponse(
            text=text, provider="t", model="t", usage={}, raw={})),
        registry=None)


def _LLMResponse(text):
    from skill_gap_system.shared.llm.base import LLMResponse
    return LLMResponse(text=text, provider="t", model="t", usage={}, raw={})


class EndpointTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from skill_gap_system import supabase_store as store
        store._ANALYTICS_BUNDLE.clear()

    async def test_jev_understands_unlock_question(self):
        # Understanding belongs to the model: no keyword rules exist, Jev
        # classifies and code computes from the graph.
        from unittest.mock import AsyncMock, patch
        from skill_gap_system.api.routers.analysis import (
            IntendRequest, intend_endpoint)
        from skill_gap_system.shared import jev

        with patch.object(jev, "is_configured", return_value=True), patch.object(
                jev, "system_one",
                new=AsyncMock(side_effect=[_stage1("skill_unlock_count", 0.88),
                                           _stage2none()])) as sys_one:
            out = await intend_endpoint(
                IntendRequest(text="how many skills will python unlock"),
                _graph4(), "u", _FakeSupabase(_bundle_tables()))
        self.assertEqual(sys_one.await_count, 2)
        self.assertEqual(out.method, "jev")
        self.assertEqual(out.action.type, "answer")
        self.assertIn("unlocks 2", out.action.label)
        self.assertEqual(out.action.link, "/lnd/leverage")
        self.assertEqual(out.skills[0].skill_key, "python")

    async def test_jev_understands_typo(self):
        # "unlok"/"pythn": model intent + fuzzy entities, no rules involved.
        from unittest.mock import AsyncMock, patch
        from skill_gap_system.api.routers.analysis import (
            IntendRequest, intend_endpoint)
        from skill_gap_system.shared import jev

        with patch.object(jev, "is_configured", return_value=True), patch.object(
                jev, "system_one",
                new=AsyncMock(side_effect=[_stage1("skill_unlock_count", 0.8),
                                           _stage2none()])):
            out = await intend_endpoint(
                IntendRequest(text="how many skills will pythn unlok"),
                _graph4(), "u", _FakeSupabase(_bundle_tables()))
        self.assertEqual(out.method, "jev")
        self.assertIn("unlocks 2", out.action.label)

    async def test_disable_user_deep_link(self):
        from unittest.mock import AsyncMock, patch
        from skill_gap_system.api.routers.analysis import (
            IntendRequest, intend_endpoint)
        from skill_gap_system.shared import jev

        with patch.object(jev, "is_configured", return_value=True), patch.object(
                jev, "system_one",
                new=AsyncMock(side_effect=[_stage1("user_disable", 0.9),
                                           _stage2none()])):
            out = await intend_endpoint(
                IntendRequest(text="disable user abebe"),
                _graph4(), "u", _FakeSupabase(_bundle_tables("admin")))
        self.assertEqual(out.action.type, "answer")
        self.assertIn("Abebe", out.action.label)
        self.assertTrue(out.action.link.startswith("/admin/users?search="))

    async def test_train_next_recommends(self):
        from unittest.mock import AsyncMock, patch
        from skill_gap_system.api.routers.analysis import (
            IntendRequest, intend_endpoint)
        from skill_gap_system.shared import jev

        with patch.object(jev, "is_configured", return_value=True), patch.object(
                jev, "system_one",
                new=AsyncMock(side_effect=[_stage1("wf_train_next", 0.85),
                                           _stage2none()])):
            out = await intend_endpoint(
                IntendRequest(text="which skill should we train next"),
                _graph4(), "u", _FakeSupabase(_bundle_tables()))
        self.assertEqual(out.method, "jev")
        self.assertTrue(out.action.label.startswith("Train next:"))

    async def test_three_weakest_lists_three(self):
        # "what are our 3 weakest skills": the count flows into the answer.
        from unittest.mock import AsyncMock, patch
        from skill_gap_system.api.routers.analysis import (
            IntendRequest, intend_endpoint)
        from skill_gap_system.shared import jev

        with patch.object(jev, "is_configured", return_value=True), patch.object(
                jev, "system_one",
                new=AsyncMock(side_effect=[_stage1("wf_weakest", 0.85),
                                           _stage2none()])):
            out = await intend_endpoint(
                IntendRequest(text="what are our 3 weakest skills"),
                _graph4(), "u", _FakeSupabase(_bundle_tables()))
        self.assertEqual(out.method, "jev")
        # Fixture has 2 demanded skills: honest "2 weakest", both named.
        self.assertTrue(out.action.label.startswith("2 weakest:"))
        blob = out.action.label + out.action.detail
        self.assertIn("Python", blob)
        self.assertIn("Django", blob)

    async def test_jev_intent_dispatches(self):
        from unittest.mock import AsyncMock, patch
        from skill_gap_system.api.routers.analysis import (
            IntendRequest, intend_endpoint)
        from skill_gap_system.shared import jev

        stage1 = {
            "scope": {"choice": "in_scope", "probabilities": {}, "confidence": 0.9},
            "area": {"choice": "Eng", "probabilities": {"Eng": 0.8}, "confidence": 0.8},
            "action": {"choice": "none", "probabilities": {}, "confidence": 0.9},
            "intent": {"choice": "skill_holders",
                       "probabilities": {"skill_holders": 0.8}, "confidence": 0.8},
        }
        stage2 = {"skill": {"choice": "python",
                            "probabilities": {"python": 0.85, "none": 0.05},
                            "confidence": 0.8}}
        with patch.object(jev, "is_configured", return_value=True), patch.object(
                jev, "system_one", new=AsyncMock(side_effect=[stage1, stage2])):
            out = await intend_endpoint(
                IntendRequest(text="who is our python expert"),
                _graph4(), "u", _FakeSupabase(_bundle_tables()))
        self.assertEqual(out.method, "jev")
        self.assertIsNotNone(out.action)
        self.assertIn("hold", out.action.label)

    async def test_novel_paraphrase_reaches_model_brain(self):
        # No anchor phrase a rule could match ("bleeding skills"): the
        # model still classifies, code still computes.
        from unittest.mock import AsyncMock, patch
        from skill_gap_system.api.routers.analysis import (
            IntendRequest, intend_endpoint)
        from skill_gap_system.shared import jev

        stage1 = {
            "scope": {"choice": "in_scope", "probabilities": {}, "confidence": 0.9},
            "area": {"choice": "Eng", "probabilities": {"Eng": 0.7}, "confidence": 0.7},
            "action": {"choice": "none", "probabilities": {}, "confidence": 0.9},
            "intent": {"choice": "wf_weakest",
                       "probabilities": {"wf_weakest": 0.75}, "confidence": 0.75},
        }
        with patch.object(jev, "is_configured", return_value=True), patch.object(
                jev, "system_one", new=AsyncMock(return_value=stage1)):
            out = await intend_endpoint(
                IntendRequest(text="where are we bleeding skills"),
                _graph4(), "u", _FakeSupabase(_bundle_tables()))
        self.assertEqual(out.method, "jev")
        self.assertIsNotNone(out.action)
        self.assertIn("Weakest link", out.action.label)

    async def test_llm_tool_loop_answers_novel_query(self):
        # Jev off, LLM on: the model lists skills, pulls a dossier, then
        # answers with citation-backed bullets.
        from unittest.mock import AsyncMock, patch
        from skill_gap_system.api.routers.analysis import (
            IntendRequest, intend_endpoint)
        from skill_gap_system.shared import jev
        import json

        llm = _fake_llm("")
        llm.complete = AsyncMock(side_effect=[
            _LLMResponse(json.dumps({"tool": "list_skills", "args": {}})),
            _LLMResponse(json.dumps({"tool": "get_skill",
                                     "args": {"skill_id": "python"}})),
            _LLMResponse(json.dumps({"answer": {
                "title": "Python unlocks 2 skills",
                "bullets": [{"text": "Unlocks Django and Flask",
                             "cites": ["s3"]},
                            {"text": "Demanded by 1 role",
                             "cites": ["s2"]}],
                "link": "/lnd/leverage", "skill_key": "python",
                "role_id": None}})),
        ])
        with patch.object(jev, "is_configured", return_value=False):
            out = await intend_endpoint(
                IntendRequest(text="how many skills will python unlock"),
                _graph4(), "u", _FakeSupabase(_bundle_tables()), llm)
        self.assertEqual(llm.complete.await_count, 3)
        self.assertEqual(out.method, "llm")
        self.assertIn("unlocks 2", out.action.label)
        self.assertEqual(out.action.skill_key, "python")
        self.assertIn("Unlocks Django and Flask", out.action.detail)

    async def test_llm_loop_drops_fabricated_citations(self):
        # Invented ids, invented numbers, off-allowlist links, unknown
        # skill keys: all scrubbed; no valid bullets -> no answer at all.
        from unittest.mock import AsyncMock, patch
        from skill_gap_system.api.routers.analysis import (
            IntendRequest, intend_endpoint)
        from skill_gap_system.shared import jev
        import json

        llm = _fake_llm("")
        llm.complete = AsyncMock(side_effect=[
            _LLMResponse(json.dumps({"tool": "get_skill",
                                     "args": {"skill_id": "python"}})),
            _LLMResponse(json.dumps({"answer": {
                "title": "Blorpt unlocks 9 skills",
                "bullets": [{"text": "Unlocks 9 things", "cites": ["s99"]}],
                "link": "https://evil.example", "skill_key": "blorpt",
                "role_id": "r-nope"}})),
        ])
        with patch.object(jev, "is_configured", return_value=False):
            out = await intend_endpoint(
                IntendRequest(text="tell me about blorpt"),
                _graph4(), "u", _FakeSupabase(_bundle_tables()), llm)
        # The fabricated bullet was dropped, leaving no valid answer: the
        # endpoint degrades to heuristic search instead of trusting prose.
        self.assertEqual(out.method, "heuristic")
        self.assertIsNone(out.action)

    async def test_llm_loop_answers_when_jev_yields_nothing(self):
        # Jev on but empty-handed: the tool loop still composes an answer.
        from unittest.mock import AsyncMock, patch
        from skill_gap_system.api.routers.analysis import (
            IntendRequest, intend_endpoint)
        from skill_gap_system.shared import jev
        import json

        llm = _fake_llm("")
        llm.complete = AsyncMock(side_effect=[
            _LLMResponse(json.dumps({"tool": "find_gaps",
                                     "args": {"sort": "weakest"}})),
            _LLMResponse(json.dumps({"answer": {
                "title": "Data story needs Python coverage",
                "bullets": [{"text": "Python: 1/2 at L3",
                             "cites": ["g1"]}],
                "link": "/lnd/risk", "skill_key": "python",
                "role_id": None}})),
        ])
        with patch.object(jev, "is_configured", return_value=True), patch.object(
                jev, "system_one",
                new=AsyncMock(side_effect=[_stage1("none", 0.9), _stage2none()])):
            out = await intend_endpoint(
                IntendRequest(text="is our data story healthy"),
                _graph4(), "u", _FakeSupabase(_bundle_tables()), llm)
        self.assertEqual(out.method, "llm")
        self.assertIn("Python", out.action.label)
        self.assertIn("1/2", out.action.detail)

    async def test_llm_router_skipped_for_single_token(self):
        # "python" is pure search: no model call, heuristic hits only.
        from unittest.mock import AsyncMock, patch
        from skill_gap_system.api.routers.analysis import (
            IntendRequest, intend_endpoint)
        from skill_gap_system.shared import jev

        llm = _fake_llm('{"intent": "none", "confidence": 1.0}')
        llm.complete = AsyncMock(side_effect=AssertionError("no LLM call"))
        with patch.object(jev, "is_configured", return_value=False):
            out = await intend_endpoint(
                IntendRequest(text="python"),
                _graph4(), "u", _FakeSupabase(_bundle_tables("employee")), llm)
        self.assertEqual(out.method, "heuristic")
        self.assertEqual(out.skills[0].skill_key, "python")

    async def test_heuristic_typo_finds_skill_offline(self):
        # No Jev configured: the typo-tolerant heuristic still resolves.
        from unittest.mock import patch
        from skill_gap_system.api.routers.analysis import (
            IntendRequest, intend_endpoint)
        from skill_gap_system.shared import jev

        with patch.object(jev, "is_configured", return_value=False):
            out = await intend_endpoint(
                IntendRequest(text="pythn"),
                _graph4(), "u", _FakeSupabase(_bundle_tables("employee")))
        self.assertEqual(out.method, "heuristic")
        self.assertEqual(out.skills[0].skill_key, "python")

    async def test_learn_next_personal(self):
        from unittest.mock import AsyncMock, patch
        from skill_gap_system.api.routers.analysis import (
            IntendRequest, intend_endpoint)
        from skill_gap_system.shared import jev

        tables = _bundle_tables("employee")
        tables["employee_skills"].append(
            {"employee_id": "u", "skill_id": "s1", "level": 2.0, "source": "resume"})
        with patch.object(jev, "is_configured", return_value=True), patch.object(
                jev, "system_one",
                new=AsyncMock(side_effect=[_stage1("learn_next", 0.85),
                                           _stage2none()])):
            out = await intend_endpoint(
                IntendRequest(text="what should i learn next"),
                _graph4(), "u", _FakeSupabase(tables))
        self.assertEqual(out.method, "jev")
        self.assertEqual(out.action.type, "view_plan")
        self.assertIn("Python", out.action.label)  # smallest gap (+1) first
