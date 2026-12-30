"""Skill & Gap Analysis System.

Module layout (dependency direction flows downward only):

- ``parsing``        raw resume/JD documents -> canonical ParsedResume /
                     ParsedJob objects (heuristic + LLM-assisted).
- ``skill_analysis`` interprets parsed documents: skill normalization,
                     employee/job skill leveling, deterministic gap analysis.
- ``shared``         cross-cutting infrastructure with no business logic:
                     LLM provider registry/client/key rotation/caching,
                     robust JSON extraction from LLM output.
- ``api``            FastAPI wiring. Thin on purpose - everything it exposes
                     is importable and usable without a web server.
"""
