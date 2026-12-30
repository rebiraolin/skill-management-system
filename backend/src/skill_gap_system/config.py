"""Application-wide settings, loaded from environment variables / .env.

Only infra/runtime knobs live here. LLM provider/model configuration lives
in config/llm_providers.yaml (see shared/llm/registry.py) so that swapping
models never requires touching this file or redeploying with new code.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]  # This is the `backend/` folder
PROJECT_ROOT = REPO_ROOT.parent                  # This is the root folder containing both backend/ and frontend/

_ENV_FILE = REPO_ROOT / ".env"

# IMPORTANT: this explicit load_dotenv() call is what makes provider API
# keys (GROQ_API_KEY, COHERE_API_KEY, etc.) actually visible to
# llm/registry.py::LLMRegistry, which reads them straight from
# os.environ. pydantic-settings' own .env handling below (env_file=...)
# ONLY populates fields declared on the Settings class - it does NOT write
# into os.environ - so without this call, anything read via os.environ
# directly (which is deliberate: it's what lets a new provider be added
# via config/llm_providers.yaml alone, with no new field to declare here)
# would silently see nothing, even with a correctly filled-in .env file.
#
# override=False means real shell-exported env vars still win over .env,
# matching normal expectations. Anchored at REPO_ROOT (not relative to
# whatever directory a script happens to be run from) so this works the
# same whether you run `python scripts/parse_sample_data.py` from the
# repo root or `uvicorn skill_gap_system.api.main:app` from anywhere else.
load_dotenv(dotenv_path=_ENV_FILE, override=False)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(_ENV_FILE), extra="ignore")

    # --- Shared LLM runtime state ---------------------------------------
    # "auto" uses the database when the configured DB is reachable,
    # otherwise falls back to in-memory state for local dev/tests only!
    llm_state_backend: str = "auto"
    llm_cache_backend: str = "auto"

    # --- Database (optional) ---------------------------------------------
    # Used only for shared LLM runtime state (key rotation + response cache)
    # when llm_state_backend/llm_cache_backend resolve to the database. Empty
    # string means no database: everything runs in-memory, which is correct
    # for local dev, tests, and single-process deployments.
    database_url: str = ""

    # --- Supabase persistence --------------------------------------------
    # The service-role key is server-only and bypasses RLS. It must never be
    # exposed through a VITE_* environment variable or shipped to a browser.
    supabase_url: str = ""
    supabase_service_role_key: str = ""
    skill_graph_source: Literal["auto", "supabase", "fixture"] = "auto"

    # --- Dev-only auth links -------------------------------------------------
    # When true, POST /dev/auth-link generates Supabase email links (signup /
    # magiclink / recovery) via the service-role key and returns them WITHOUT
    # sending any email, so developers can click them from the browser
    # console instead of an inbox. Unauthenticated by design (signup and
    # password-reset screens have no session yet). NEVER enable in
    # production: anyone could mint sign-in links for any account.
    dev_auth_links: bool = False
    # Local/demo-only account creation without email confirmation. The route
    # uses the server-side service-role client and is never enabled by default.
    dev_auto_confirm_signups: bool = False

    # Public "try the demo" buttons (POST /demo/start). Only for a database
    # that holds nothing but made-up people.
    public_demo: bool = False
    demo_employee_password: str = ""

    # --- LLM config file location ------------------------------------------
    # If you placed config/ at the project root, use PROJECT_ROOT. 
    # If you placed it inside backend/, use REPO_ROOT.
    llm_config_path: Path = REPO_ROOT / "config" / "llm_providers.yaml"

    # --- TypeSafe Jev (System One typed judgments) ---------------------------
    # API key from https://console.typesafe.ai. Empty = Jev judgments are
    # skipped and the existing LLM/heuristic paths run unchanged.
    # Read from the environment (backend/.env), see shared/jev.py.
    typesafe_api_key: str = ""
    typesafe_model: str = "jev-latest"
    typesafe_endpoint: str = "https://api.typesafe.ai"

    # NOTE: there is deliberately no jev_only field here. JEV_ONLY is read
    # via shared.jev.is_jev_only() (os.environ) so tests can flip it with
    # patch.dict and the parsing pipeline has one single source of truth.

    # --- Data directories (for local CLI scripts / demos) -----------------
    resumes_dir: Path = REPO_ROOT / "data" / "resumes"
    jds_dir: Path = REPO_ROOT / "data" / "jds"

    # --- Skill graph seed (for local dev / first boot) --------------------
    # One file, so there is a single source
    # of truth for the graph, employees, and roles. 
    skill_graph_seed_path: Path = REPO_ROOT / "data" / "seed" / "data.js"


settings = Settings()
