"""Demo mode: admin-only role impersonation.

An admin who turns on the ``demo_mode`` platform setting can view the
platform as any user type from a floating "Viewing as" control. The swap is
enforced server-side so the perspective is real (the viewed role's rules
apply), but it never touches authentication:

* The admin keeps their own Supabase session, JWT and ``employees.id`` -
  ownership of rows, rate-limit buckets and audit trails stay theirs.
* ``employees.demo_view_as`` is only ever honored when the row's REAL
  user_type is ``admin`` and the ``demo_mode`` setting is on. A non-admin
  with a stray value gets no effect, and switching demo mode off instantly
  restores the real admin role everywhere.
* The demo control endpoints are gated on the REAL role (require_admin would
  fail while viewing as employee), so an admin viewing as another role can
  always escalate back - they can never lock themselves out.

Fail-safe direction: any unreadable state (DB blip, missing setting) resolves
to the real role, never to a widened one.
"""
from __future__ import annotations

import logging
import time
from typing import Any

logger = logging.getLogger(__name__)

DEMO_MODE_SETTING_KEY = "demo_mode"

#: The three role labels the platform understands (mirrors the employees
#: check constraint and admin.USER_TYPES).
USER_TYPES = ("employee", "lnd", "admin")

#: How long the demo_mode flag is cached. Short: the flag is read on every
#: gated request while an admin is impersonating, and flipping it in Admin ->
#: AI Models & Settings must take effect almost immediately. The process that
#: saves the setting also calls invalidate_demo_mode(), so the common case is
#: instant; the TTL only bounds other workers/instances.
_FLAG_TTL_SECONDS = 10.0

_flag_value: bool = False
_flag_read_at = 0.0


def invalidate_demo_mode() -> None:
    """Drop the cached demo_mode flag; called when an admin saves/deletes it."""
    global _flag_read_at
    _flag_read_at = 0.0


def demo_mode_enabled(client: Any) -> bool:
    """Whether the demo_mode platform setting is on (cached, fail-closed)."""
    global _flag_value, _flag_read_at

    now = time.monotonic()
    if now - _flag_read_at < _FLAG_TTL_SECONDS:
        return _flag_value
    _flag_read_at = now
    try:
        rows = (
            client.table("platform_settings")
            .select("value")
            .eq("key", DEMO_MODE_SETTING_KEY)
            .limit(1)
            .execute()
            .data
            or []
        )
        row = rows[0] if isinstance(rows, list) and rows else None
        if isinstance(row, dict):
            _flag_value = str(row.get("value", "")).strip().lower() == "true"
    except Exception as exc:  # pragma: no cover - depends on DB availability
        logger.debug(
            "demo_mode setting unreadable (%s); keeping %s",
            exc,
            _flag_value,
        )
    return _flag_value


def _role_row(client: Any, user_id: str) -> dict[str, Any] | None:
    """The caller's employees row (user_type + demo_view_as), or None.

    Tolerant of both response shapes (``.single()`` returns an object, a
    plain query returns a list) and returns None on any failure so callers
    can fail closed.
    """
    try:
        response = (
            client.table("employees")
            .select("user_type,demo_view_as")
            .eq("id", user_id)
            .limit(1)
            .execute()
        )
    except Exception as exc:
        logger.debug("Role lookup failed for %s: %s", user_id, exc)
        return None
    data = getattr(response, "data", None)
    if isinstance(data, dict):
        return data
    if isinstance(data, list) and data and isinstance(data[0], dict):
        return data[0]
    return None


def real_user_type(client: Any, user_id: str) -> str:
    """The user's actual employees.user_type, ignoring any demo swap."""
    row = _role_row(client, user_id)
    value = row.get("user_type") if row else None
    return value if value in USER_TYPES else ""


def effective_user_type(client: Any, user_id: str) -> str:
    """The role the platform should enforce for this request.

    The real user_type, narrowed by an active demo-mode impersonation. This
    is the single place role checks read from, so require_admin and every
    inline check agree about who the caller currently is.
    """
    row = _role_row(client, user_id)
    if not row:
        return ""
    real = row.get("user_type")
    if real not in USER_TYPES:
        return ""
    if real != "admin":
        # Demo view-as is an admin feature only: a stray value on a
        # non-admin row must never widen (or even change) their role.
        return real
    viewing = row.get("demo_view_as")
    if viewing not in USER_TYPES or viewing == "admin":
        return real
    if not demo_mode_enabled(client):
        return real
    return viewing


def demo_state(client: Any, user_id: str) -> dict[str, Any]:
    """Snapshot for the frontend's floating control.

    ``viewing_as`` is null unless the caller is a real admin with demo mode
    on and an active swap, so consumers can treat it as the whole truth.
    """
    row = _role_row(client, user_id)
    real = row.get("user_type") if row else None
    real = real if real in USER_TYPES else ""
    enabled = demo_mode_enabled(client)
    active = None
    viewing = row.get("demo_view_as") if row else None
    if enabled and real == "admin" and viewing in USER_TYPES and viewing != "admin":
        active = viewing
    return {
        "demo_mode": enabled,
        "real_user_type": real,
        "viewing_as": active,
    }
