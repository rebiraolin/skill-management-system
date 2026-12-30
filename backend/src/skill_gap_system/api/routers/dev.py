"""Development-only helpers. Everything here is gated behind explicit dev
flags and must never be enabled in production (see config.py)."""
from __future__ import annotations

import logging
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from skill_gap_system.api.dependencies import (
    get_required_supabase_client,
    get_settings,
)

router = APIRouter(prefix="/dev", tags=["dev"])
logger = logging.getLogger(__name__)


class DevLinkRequest(BaseModel):
    # "invite" generates a real invitation link (no email sent) so the
    # invite -> set-password flow can be tested without an inbox.
    type: Literal["signup", "magiclink", "recovery", "invite"]
    email: str
    password: str | None = None
    full_name: str | None = None
    redirect_to: str | None = None


class DevInstantSignupRequest(BaseModel):
    email: str
    password: str
    full_name: str | None = None


@router.post("/instant-signup")
def dev_instant_signup(
    body: DevInstantSignupRequest,
    client: Any = Depends(get_required_supabase_client),
    settings=Depends(get_settings),
) -> dict[str, Any]:
    """Create an email-confirmed user for local/demo testing only."""
    if not settings.dev_auto_confirm_signups:
        raise HTTPException(status_code=404, detail="Not found")
    email = body.email.strip().lower()
    if not email or not body.password:
        raise HTTPException(status_code=400, detail="Email and password are required.")
    attributes: dict[str, Any] = {
        "email": email,
        "password": body.password,
        "email_confirm": True,
    }
    if body.full_name and body.full_name.strip():
        attributes["user_metadata"] = {"full_name": body.full_name.strip()}
    try:
        response = client.auth.admin.create_user(attributes)
    except Exception as exc:
        message = str(exc)
        if "already" not in message.lower() and "registered" not in message.lower():
            logger.warning("instant signup failed: %s", message)
            raise HTTPException(status_code=502, detail="Unable to create local test account") from exc
        # A previous failed local attempt may have left an unconfirmed user.
        # Confirm it and set the submitted test password so the next sign-in works.
        existing = next(
            (user for user in client.auth.admin.list_users() if (user.email or "").lower() == email),
            None,
        )
        if existing is None:
            raise HTTPException(status_code=409, detail="Account already exists") from exc
        response = client.auth.admin.update_user_by_id(
            str(existing.id),
            {"password": body.password, "email_confirm": True},
        )
    user = getattr(response, "user", response)
    return {"user_id": str(user.id), "email": email, "confirmed": True}


@router.post("/auth-link")
def dev_auth_link(
    body: DevLinkRequest,
    client: Any = Depends(get_required_supabase_client),
    settings=Depends(get_settings),
) -> dict[str, Any]:
    """Generate a Supabase email link WITHOUT sending any email.

    The frontend console.logs the returned action_link so developers can
    click through signup verification / login / password reset without an
    inbox. Unauthenticated by design (callers have no session yet), so the
    DEV_AUTH_LINKS flag is the only guard: 404 when off to hide the
    endpoint's existence.
    """
    if not settings.dev_auth_links:
        raise HTTPException(status_code=404, detail="Not found")
    logger.warning(
        "DEV_AUTH_LINKS request: type=%s email=%s (dev only, never production)",
        body.type,
        body.email,
    )

    email = body.email.strip()
    if not email:
        raise HTTPException(status_code=400, detail="Email is required.")

    params: dict[str, Any] = {"type": body.type, "email": email}
    if body.type == "signup":
        if not body.password:
            raise HTTPException(
                status_code=400, detail="Password is required for signup links."
            )
        params["password"] = body.password
        options: dict[str, Any] = {}
        if body.redirect_to:
            options["redirect_to"] = body.redirect_to
        if body.full_name and body.full_name.strip():
            options["data"] = {"full_name": body.full_name.strip()}
        if options:
            params["options"] = options
    elif body.redirect_to:
        params["options"] = {"redirect_to": body.redirect_to}

    try:
        response = client.auth.admin.generate_link(params)
    except Exception as exc:
        message = str(exc)
        lowered = message.lower()
        if "already" in lowered and "register" in lowered:
            raise HTTPException(
                status_code=400,
                detail="An account with this email already exists. Try logging in instead.",
            ) from exc
        if "not found" in lowered:
            raise HTTPException(status_code=404, detail="User not found") from exc
        logger.warning("generate_link failed: %s", message)
        raise HTTPException(
            status_code=502, detail="Unable to generate dev auth link"
        ) from exc

    properties = response.properties
    return {
        "action_link": getattr(properties, "action_link", None),
        "email_otp": getattr(properties, "email_otp", None),
        "verification_type": getattr(properties, "verification_type", None),
    }
