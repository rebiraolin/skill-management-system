import unittest
from skill_gap_system.skill_analysis.lnd_analytics import EmployeeSnapshot, compute_lnd_report, _selected_requirements
from skill_gap_system.skill_analysis.learning_paths import RoleView
from skill_gap_system.skill_analysis.skill_graph import SkillGraphContext
from skill_gap_system.supabase_store import load_workforce_snapshots
from test_supabase_graph_loader import RecordingClient

class LndScopeTests(unittest.TestCase):
    def test_target_scope_and_totals(self):
        graph=SkillGraphContext.from_records([{"key":k,"label":k} for k in ["a","b","c"]],[])
        role=RoleView("r","Role",{"a":3},{"stack":[("B",{"b":2}),("C",{"c":2})]})
        employees=[EmployeeSnapshot("one","One",{"a":2,"b":2},target_role_id="r"),
                   EmployeeSnapshot("two","Two",{"a":3,"b":2},target_role_id="r"),
                   EmployeeSnapshot("blank","Blank",{},target_role_id="r"),
                   EmployeeSnapshot("other","Other",{"c":1})]
        report=compute_lnd_report(graph,employees,[role])
        self.assertEqual(report.overview.employee_count,4)
        self.assertEqual(report.overview.employees_without_skills,1)
        self.assertEqual(report.role_pipeline[0].total,3)
        self.assertEqual(report.role_pipeline[0].ready,1)
        self.assertEqual(report.overview.total_training_demand,1)
        self.assertEqual([(r.skill,r.gap_points) for r in report.gap_demand],[("a",1)])
        self.assertEqual(report.overview.total_training_demand,sum(r.gap_points for r in report.gap_demand))
        self.assertEqual(report.training_priority[0].short_count,1)
        self.assertEqual(report.internal_mobility[0].count,2)
    def test_duplicate_requirement_merged(self):
        role=RoleView("r","R",{"a":2},{"g":[("A",{"a":3})]})
        self.assertEqual(_selected_requirements({},role),{"a":3})
    def test_option_order_independent(self):
        options=[("B",{"b":2}),("A",{"a":2})]
        one=RoleView("r","R",{},{"g":options})
        two=RoleView("r","R",{},{"g":list(reversed(options))})
        self.assertEqual(_selected_requirements({},one),_selected_requirements({},two))
    def test_non_employee_accounts_excluded(self):
        client=RecordingClient({"employees":[{"id":"e","user_type":"employee"},{"id":"a","user_type":"admin"},{"id":"l","user_type":"lnd"}],"skills":[],"employee_skills":[]})
        self.assertEqual([e.employee_id for e in load_workforce_snapshots(client)],["e"])
    def test_inactive_target_not_ready(self):
        graph=SkillGraphContext.from_records([{"key":"a","label":"A"}],[])
        report=compute_lnd_report(graph,[EmployeeSnapshot("e","E",{"a":1},target_role_id="inactive")],[])
        self.assertEqual(report.internal_mobility,[])
        self.assertEqual(report.gap_demand,[])
