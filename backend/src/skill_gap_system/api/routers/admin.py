"""Admin-only platform management.

Account controls use GoTrue's ban mechanism (banned users cannot sign in or
refresh tokens) and need the service-role key, so everything here lives
behind require_admin: the anon frontend key can never call Supabase Auth
Admin APIs directly.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from skill_gap_system.api.demo_mode import (
    DEMO_MODE_SETTING_KEY,
    demo_mode_enabled,
    demo_state,
    effective_user_type,
    invalidate_demo_mode,
    real_user_type,
)
from skill_gap_system.api.dependencies import (
    get_current_user_id,
    get_dynamic_llm_config,
    get_required_supabase_client,
    reload_skill_graph,
)
from skill_gap_system.api.rate_limit import (
    RATE_LIMIT_SETTING_KEYS,
    invalidate_rate_limits,
)
from skill_gap_system.api.upload_limits import (
    MAX_UPLOAD_SETTING_KEY,
    invalidate_max_upload,
)
from skill_gap_system.shared.llm.base import AuthError, Message
from skill_gap_system.shared.llm.dynamic_registry import (
    AI_FLAG_KEYS,
    VALID_TASKS,
    build_provider,
    load_db_config,
)

router = APIRouter(prefix="/admin", tags=["admin"])
logger = logging.getLogger(__name__)

# ~100 years: effectively permanent until an admin lifts it.
BAN_DURATION = "876000h"

USER_TYPES = ("employee", "lnd", "admin")
ADAPTERS = ("openai_compatible", "cohere", "anthropic", "system_one")


def require_admin(
    user_id: str = Depends(get_current_user_id),
    client: Any = Depends(get_required_supabase_client),
) -> tuple[str, Any]:
    """Fail closed: only callers whose EFFECTIVE role is admin proceed.

    Effective = real employees.user_type, narrowed by an active demo-mode
    impersonation (see api/demo_mode.py): an admin viewing as employee or
    L&D is held out of /admin/* like anyone else, and switching demo mode
    off puts them back in instantly.
    """
    actual = effective_user_type(client, user_id)
    if actual != "admin":
        # Log the actual type: "Administrator access required" with no other
        # context made a stale-session problem look like a random 403.
        logger.warning(
            "Admin check rejected %s: effective user_type=%r", user_id, actual
        )
        raise HTTPException(status_code=403, detail="Administrator access required")
    return user_id, client


def require_real_admin(
    user_id: str = Depends(get_current_user_id),
    client: Any = Depends(get_required_supabase_client),
) -> tuple[str, Any]:
    """Admin check that IGNORES demo-mode impersonation.

    Only the demo control endpoints use this: they must keep working while
    the admin is viewing as another role, otherwise the floating control
    could not escalate them back to admin.
    """
    actual = real_user_type(client, user_id)
    if actual != "admin":
        logger.warning(
            "Real-admin check rejected %s: user_type=%r", user_id, actual
        )
        raise HTTPException(status_code=403, detail="Administrator access required")
    return user_id, client


def _auth_error_to_http(exc: Exception, action: str) -> HTTPException:
    message = str(exc)
    if "not found" in message.lower():
        return HTTPException(status_code=404, detail="User not found")
    logger.warning("Supabase Auth Admin API %s failed: %s", action, message)
    return HTTPException(status_code=502, detail=f"Unable to {action}")


def _is_banned(banned_until: Any) -> bool:
    return bool(banned_until) and banned_until != "none"


# ---------------------------------------------------------------------------
# Skill graph
# ---------------------------------------------------------------------------

@router.post("/reload-graph")
def reload_graph(
    admin: tuple[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Rebuild the process-cached skill graph from the database.

    Call after bulk-importing skills/edges/aspects so the running backend
    serves the new graph without a restart. Admin-only because graph
    rebuilds are cheap but the timing of the swap is an operational
    decision.
    """
    _, _client = admin
    graph = reload_skill_graph()
    return {
        "status": "reloaded",
        "skills": len(graph.keys),
        "links": len(graph.links),
    }


# ---------------------------------------------------------------------------
# User management
# ---------------------------------------------------------------------------

@router.get("/users/auth-status")
def auth_status(
    admin: tuple[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Map of auth user id -> ban state, merged client-side with the
    employees table rows the admin page already loads."""
    _, client = admin
    try:
        # NB: list_users returns the List[User] directly (no wrapper object).
        # Page through it: a single call silently stops at `per_page`, which
        # would mark every user past that point as "not banned" in the UI.
        users: list[Any] = []
        page = 1
        while True:
            batch = client.auth.admin.list_users(page=page, per_page=1000) or []
            users.extend(batch)
            if len(batch) < 1000 or page >= 50:
                break
            page += 1
    except Exception as exc:
        raise _auth_error_to_http(exc, "list users") from exc
    statuses = {}
    for user in users:
        banned_until = getattr(user, "banned_until", None)
        confirmed_at = getattr(user, "email_confirmed_at", None)
        statuses[user.id] = {
            "banned": _is_banned(banned_until),
            "banned_until": banned_until if _is_banned(banned_until) else None,
            "email_confirmed": bool(confirmed_at),
        }
    return {"statuses": statuses}


@router.post("/users")
def create_user(
    body: CreateUserRequest,
    admin: tuple[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Create an account as an admin.

    The account is born email-confirmed (the admin vouches for the address,
    and the new user may not have inbox access yet); Supabase's
    on_auth_user_created trigger provisions the employees row. Either send
    an invite email so the user picks their own password, or set an initial
    password with auto_confirm for an account that works immediately and
    sends nothing - both together make no sense, and neither-with-nothing
    used to create an account nobody could sign in to.
    """
    admin_id, client = admin
    if not _EMAIL_RE.match(body.email.strip()):
        raise HTTPException(status_code=400, detail="A valid email address is required.")
    if body.auto_confirm and body.invite:
        raise HTTPException(
            status_code=400,
            detail="Auto-confirm creates the account without sending an email; it cannot be combined with an invite.",
        )
    if not body.invite and not body.password:
        raise HTTPException(
            status_code=400,
            detail="Set an initial password (or send an invite) so the new account can be signed in to.",
        )
    email = body.email.strip().lower()
    # app_metadata is only writable through the admin API, so this flag is
    # the DB trigger's forge-proof signal that the domain allowlist does
    # not apply to this account (admins may create accounts for anyone).
    attributes: dict[str, Any] = {
        "email": email,
        "email_confirm": True,
        "app_metadata": {"created_by_admin": True},
    }
    if body.password:
        attributes["password"] = body.password
    if body.full_name and body.full_name.strip():
        attributes["user_metadata"] = {"full_name": body.full_name.strip()}

    try:
        if body.invite:
            # invite_user_by_email creates the user AND emails a link that
            # lets them set a password; explicit attributes are merged in.
            #
            # The link signs the invited user in directly, and a PKCE-style
            # landing (/auth/confirm?code=...) carries no type=invite once
            # the client consumes the code - so the landing page cannot
            # tell an invite from a normal sign-in from the URL alone. A
            # marker in user_metadata (which the invited user themselves
            # can clear) tells AuthConfirmPage to demand a password BEFORE
            # letting them into the app. Only set when no password was
            # provided: an invite with an admin-set password has nothing
            # left to choose.
            invite_options: dict[str, Any] = {"redirect_to": body.redirect_to}
            invite_data = dict(attributes.get("user_metadata") or {})
            if not body.password:
                invite_data["invite_password_required"] = True
            if invite_data:
                invite_options["data"] = invite_data
            response = client.auth.admin.invite_user_by_email(
                email, invite_options
            )
            user = getattr(response, "user", response)
            # The invite flow can't carry app_metadata or a password; patch
            # them in afterwards so the bypass flag and any initial password
            # land on the account either way.
            patch: dict[str, Any] = {"app_metadata": {"created_by_admin": True}}
            if body.password:
                patch["password"] = body.password
            client.auth.admin.update_user_by_id(str(getattr(user, "id", "")), patch)
        else:
            response = client.auth.admin.create_user(attributes)
            user = getattr(response, "user", response)
    except Exception as exc:
        message = str(exc).lower()
        if "already" in message and ("registered" in message or "exists" in message):
            raise HTTPException(
                status_code=409,
                detail="An account with this email already exists.",
            ) from exc
        if "password" in message and ("weak" in message or "characters" in message):
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        raise _auth_error_to_http(exc, "create this user") from exc

    # Stamp the requested user type. create_user doesn't accept it directly
    # and the employees trigger defaults to 'employee'.
    user_id = str(getattr(user, "id", "") or "")
    if user_id and body.user_type != "employee":
        try:
            client.table("employees").update(
                {"user_type": body.user_type}
            ).eq("id", user_id).execute()
        except Exception as exc:
            logger.warning(
                "Created user %s but could not set user_type: %s", user_id, exc
            )

    return {
        "id": user_id,
        "email": email,
        "user_type": body.user_type,
        "invited": bool(body.invite),
        "auto_confirmed": bool(body.auto_confirm),
        "email_confirmed": True,
    }


@router.post("/users/{user_id}/ban")
def ban_user(
    user_id: str, admin: tuple[str, Any] = Depends(require_admin)
) -> dict[str, Any]:
    """Deactivate an account: the user can no longer sign in or refresh."""
    admin_id, client = admin
    if user_id == admin_id:
        raise HTTPException(
            status_code=400, detail="You cannot deactivate your own account."
        )
    try:
        response = client.auth.admin.update_user_by_id(
            user_id, {"ban_duration": BAN_DURATION}
        )
    except Exception as exc:
        raise _auth_error_to_http(exc, "deactivate this account") from exc
    user = response.user
    banned_until = getattr(user, "banned_until", None)
    return {
        "id": getattr(user, "id", user_id),
        "banned": True,
        "banned_until": banned_until,
    }


@router.post("/users/{user_id}/unban")
def unban_user(
    user_id: str, admin: tuple[str, Any] = Depends(require_admin)
) -> dict[str, Any]:
    """Reactivate a previously deactivated account."""
    _, client = admin
    try:
        response = client.auth.admin.update_user_by_id(
            user_id, {"ban_duration": "none"}
        )
    except Exception as exc:
        raise _auth_error_to_http(exc, "reactivate this account") from exc
    user = response.user
    return {"id": getattr(user, "id", user_id), "banned": False}


# ---------------------------------------------------------------------------
# Demo mode: role impersonation for live demos
# ---------------------------------------------------------------------------

class ViewAsRequest(BaseModel):
    """Which user type to view as. ``admin`` (or null) = stop impersonating
    and be yourself again."""

    user_type: Literal["employee", "lnd", "admin"] | None = None


@router.get("/demo/state")
def get_demo_state(
    user_id: str = Depends(get_current_user_id),
    client: Any = Depends(get_required_supabase_client),
) -> dict[str, Any]:
    """Who the caller currently is, for the floating "Viewing as" control.

    Any authenticated user may read it (the frontend needs it before it can
    decide whether to render anything); it only ever reveals the caller's
    own state.
    """
    return demo_state(client, user_id)


@router.post("/demo/view-as")
def set_view_as(
    body: ViewAsRequest,
    admin: tuple[str, Any] = Depends(require_real_admin),
) -> dict[str, Any]:
    """Start (or stop, with user_type=admin) viewing as another user type.

    Guarded by the REAL admin role so it works from any viewed role, and by
    the demo_mode switch: with demo mode off nothing can be impersonated.
    """
    admin_id, client = admin
    if not demo_mode_enabled(client):
        raise HTTPException(
            status_code=400,
            detail="Demo mode is turned off. Enable it in Admin → AI Models & Settings first.",
        )
    target = None if body.user_type in (None, "admin") else body.user_type
    try:
        client.table("employees").update({"demo_view_as": target}).eq(
            "id", admin_id
        ).execute()
    except Exception as exc:
        logger.warning("Could not store demo view-as for %s: %s", admin_id, exc)
        raise HTTPException(status_code=502, detail="Unable to switch view") from exc
    return demo_state(client, admin_id)


@router.delete("/demo/view-as")
def clear_view_as(
    admin: tuple[str, Any] = Depends(require_real_admin),
) -> dict[str, Any]:
    """Drop the impersonation and come back as yourself. Always allowed for
    a real admin, even with demo mode off (it only ever removes access)."""
    admin_id, client = admin
    try:
        client.table("employees").update({"demo_view_as": None}).eq(
            "id", admin_id
        ).execute()
    except Exception as exc:
        logger.warning("Could not clear demo view-as for %s: %s", admin_id, exc)
        raise HTTPException(status_code=502, detail="Unable to switch view") from exc
    return demo_state(client, admin_id)


# ---------------------------------------------------------------------------
# LLM configuration (providers, models, task assignments)
# ---------------------------------------------------------------------------

class ProviderUpsert(BaseModel):
    """Providers are containers (base URL + key); only models are toggled,
    so there is deliberately no `enabled` switch here."""

    name: str = Field(min_length=1, max_length=64)
    display_name: str = ""
    kind: Literal["llm", "decision"] = "llm"
    adapter: Literal["openai_compatible", "cohere", "anthropic", "system_one"] = (
        "openai_compatible"
    )
    base_url: str = Field(min_length=1, max_length=512)
    api_key: str = ""
    notes: str = ""
    sort_order: int = Field(default=100, ge=0, le=100_000)


class ModelUpsert(BaseModel):
    provider_id: str
    model_id: str = Field(min_length=1, max_length=256)
    display_name: str = ""
    kind: Literal["llm", "decision"] = "llm"
    max_tokens: int = Field(default=4096, ge=64, le=1_000_000)
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    priority: int = Field(default=100, ge=0, le=100_000)
    enabled: bool = True
    tasks: list[str] = []


class TaskAssignment(BaseModel):
    task: str
    priority: int = Field(default=100, ge=0, le=100_000)


class KeyUpdate(BaseModel):
    api_key: str = Field(min_length=1, max_length=4096)


_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class CreateUserRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    full_name: str = ""
    password: str = Field(default="", max_length=128)
    user_type: Literal["employee", "lnd", "admin"] = "employee"
    invite: bool = False
    #: Create the account fully confirmed with the given password and send
    #: no email at all. Requires a password; mutually exclusive with invite.
    auto_confirm: bool = False
    redirect_to: str = ""


def _invalidate_llm_config() -> None:
    get_dynamic_llm_config().invalidate()


@router.get("/llm/providers")
def list_providers(
    admin: tuple[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """All configured providers. API keys are never returned; only a masked
    suffix, length hint, and update timestamp."""
    _, client = admin
    rows = list(client.table("llm_providers").select("*").order("name").execute().data or [])
    providers = []
    for row in rows:
        key_len = len(str(row.get("api_key") or ""))
        providers.append(
            {
                "id": row["id"],
                "name": row["name"],
                "display_name": row.get("display_name") or row["name"],
                "kind": row.get("kind", "llm"),
                "adapter": row["adapter"],
                "base_url": row["base_url"],
                "notes": row.get("notes") or "",
                "sort_order": row.get("sort_order", 100),
                "has_key": bool(str(row.get("api_key") or "").strip()),
                "api_key_last4": row.get("api_key_last4") or "",
                "api_key_length": key_len if key_len <= 4096 else 4096,
                "api_key_updated_at": row.get("api_key_updated_at"),
                "created_at": row.get("created_at"),
                "updated_at": row.get("updated_at"),
            }
        )
    return {"providers": providers}


@router.post("/llm/providers")
def upsert_provider(
    body: ProviderUpsert,
    admin: tuple[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Create a provider, or update it when `name` already exists.

    When api_key is omitted/empty the stored key is left untouched, so the
    UI can edit other fields without re-entering secrets.
    """
    _, client = admin
    name = body.name.strip().lower()
    values: dict[str, Any] = {
        "name": name,
        "display_name": body.display_name.strip() or name,
        "kind": body.kind,
        "adapter": body.adapter,
        "base_url": body.base_url.strip(),
        "notes": body.notes,
        "sort_order": body.sort_order,
    }
    key = body.api_key.strip()
    if key:
        values["api_key"] = key
        values["api_key_last4"] = key[-4:]
        values["api_key_updated_at"] = datetime.now(UTC).isoformat()

    try:
        response = (
            client.table("llm_providers")
            .upsert(values, on_conflict="name")
            .execute()
        )
    except Exception as exc:
        logger.warning("Provider upsert failed: %s", exc)
        raise HTTPException(status_code=502, detail="Unable to save provider") from exc

    _invalidate_llm_config()
    row = (response.data or [{}])[0]
    return {
        "provider": {"id": row.get("id"), "name": row.get("name", name)},
        "key_updated": bool(key),
    }


@router.post("/llm/providers/{provider_id}/key")
def update_provider_key(
    provider_id: str,
    body: KeyUpdate,
    admin: tuple[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Set/rotate a provider's API key (write-only; never readable back)."""
    _, client = admin
    key = body.api_key.strip()
    if not key:
        raise HTTPException(status_code=400, detail="API key is required.")
    try:
        response = (
            client.table("llm_providers")
            .update(
                {
                    "api_key": key,
                    "api_key_last4": key[-4:],
                    "api_key_updated_at": datetime.now(UTC).isoformat(),
                }
            )
            .eq("id", provider_id)
            .execute()
        )
    except Exception as exc:
        logger.warning("Provider key update failed: %s", exc)
        raise HTTPException(status_code=502, detail="Unable to update API key") from exc
    if not response.data:
        raise HTTPException(status_code=404, detail="Provider not found")
    _invalidate_llm_config()
    return {"updated": True, "api_key_last4": key[-4:]}


@router.delete("/llm/providers/{provider_id}")
def delete_provider(
    provider_id: str,
    admin: tuple[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Delete a provider and (by cascade) its models and task assignments."""
    _, client = admin
    try:
        response = (
            client.table("llm_providers").delete().eq("id", provider_id).execute()
        )
    except Exception as exc:
        logger.warning("Provider delete failed: %s", exc)
        raise HTTPException(status_code=502, detail="Unable to delete provider") from exc
    if not response.data:
        raise HTTPException(status_code=404, detail="Provider not found")
    _invalidate_llm_config()
    return {"deleted": True}


@router.get("/llm/models")
def list_models(
    admin: tuple[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """All models with their provider info and task assignments merged in."""
    _, client = admin
    db_config = load_db_config(client)
    models = []
    for entry in db_config["models"]:
        model = entry["model"]
        provider = entry["provider"]
        models.append(
            {
                "id": model["id"],
                "provider_id": model["provider_id"],
                "provider_name": provider.get("name"),
                "provider_display_name": provider.get("display_name") or provider.get("name"),
                "provider_kind": provider.get("kind", "llm"),
                "provider_has_key": bool(str(provider.get("api_key") or "").strip()),
                "adapter": provider.get("adapter"),
                "model_id": model["model_id"],
                "display_name": model.get("display_name") or model["model_id"],
                "kind": model.get("kind", "llm"),
                "max_tokens": model.get("max_tokens"),
                "temperature": float(model.get("temperature", 0.2)),
                "priority": model.get("priority"),
                "enabled": model.get("enabled", True),
                "tasks": [
                    {"task": t["task"], "priority": t.get("priority", 100)}
                    for t in entry["tasks"]
                ],
            }
        )
    models.sort(key=lambda m: (m["provider_name"] or "", m["display_name"]))
    return {"models": models, "valid_tasks": sorted(VALID_TASKS)}


@router.post("/llm/models")
def upsert_model(
    body: ModelUpsert,
    admin: tuple[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Create or update a model and replace its task assignments.

    ``enabled`` is stored exactly as sent: it is the admin's explicit
    on/off switch, and an intentional "off" must survive a save even when
    task wiring is present (pause traffic without losing the routing map).
    The UI auto-enables a model when its first task is checked, so an
    assignment can never silently no-op.

    Decision models (Jev/Drex) are called through shared.jev rather than
    routed by task, so their task list is cleared instead of stored.
    """
    _, client = admin
    tasks: list[dict[str, Any]] = []
    if body.kind != "decision":
        seen: set[str] = set()
        for task in body.tasks:
            if task not in VALID_TASKS:
                raise HTTPException(
                    status_code=400,
                    detail=f"Unknown task '{task}'. Valid tasks: {sorted(VALID_TASKS)}",
                )
            if task in seen:
                continue
            seen.add(task)
            tasks.append({"task": task, "priority": body.priority})

    model_values = {
        "provider_id": body.provider_id,
        "model_id": body.model_id.strip(),
        "display_name": body.display_name.strip(),
        "kind": body.kind,
        "max_tokens": body.max_tokens,
        "temperature": body.temperature,
        "priority": body.priority,
        "enabled": body.enabled,
    }

    try:
        provider = (
            client.table("llm_providers")
            .select("id")
            .eq("id", body.provider_id)
            .execute()
        )
        if not provider.data:
            raise HTTPException(status_code=404, detail="Provider not found")

        response = (
            client.table("llm_models")
            .upsert(model_values, on_conflict="provider_id,model_id")
            .execute()
        )
        model_row = (response.data or [None])[0]
        if not model_row:
            raise HTTPException(status_code=502, detail="Unable to save model")
        model_pk = model_row["id"]

        # Replace-all semantics keeps the UI simple: the form submits the
        # complete task list.
        client.table("llm_model_tasks").delete().eq("model_id", model_pk).execute()
        if tasks:
            client.table("llm_model_tasks").insert(
                [{**t, "model_id": model_pk} for t in tasks]
            ).execute()
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Model upsert failed: %s", exc)
        raise HTTPException(status_code=502, detail="Unable to save model") from exc

    _invalidate_llm_config()
    return {"model": {"id": model_pk, "model_id": model_row["model_id"]}}


@router.delete("/llm/models/{model_pk}")
def delete_model(
    model_pk: str,
    admin: tuple[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    _, client = admin
    try:
        response = client.table("llm_models").delete().eq("id", model_pk).execute()
    except Exception as exc:
        logger.warning("Model delete failed: %s", exc)
        raise HTTPException(status_code=502, detail="Unable to delete model") from exc
    if not response.data:
        raise HTTPException(status_code=404, detail="Model not found")
    _invalidate_llm_config()
    return {"deleted": True}


@router.post("/llm/reload")
def reload_llm_config(
    admin: tuple[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Force the pipeline to rebuild its registry from the DB config."""
    _invalidate_llm_config()
    summary = get_dynamic_llm_config().status_summary()
    return {"status": "reloaded", **summary}


# ---------------------------------------------------------------------------
# Platform settings (flat key/value, type-tagged for the UI)
# ---------------------------------------------------------------------------

class SettingUpsert(BaseModel):
    key: str = Field(min_length=1, max_length=128)
    value: str = Field(default="", max_length=4096)
    value_type: Literal["string", "number", "boolean", "json"] = "string"
    label: str = Field(default="", max_length=256)
    description: str = Field(default="", max_length=2048)


# Settings seeded by supabase_llm_admin.sql. They can be edited but never
# deleted: the SQL re-seeds them on re-run, so a delete would silently undo
# itself and confuse whoever clicked it.
BUILTIN_SETTING_KEYS = {
    "max_upload_mb",
    "parse_rate_limit_per_hour",
    "quiz_rate_limit_per_min",
    "jev_enabled",
    "signup_open",
    "signup_allowed_domains",
    "signup_domain_enforcement",
    DEMO_MODE_SETTING_KEY,
}


def _invalidate_setting_cache(key: str) -> None:
    """Tell every cached reader about a saved/deleted setting.

    Without this, several knobs silently lagged their own editor: the rate
    limits were never read at all, jev_enabled waited out the 5-minute DB
    config TTL, and demo mode kept honoring the old flag for up to its TTL.
    """
    if key == MAX_UPLOAD_SETTING_KEY:
        invalidate_max_upload()
    if key == DEMO_MODE_SETTING_KEY:
        invalidate_demo_mode()
    if key in RATE_LIMIT_SETTING_KEYS:
        invalidate_rate_limits()
    if key in AI_FLAG_KEYS:
        _invalidate_llm_config()


@router.get("/settings")
def list_settings(
    admin: tuple[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Every platform setting with metadata for the settings editor."""
    _, client = admin
    rows = list(
        client.table("platform_settings")
        .select("*")
        .order("key")
        .execute()
        .data
        or []
    )
    settings = [
        {**row, "is_builtin": row["key"] in BUILTIN_SETTING_KEYS}
        for row in rows
    ]
    return {"settings": settings}


@router.post("/settings")
def upsert_setting(
    body: SettingUpsert,
    admin: tuple[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Create or update one setting. Value is stored as text; the UI
    renders it according to value_type and validates before submit."""
    admin_id, client = admin
    key = body.key.strip()
    if body.value_type == "number":
        try:
            float(body.value)
        except ValueError:
            raise HTTPException(
                status_code=400, detail=f"'{body.value}' is not a valid number."
            )
    elif body.value_type == "boolean":
        if body.value.lower() not in {"true", "false"}:
            raise HTTPException(
                status_code=400, detail="Boolean settings must be 'true' or 'false'."
            )
    elif body.value_type == "json":
        import json as _json

        try:
            parsed = _json.loads(body.value)
        except ValueError as exc:
            raise HTTPException(
                status_code=400, detail=f"Invalid JSON: {exc}"
            ) from exc
        # The signup allowlist must be an array of strings; anything else
        # would silently disable the policy (the DB trigger fails open on
        # malformed values).
        if key == "signup_allowed_domains":
            if not isinstance(parsed, list) or not all(
                isinstance(item, str) and item.strip() for item in parsed
            ):
                raise HTTPException(
                    status_code=400,
                    detail="signup_allowed_domains must be a JSON array of non-empty strings, e.g. [\"example.com\"].",
                )
    elif body.value_type == "string" and key == "signup_domain_enforcement":
        if body.value.strip().lower() not in {"enforce", "report", "off"}:
            raise HTTPException(
                status_code=400,
                detail="signup_domain_enforcement must be one of: enforce, report, off.",
            )

    try:
        response = (
            client.table("platform_settings")
            .upsert(
                {
                    "key": key,
                    "value": body.value,
                    "value_type": body.value_type,
                    "label": body.label.strip(),
                    "description": body.description.strip(),
                    "updated_by": admin_id,
                },
                on_conflict="key",
            )
            .execute()
        )
    except Exception as exc:
        logger.warning("Setting upsert failed: %s", exc)
        raise HTTPException(status_code=502, detail="Unable to save setting") from exc
    _invalidate_setting_cache(key)
    return {"setting": (response.data or [{}])[0]}


@router.delete("/settings/{key}")
def delete_setting(
    key: str,
    admin: tuple[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Delete an admin-created setting. Built-ins are protected: the SQL
    migration re-seeds them, so deleting one never sticks."""
    _, client = admin
    if key in BUILTIN_SETTING_KEYS:
        raise HTTPException(
            status_code=400,
            detail="Built-in settings cannot be deleted; set them instead.",
        )
    try:
        response = client.table("platform_settings").delete().eq("key", key).execute()
    except Exception as exc:
        logger.warning("Setting delete failed: %s", exc)
        raise HTTPException(status_code=502, detail="Unable to delete setting") from exc
    if not response.data:
        raise HTTPException(status_code=404, detail="Setting not found")
    _invalidate_setting_cache(key)
    return {"deleted": True}


# ---------------------------------------------------------------------------
# LLM status checks (detailed, per provider/model)
# ---------------------------------------------------------------------------

async def _probe_model(
    provider_row: dict[str, Any],
    model_row: dict[str, Any],
) -> dict[str, Any]:
    """One live chat completion per model: latency + verdict, no caching."""
    model_id = model_row["model_id"]
    provider_name = provider_row["name"]
    api_key = str(provider_row.get("api_key") or "").strip()
    if not api_key:
        return {
            "provider": provider_name,
            "model_id": model_id,
            "status": "no_key",
            "latency_ms": None,
            "detail": "No API key configured for this provider.",
        }

    provider = build_provider(
        provider_name,
        str(provider_row.get("adapter") or "openai_compatible"),
        str(provider_row.get("base_url") or ""),
    )
    started = time.monotonic()
    try:
        response = await provider.complete(
            model=model_id,
            messages=[
                # Ask for a terse reply: the probe charges tokens on some
                # providers, and a one-word answer is enough to prove health.
                Message(role="user", content="Reply with the single word: ok")
            ],
            api_key=api_key,
            temperature=0.0,
            max_tokens=16,
            timeout_seconds=20.0,
        )
        latency_ms = int((time.monotonic() - started) * 1000)
        text = (response.text or "").strip()
        return {
            "provider": provider_name,
            "model_id": model_id,
            "status": "ok" if text else "empty",
            "latency_ms": latency_ms,
            "detail": f"Responded in {latency_ms} ms.",
            "usage": response.usage or {},
        }
    except AuthError as exc:
        return {
            "provider": provider_name,
            "model_id": model_id,
            "status": "bad_key",
            "latency_ms": int((time.monotonic() - started) * 1000),
            "detail": "Key rejected by the provider - check the API key.",
        }
    except Exception as exc:
        latency_ms = int((time.monotonic() - started) * 1000)
        return {
            "provider": provider_name,
            "model_id": model_id,
            "status": "error",
            "latency_ms": latency_ms,
            "detail": str(exc)[:300],
        }


async def _probe_decision_model(
    provider_row: dict[str, Any],
    model_row: dict[str, Any],
) -> dict[str, Any]:
    """Decision models (TypeSafe Jev, Nace Drex) probe via SystemOne.

    Uses the provider's own credentials from the DB row — not the process
    override — so an admin can health-check a provider that isn't the one
    currently active for the pipeline.
    """
    from skill_gap_system.shared.llm.providers.system_one_provider import (
        SystemOneProvider,
    )

    provider_name = str(provider_row.get("name") or "")
    model_id = model_row["model_id"]
    api_key = str(provider_row.get("api_key") or "").strip()
    if not api_key:
        return {
            "provider": provider_name,
            "model_id": model_id,
            "status": "no_key",
            "latency_ms": None,
            "detail": "No API key configured for this provider.",
        }

    provider = SystemOneProvider(
        provider_name=provider_name,
        base_url=str(provider_row.get("base_url") or ""),
    )
    started = time.monotonic()
    try:
        answers = await provider.system_one(
            {"probe": True},
            {
                "probe": {
                    "type": "choice",
                    "instructions": "Health check. Pick ok.",
                    "criteria": {"ok": "Everything is fine."},
                }
            },
            api_key=api_key,
            model=model_id,
            timeout_seconds=20.0,
        )
        latency_ms = int((time.monotonic() - started) * 1000)
        if answers and answers.get("probe"):
            return {
                "provider": provider_name,
                "model_id": model_id,
                "status": "ok",
                "latency_ms": latency_ms,
                "detail": f"Responded in {latency_ms} ms.",
            }
        return {
            "provider": provider_name,
            "model_id": model_id,
            "status": "error",
            "latency_ms": latency_ms,
            "detail": "Endpoint reachable but returned no answer.",
        }
    except AuthError:
        return {
            "provider": provider_name,
            "model_id": model_id,
            "status": "bad_key",
            "latency_ms": int((time.monotonic() - started) * 1000),
            "detail": (
                "Key rejected - expected a nace_sk_ / TypeSafe key from the "
                "provider's console."
            ),
        }
    except Exception as exc:
        return {
            "provider": provider_name,
            "model_id": model_id,
            "status": "error",
            "latency_ms": int((time.monotonic() - started) * 1000),
            "detail": str(exc)[:300],
        }


@router.get("/llm/status")
async def llm_status(
    probe: bool = True,
    admin: tuple[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Detailed health of the AI layer.

    Always returns the effective routing (task -> models) and the Jev status
    from config alone. ``probe=false`` skips the live model probes so the
    panel can render on page load without spending tokens; ``probe=true``
    (the "Check all" button) additionally runs one tiny request per enabled
    model, concurrently. Disabled models are reported as such and skipped.
    """
    _, client = admin
    db_config = load_db_config(client)

    async def _probe_entry(
        provider: dict[str, Any], model: dict[str, Any]
    ) -> dict[str, Any]:
        if not model.get("enabled", True):
            return {
                "provider": provider.get("name"),
                "model_id": model.get("model_id"),
                "status": "disabled",
                "latency_ms": None,
                "detail": "Turned off in the admin UI.",
            }
        if model.get("kind") == "decision":
            return await _probe_decision_model(provider, model)
        return await _probe_model(provider, model)

    entries = db_config["models"]
    results = (
        await asyncio.gather(
            *[_probe_entry(e["provider"], e["model"]) for e in entries]
        )
        if entries and probe
        else []
    )

    # Map the effective registry's task -> candidate list: what the
    # pipeline will actually call right now.
    dynamic = get_dynamic_llm_config()
    summary = dynamic.status_summary()
    effective = dynamic.get_registry()
    from skill_gap_system.shared.llm.registry import Task as TaskEnum

    task_routes = {}
    for task in TaskEnum:
        candidates = effective.candidates_for_task(task)
        task_routes[task.value] = [
            {
                "provider": c.provider_name,
                "model_id": c.model_id,
                "priority": c.priority,
            }
            for c in candidates
        ]

    from skill_gap_system.shared import jev as jev_module

    active_decision = jev_module.active_provider()
    if active_decision is not None:
        # Look up the priority the winning model was configured with, so the
        # UI can show WHY this model is the active one.
        active_priority = None
        for entry in db_config.get("models", []):
            model = entry.get("model") or {}
            provider = entry.get("provider") or {}
            if (
                str(provider.get("name") or "") == active_decision.name
                and str(model.get("model_id") or "") == active_decision.model
            ):
                active_priority = int(model.get("priority", 100) or 100)
                break
        jev_info = {
            "kind": "decision",
            "configured": jev_module.is_configured(),
            "source": "database",
            "provider": active_decision.name,
            "model": active_decision.model,
            "endpoint": active_decision.endpoint,
            "priority": active_priority,
        }
    elif jev_module.db_authoritative():
        # The admin database decides, and it currently has nothing active:
        # report that plainly instead of implying the env key still works.
        jev_info = {
            "kind": "decision",
            "configured": jev_module.is_configured(),
            "source": "database",
            "provider": "not configured",
            "model": "",
            "endpoint": "",
        }
    else:
        jev_info = {
            "kind": "decision",
            "configured": jev_module.is_configured(),
            "source": "env",
            "provider": "typesafe (env)" if jev_module.is_configured() else "not configured",
            "model": jev_module._model() if jev_module.is_configured() else "",
            "endpoint": jev_module._endpoint() if jev_module.is_configured() else "",
        }
    return {
        "config_source": summary["source"],
        "skipped_providers": summary["skipped_providers"],
        "task_routes": task_routes,
        "models": results,
        "jev": jev_info,
    }


@router.post("/llm/models/{model_pk}/check")
async def check_single_model(
    model_pk: str,
    admin: tuple[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Live probe of ONE model — the per-model "Check" button."""
    _, client = admin
    db_config = load_db_config(client)
    entry = next(
        (e for e in db_config["models"] if str(e["model"]["id"]) == str(model_pk)),
        None,
    )
    if entry is None:
        raise HTTPException(status_code=404, detail="Model not found")
    model = entry["model"]
    provider = entry["provider"]
    if model.get("kind") == "decision":
        result = await _probe_decision_model(provider, model)
    else:
        result = await _probe_model(provider, model)
    return {"result": result}
