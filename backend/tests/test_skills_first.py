import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
from skill_gap_system.shared.llm.base import Message, LLMResponse
from skill_gap_system.shared.llm.json_task import complete_validated_json
from skill_gap_system.shared.llm.registry import Task
from skill_gap_system.skill_analysis.employee_leveler import _build_leveler, assess_employee_skills
from skill_gap_system.skill_analysis.skill_graph import SkillGraphContext
from skill_gap_system.parsing.models import ParsedResume, ExtractedSkill

class SkillsFirstTests(unittest.IsolatedAsyncioTestCase):
    def test_list_and_unique_label_are_normalized_but_evidence_is_not_verbatim_checked(self):
        graph=SkillGraphContext.from_records([{"key":"python","label":"Python"}],[])
        build=_build_leveler(graph,"resume",["python"],"Python")
        self.assertEqual(build([{"skill_key":"Python","familiarity":["Python"]}])[0].level,1)
        self.assertEqual(build([{"skill_key":"Python","familiarity":["invented"]}])[0].level,1)
        # Duplicate keys collapse to the strongest claim instead of raising.
        merged=build([{"skill_key":"Python"},{"skill_key":"python"}])
        self.assertEqual(len(merged),1)
        # Zero-coverage batches return [] (caller falls back) instead of
        # raising into a 3-attempt LLMFormatError -> 500.
        self.assertEqual(build([]),[])
        self.assertEqual(build([{"skill_key":"unknown"}]),[])

    def test_label_echo_and_punctuation_are_recovered(self):
        # The exact production failure: the model echoes "(label: ...)" text
        # or a punctuation variant instead of the canonical key.
        graph=SkillGraphContext.from_records([
            {"key":"business-reporting","label":"Business Reporting"},
            {"key":"pandas-numpy","label":"Pandas & NumPy"},
            {"key":"tableau","label":"Tableau"},
        ],[])
        batch=["business-reporting","pandas-numpy","tableau"]
        label_by_key={
            "business-reporting":["Business Reporting"],
            "pandas-numpy":["pandas"],
            "tableau":["Dashboarding"],
        }
        build=_build_leveler(graph,"resume",batch,"resume text",label_by_key=label_by_key)
        out=build({"assessed":[
            {"skill_key":"Business Reporting","familiarity":["built reports"]},
            {"skill_key":"pandas","familiarity":["used pandas"]},
            {"skill_key":"Dashboarding","familiarity":["built dashboards"]},
        ]})
        self.assertEqual(sorted(a.skill for a in out),batch)
        # Punctuation-insensitive: "Business-Reporting" still resolves.
        out2=build({"assessed":[{"skill_key":"Business-Reporting","familiarity":["x"]}]})
        self.assertEqual(out2[0].skill,"business-reporting")

    async def test_invalid_json_moves_to_another_model(self):
        registry=SimpleNamespace(candidates_for_task=lambda task:[
            SimpleNamespace(provider_name="a",model_id="one"),
            SimpleNamespace(provider_name="b",model_id="two")])
        client=SimpleNamespace(registry=registry,complete=AsyncMock(side_effect=[
            LLMResponse(text="invalid",provider="a",model="one",usage={},raw={}),
            LLMResponse(text='{"ok":true}',provider="b",model="two",usage={},raw={})]))
        result=await complete_validated_json(client,task=Task.EMPLOYEE_SKILL_LEVELING,
            messages=[Message(role="user",content="test")],build=lambda data:data)
        self.assertTrue(result["ok"])
        self.assertEqual(client.complete.call_args.kwargs["excluded_models"],{("a","one")})

    async def test_assessment_batches_keep_complete_coverage(self):
        keys=["a","b","c","d"]
        graph=SkillGraphContext.from_records([{"key":k,"label":k} for k in keys],[])
        normalizer=SimpleNamespace(skill_graph=graph,normalize_labels=AsyncMock(return_value=SimpleNamespace(
            matched={k:k for k in keys},unmatched=[])))
        def response(batch):
            return LLMResponse(text=json.dumps({"assessed":[{"skill_key":k,"familiarity":[k]} for k in batch]}),
                provider="test",model="test",usage={},raw={})
        client=SimpleNamespace(complete=AsyncMock(side_effect=[response(keys[:3]),response(keys[3:])]))
        parsed=ParsedResume(employee_id="test",raw_text="a b c d",skills=[ExtractedSkill(label=k) for k in keys])
        result=await assess_employee_skills(parsed,normalizer,client)
        self.assertEqual([a.skill for a in result.assessments],keys)
        self.assertEqual(client.complete.await_count,2)
        self.assertNotIn("- d (label:",client.complete.call_args_list[0].kwargs["messages"][1].content)
