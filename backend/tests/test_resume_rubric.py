import unittest
from types import SimpleNamespace
from skill_gap_system.skill_analysis.resume_rubric import RUBRIC_VERSION, SkillEvidence, score_evidence, assessment_fingerprint
from skill_gap_system.skill_analysis.employee_leveler import _build_leveler
from skill_gap_system.skill_analysis.skill_graph import SkillGraphContext
from skill_gap_system.supabase_store import persist_resume_assessments
from test_supabase_graph_loader import RecordingClient

A = "Independently built a Python API. Diagnosed memory failures, chose batching, eliminated outages."
B = "Owned a Python importer. Solved malformed inputs through schema validation, restored daily imports."
TEXT = "Python. " + A + " " + B + " Created Python standards adopted by three teams."
def example(second=False):
    return dict(context=B if second else A,
        practical=["Python importer" if second else "built a Python API"],
        independent=["Owned a Python importer" if second else "Independently built"],
        challenge=["malformed inputs" if second else "memory failures"],
        approach=["schema validation" if second else "chose batching"],
        outcome=["restored daily imports" if second else "eliminated outages"])
def score(**kw):
    return score_evidence(SkillEvidence(skill_key="python", **kw), TEXT)[0]

class RubricTests(unittest.TestCase):
    def test_all_levels(self):
        self.assertEqual(score(),0)
        self.assertEqual(score(familiarity=["Python"]),1)
        self.assertEqual(score(examples=[dict(context=A,practical=["built a Python API"])]),2)
        self.assertEqual(score(examples=[dict(context=A,practical=["built a Python API"],independent=["Independently built"])]),3)
        self.assertEqual(score(examples=[example()]),4)
        self.assertEqual(score(examples=[example(),example(True)],influence=["Python standards adopted by three teams"]),5)
    def test_advanced_requires_each_condition(self):
        for field in ["challenge","approach","outcome"]:
            e=example(); e[field]=[]
            self.assertEqual(score(examples=[e]),3)
        e=example(); e["independent"]=[]
        self.assertEqual(score(examples=[e]),2)
    def test_duplicate_and_overlapping_examples(self):
        for e in [example(),dict(example(),context=TEXT)]:
            self.assertEqual(score(examples=[example(),e],influence=["Python standards adopted by three teams"]),4)
    def test_expert_requires_influence(self):
        self.assertEqual(score(examples=[example(),example(True)]),4)
    def test_fabrication_is_not_verbatim_checked(self):
        self.assertEqual(score(familiarity=["Ten years of Python"]),1)
    def test_evidence_is_accepted_across_examples(self):
        self.assertEqual(score(examples=[dict(example(),outcome=["restored daily imports"])]),4)
    def test_repeated_scoring_is_stable(self):
        for _ in range(10):
            self.assertEqual(score(examples=[example(True),example()],influence=["Python standards adopted by three teams"]),5)
    def test_no_ai_level_accepted(self):
        with self.assertRaises(ValueError): SkillEvidence(skill_key="python",level=5)
    def test_unusable_coverage_rejected_and_audit(self):
        graph=SkillGraphContext.from_records([{"key":"python","label":"Python"}],[])
        build=_build_leveler(graph,"resume",["python"],TEXT)
        # Zero-coverage batches no longer raise (that caused the 500 loop);
        # they return [] so the caller can apply the deterministic fallback.
        for rows in [[],[{"skill_key":"unknown"}]]:
            self.assertEqual(build({"assessed":rows}),[])
        merged=build({"assessed":[{"skill_key":"python","familiarity":["Python"]},
                                  {"skill_key":"python","familiarity":["Python","more"]} ]})
        self.assertEqual(len(merged),1)
        result=build({"assessed":[{"skill_key":"python","familiarity":["Python"]}]})[0]
        self.assertEqual(result.level,1)
        self.assertEqual(result.rubric_version,RUBRIC_VERSION)
        self.assertTrue(result.rubric_evidence)
    def test_fingerprint_invalidates_on_changes(self):
        f=assessment_fingerprint("Python API","python","v1")
        self.assertEqual(f,assessment_fingerprint("Python  API","python","v1"))
        for args in [("changed","python","v1"),("Python API","sql","v1"),("Python API","python","v2")]:
            self.assertNotEqual(f,assessment_fingerprint(*args))
    def test_manual_level_protected(self):
        client=RecordingClient({"skills":[{"id":"p","skill_key":"python"},{"id":"s","skill_key":"sql"}],
            "employee_skills":[{"employee_id":"emp","skill_id":"p","source":"self_assessed"}]})
        result=persist_resume_assessments(client,"emp",[SimpleNamespace(skill="python",level=1),SimpleNamespace(skill="sql",level=2)])
        self.assertEqual(result,{"sql":2})
        self.assertEqual([row["skill_id"] for row in client.operations[0]["payload"]],["s"])


class UploadReuseTests(unittest.IsolatedAsyncioTestCase):
    async def test_repeat_upload_reuses_employee_scoped_assessment(self):
        from unittest.mock import AsyncMock, patch
        from skill_gap_system.api.routers.analysis import trigger_resume_parse, TriggerParseRequest
        from skill_gap_system.parsing.models import ParsedResume
        from skill_gap_system.skill_analysis.models import EmployeeSkillAssessment
        from skill_gap_system.skill_analysis.employee_leveler import EmployeeAssessmentOutcome
        graph=SkillGraphContext.from_records([{"key":"python","label":"Python"}],[])
        updates=[]
        events=[]
        cached=[]
        class Query:
            def __init__(self,table): self.table=table; self.filters={}; self.payload=None
            def select(self,*args): return self
            def eq(self,key,value): self.filters[key]=value; return self
            def in_(self,key,values): self.filters[key]=list(values); return self
            def order(self,*args,**kw): return self
            def limit(self,*args): return self
            def update(self,payload): self.payload=payload; return self
            def execute(self):
                if self.payload is not None:
                    updates.append(self.payload)
                    if self.payload.get("status")=="completed": cached[:]=[{"raw_response":self.payload["raw_response"]}]
                    # The conditional claim update must match a row or the
                    # endpoint answers 409 instead of parsing.
                    return SimpleNamespace(data=[{"id":"job"}])
                if self.table=="documents":
                    return SimpleNamespace(data=[dict(id="doc",uploaded_by="emp",file_name="resume.txt",file_type="resume",storage_path="emp/resume.txt")])
                if "raw_response->>assessment_fingerprint" in self.filters:
                    assert self.filters["parsed_employee_id"]=="emp"
                    assert self.filters["status"]=="completed"
                    assert self.filters["parse_type"]=="resume"
                    return SimpleNamespace(data=cached)
                return SimpleNamespace(data=[dict(id="job",document_id="doc",parse_type="resume",status="pending")])
        client=SimpleNamespace(table=lambda name: Query(name),storage=SimpleNamespace(from_=lambda name:SimpleNamespace(download=lambda path:b"Python")))
        parsed=ParsedResume(employee_id="emp",raw_text="Python")
        outcome=EmployeeAssessmentOutcome(assessments=[EmployeeSkillAssessment(skill="python",level=1,source="resume",rubric_version="resume-rubric-v1")],matched_map={"Python":"python"})
        with patch("skill_gap_system.api.routers.analysis.parsing.extract_text",return_value="Python"), \
             patch("skill_gap_system.api.routers.analysis.parsing.persist_resume_profile",return_value={}), \
             patch("skill_gap_system.api.routers.analysis.parsing.persist_resume_assessments",side_effect=lambda *a: (events.append("skills_saved") or {"python":1})), \
             patch("skill_gap_system.parsing.resume_parser.parse_resume_skills",new=AsyncMock(return_value=parsed)) as extract_skills, \
             patch("skill_gap_system.parsing.resume_parser.parse_resume_text",new=AsyncMock(side_effect=lambda *a,**k: (events.append("profile_attempt") or (_ for _ in ()).throw(RuntimeError("quota"))))), \
             patch("skill_gap_system.parsing.pii_scrubber.scrub_pii",new=AsyncMock(return_value=SimpleNamespace(redacted_text="Python",regex_findings={},llm_found_categories=[]))), \
             patch("skill_gap_system.skill_analysis.employee_leveler.assess_employee_skills",new=AsyncMock(return_value=outcome)) as assess:
            request=TriggerParseRequest(document_id="doc",llm_parse_job_id="job")
            first=await trigger_resume_parse(request,graph,object(),"emp",client)
            second=await trigger_resume_parse(request,graph,object(),"emp",client)
        self.assertEqual(events, ["skills_saved", "profile_attempt", "skills_saved", "profile_attempt"])
        self.assertEqual(extract_skills.await_count,1)
        self.assertEqual(first.status,"completed")
        self.assertIn("Skills saved",first.profile_warning)
        self.assertEqual(assess.await_count,1)
        self.assertEqual(first.skill_levels,second.skill_levels)
        self.assertTrue(cached[0]["raw_response"]["assessment_reused"])
