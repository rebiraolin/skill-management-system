"""Suite-wide defaults: the LLM-path tests must behave identically no matter
what the developer has in backend/.env.

`skill_gap_system.config` calls `load_dotenv(override=False)` at import, so
a real `.env` containing `JEV_ONLY=true` would otherwise flip
`assess_employee_skills` / `parse_resume_*` / `resolve_job_requirements`
onto the Jev branch mid-suite (and even attempt live Jev calls with the
developer's key). Setting the default here first wins over `.env`, and
`tests/test_jev_only.py` still opts into `JEV_ONLY=true` per test via
`patch.dict`, so both modes stay covered.
"""

import os

os.environ.setdefault("JEV_ONLY", "false")
