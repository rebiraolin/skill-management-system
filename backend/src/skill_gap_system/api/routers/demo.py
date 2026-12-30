"""Try the app without an account.

A visitor picks a role and gets a session for a shared, made-up account. The
password stays on the server. Every start puts the account back to its saved
state, so one visitor cannot spoil the demo for the next.

Off unless PUBLIC_DEMO=true.
"""
from __future__ import annotations

import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from skill_gap_system.api.dependencies import (
    get_required_supabase_client,
    get_settings,
)
from skill_gap_system.api.rate_limit import make_rate_limiter

router = APIRouter(prefix="/demo", tags=["demo"])
logger = logging.getLogger(__name__)

SNAPSHOT = Path(__file__).resolve().parents[2] / "demo_accounts.json"

# Everything a visitor can change that hangs off the employee row.
CHILD_TABLES = (
    "employee_skills",
    "employee_aspect_levels",
    "employee_plan_selections",
    "employee_experience",
    "employee_education",
    "employee_certifications",
    "employee_publications",
    "employee_awards",
    "employee_achievements",
)

# Callers have no account yet, so this is one shared limit for all visitors.
START_LIMIT = make_rate_limiter(30, 60.0, scope="public-demo")


class DemoStart(BaseModel):
    role: Literal["employee", "lnd"]


@lru_cache
def saved_accounts() -> dict[str, Any]:
    return json.loads(SNAPSHOT.read_text(encoding="utf-8"))


def repair_login(client: Any, account: dict[str, Any], password: str) -> None:
    """Reset the login itself. This ends every open session on the account."""
    employee = account["employee"]
    client.auth.admin.update_user_by_id(
        employee["id"],
        {
            "email": employee["email"],
            "password": password,
            "email_confirm": True,
            "app_metadata": {"public_demo": True},
        },
    )


def restore(client: Any, account: dict[str, Any]) -> None:
    """Put the profile and all its rows back to the saved state."""
    employee = account["employee"]
    client.table("employees").upsert(employee).execute()
    for table in CHILD_TABLES:
        client.table(table).delete().eq("employee_id", employee["id"]).execute()
        rows = account["rows"].get(table)
        if rows:
            # Upsert, so two visitors starting together do not collide.
            client.table(table).upsert(rows).execute()


def sign_in(settings: Any, email: str, password: str) -> dict[str, str] | None:
    """Open a session, or return None when the login needs repairing."""
    # A plain request on purpose: signing in through the shared service client
    # would replace its server key with this visitor's session.
    response = httpx.post(
        f"{settings.supabase_url.rstrip('/')}/auth/v1/token",
        params={"grant_type": "password"},
        headers={"apikey": settings.supabase_service_role_key},
        json={"email": email, "password": password},
        timeout=20,
    )
    if response.status_code == 400:  # wrong password: a visitor changed it
        return None
    response.raise_for_status()
    body = response.json()
    if body["user"].get("app_metadata", {}).get("public_demo") is not True:
        return None  # without this mark the upload rules do not apply
    return {
        "access_token": body["access_token"],
        "refresh_token": body["refresh_token"],
    }


@router.post("/start")
def start_demo(
    body: DemoStart,
    client: Any = Depends(get_required_supabase_client),
    settings: Any = Depends(get_settings),
    _limit: None = Depends(START_LIMIT),
) -> dict[str, str]:
    if not settings.public_demo or not settings.demo_employee_password:
        raise HTTPException(status_code=404, detail="Not found")
    account = saved_accounts()[body.role]
    email, password = account["employee"]["email"], settings.demo_employee_password
    try:
        restore(client, account)
        # Repair only when needed, so a new visitor does not log others out.
        session = sign_in(settings, email, password)
        if session is None:
            repair_login(client, account, password)
            session = sign_in(settings, email, password)
        if session is None:
            raise RuntimeError("demo login still fails after a repair")
        return session
    except Exception as exc:
        logger.exception("Could not start the %s demo", body.role)
        raise HTTPException(
            status_code=502, detail="The demo could not start. Please try again."
        ) from exc
