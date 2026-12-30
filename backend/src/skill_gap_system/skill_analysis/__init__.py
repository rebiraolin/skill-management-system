"""Skill & gap analysis: interprets parsed documents and produces gap reports.

Pipeline order is fixed: parser -> normalizer -> leveler -> gap_analyzer
(see models.py for the contracts between stages).

    ParsedResume / ParsedJob  (free-text skill labels + evidence)
        │
        ▼
normalizer.SkillNormalizer   FULL LLM: maps labels onto the current skill
                             graph; unmappable labels -> reported as unmatched
        │
        ├─ employee_leveler.assess_employee_skills      (LLM grades 0-5)
        └─ job_requirement_leveler.resolve_job_requirements  (LLM grades 1-5)
                        │
                        ▼
              gap_analyzer.analyze_skill_gap()
              (deterministic on purpose - no LLM)
                        │
                        ▼
                SkillGapReport

Every LLM call goes through shared.llm.json_task, which re-prompts with
corrective feedback when output fails validation.

Change drivers that should stay inside THIS module only: the skill-graph
mapping behavior, the level scale definitions, and gap scoring rules.
"""

