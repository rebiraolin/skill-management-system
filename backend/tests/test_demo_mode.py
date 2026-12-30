"""Demo mode (admin role impersonation), auto-confirm user creation, and the
platform-settings-driven rate limits.

Calls the endpoint functions directly with fake service clients (no HTTP
layer, no Supabase project needed), matching the rest of the suite.
"""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException

from skill_gap_system.api import demo_mode, rate_limit
from skill_gap_system.api.routers import admin as admin_router


class _Query:
    def __init__(self, rows):
        self._rows = rows
        self._filters = []
        self._update = None

    def select(self, *args, **kwargs):
        return self

    def eq(self, column, value):
        self._filters.append((column, value))
        return self

    def limit(self, *args, **kwargs):
        return self

    def single(self):
        return self

    def update(self, values):
        self._update = values
        return self

    def execute(self):
        rows = [
            row
            for row in self._rows
            if all(row.get(key) == value for key, value in self._filters)
        ]
        if self._update is not None:
            for row in rows:
                row.update(self._update)
            return SimpleNamespace(data=[dict(row) for row in rows])
        return SimpleNamespace(data=[dict(row) for row in rows])


class _AuthAdmin:
    def __init__(self, next_id="auth-1"):
        self.next_id = next_id
        self.created = []
        self.invited = []
        self.updated = []

    def create_user(self, attributes):
        self.created.append(dict(attributes))
        return SimpleNamespace(user=SimpleNamespace(id=self.next_id))

    def invite_user_by_email(self, email, options):
        self.invited.append((email, options))
        return SimpleNamespace(user=SimpleNamespace(id=self.next_id))

    def update_user_by_id(self, user_id, attributes):
        self.updated.append((user_id, dict(attributes)))
        return SimpleNamespace(user=SimpleNamespace(id=user_id))


class _Client:
    """Fake service client: employees + platform_settings tables only."""

    def __init__(self, employees=None, settings=None):
        self.employees = employees if employees is not None else []
        self.settings = settings if settings is not None else []
        self.auth = SimpleNamespace(admin=_AuthAdmin())

    def table(self, name):
        if name == "employees":
            return _Query(self.employees)
        if name == "platform_settings":
            return _Query(self.settings)
        raise AssertionError(f"unexpected table {name}")


def admin_client(*, user_type="admin", view_as=None, demo=True):
    client = _Client(
        employees=[
            {
                "id": "admin-1",
                "user_type": user_type,
                "demo_view_as": view_as,
            }
        ],
        settings=[
            {"key": demo_mode.DEMO_MODE_SETTING_KEY, "value": "true" if demo else "false"}
        ],
    )
    return client


class DemoModeFlagTests(unittest.TestCase):
    def setUp(self):
        demo_mode.invalidate_demo_mode()

    def tearDown(self):
        demo_mode.invalidate_demo_mode()

    def test_flag_reads_setting(self):
        self.assertTrue(demo_mode.demo_mode_enabled(admin_client(demo=True)))
        demo_mode.invalidate_demo_mode()
        self.assertFalse(demo_mode.demo_mode_enabled(admin_client(demo=False)))

    def test_missing_setting_fails_closed(self):
        client = _Client(settings=[])
        self.assertFalse(demo_mode.demo_mode_enabled(client))


class EffectiveRoleTests(unittest.TestCase):
    def setUp(self):
        demo_mode.invalidate_demo_mode()

    def tearDown(self):
        demo_mode.invalidate_demo_mode()

    def test_non_admin_cannot_use_demo_column(self):
        client = admin_client(user_type="employee", view_as="admin", demo=True)
        self.assertEqual(demo_mode.effective_user_type(client, "admin-1"), "employee")

    def test_admin_without_swap_is_admin(self):
        client = admin_client(view_as=None, demo=True)
        self.assertEqual(demo_mode.effective_user_type(client, "admin-1"), "admin")

    def test_admin_views_as_employee_when_demo_on(self):
        client = admin_client(view_as="employee", demo=True)
        self.assertEqual(demo_mode.effective_user_type(client, "admin-1"), "employee")

    def test_demo_off_restores_admin_role(self):
        client = admin_client(view_as="employee", demo=False)
        self.assertEqual(demo_mode.effective_user_type(client, "admin-1"), "admin")

    def test_unknown_user_is_denied(self):
        self.assertEqual(demo_mode.effective_user_type(admin_client(), "ghost"), "")

    def test_state_reports_swap_only_for_admins(self):
        client = admin_client(view_as="lnd", demo=True)
        state = demo_mode.demo_state(client, "admin-1")
        self.assertEqual(
            state,
            {"demo_mode": True, "real_user_type": "admin", "viewing_as": "lnd"},
        )

    def test_state_clears_viewing_as_when_demo_off(self):
        client = admin_client(view_as="lnd", demo=False)
        state = demo_mode.demo_state(client, "admin-1")
        self.assertFalse(state["demo_mode"])
        self.assertIsNone(state["viewing_as"])


class RequireAdminDemoTests(unittest.TestCase):
    def setUp(self):
        demo_mode.invalidate_demo_mode()

    def tearDown(self):
        demo_mode.invalidate_demo_mode()

    def test_plain_admin_passes(self):
        result = admin_router.require_admin("admin-1", admin_client())
        self.assertEqual(result[0], "admin-1")

    def test_viewing_as_employee_is_locked_out_of_admin(self):
        client = admin_client(view_as="employee", demo=True)
        with self.assertRaises(HTTPException) as ctx:
            admin_router.require_admin("admin-1", client)
        self.assertEqual(ctx.exception.status_code, 403)

    def test_demo_off_puts_admin_back_in(self):
        client = admin_client(view_as="employee", demo=False)
        result = admin_router.require_admin("admin-1", client)
        self.assertEqual(result[0], "admin-1")

    def test_real_admin_check_works_while_viewing_as_employee(self):
        # The floating control must be able to escalate back.
        client = admin_client(view_as="employee", demo=True)
        result = admin_router.require_real_admin("admin-1", client)
        self.assertEqual(result[0], "admin-1")

    def test_non_admin_fails_real_admin_check(self):
        client = admin_client(user_type="lnd")
        with self.assertRaises(HTTPException) as ctx:
            admin_router.require_real_admin("admin-1", client)
        self.assertEqual(ctx.exception.status_code, 403)


class ViewAsEndpointTests(unittest.TestCase):
    def setUp(self):
        demo_mode.invalidate_demo_mode()

    def tearDown(self):
        demo_mode.invalidate_demo_mode()

    def test_setting_a_view_requires_demo_mode(self):
        client = admin_client(view_as=None, demo=False)
        with self.assertRaises(HTTPException) as ctx:
            admin_router.set_view_as(
                admin_router.ViewAsRequest(user_type="employee"),
                admin=("admin-1", client),
            )
        self.assertEqual(ctx.exception.status_code, 400)

    def test_switch_stores_target_and_returns_state(self):
        client = admin_client(view_as=None, demo=True)
        state = admin_router.set_view_as(
            admin_router.ViewAsRequest(user_type="employee"),
            admin=("admin-1", client),
        )
        self.assertEqual(state["viewing_as"], "employee")
        self.assertEqual(client.employees[0]["demo_view_as"], "employee")

    def test_choosing_admin_clears_the_swap(self):
        client = admin_client(view_as="employee", demo=True)
        state = admin_router.set_view_as(
            admin_router.ViewAsRequest(user_type="admin"),
            admin=("admin-1", client),
        )
        self.assertIsNone(state["viewing_as"])
        self.assertIsNone(client.employees[0]["demo_view_as"])

    def test_delete_clears_the_swap(self):
        client = admin_client(view_as="lnd", demo=True)
        state = admin_router.clear_view_as(admin=("admin-1", client))
        self.assertIsNone(state["viewing_as"])
        self.assertIsNone(client.employees[0]["demo_view_as"])

    def test_state_endpoint_exposes_real_role(self):
        client = admin_client(view_as="employee", demo=True)
        state = admin_router.get_demo_state("admin-1", client)
        self.assertEqual(state["real_user_type"], "admin")
        self.assertEqual(state["viewing_as"], "employee")


class CreateUserValidationTests(unittest.TestCase):
    def _create(self, **kwargs):
        body = admin_router.CreateUserRequest(email="new@example.com", **kwargs)
        return admin_router.create_user(body, admin=("admin-1", _Client()))

    def test_auto_confirm_requires_password(self):
        with self.assertRaises(HTTPException) as ctx:
            self._create(auto_confirm=True, password="")
        self.assertEqual(ctx.exception.status_code, 400)

    def test_auto_confirm_rejects_invite(self):
        with self.assertRaises(HTTPException) as ctx:
            self._create(auto_confirm=True, invite=True, password="hunter2ev")
        self.assertEqual(ctx.exception.status_code, 400)

    def test_passwordless_non_invite_is_rejected(self):
        # Used to create an account nobody could ever sign in to.
        with self.assertRaises(HTTPException) as ctx:
            self._create(invite=False, password="")
        self.assertEqual(ctx.exception.status_code, 400)

    def test_auto_confirm_creates_confirmed_account_without_email(self):
        client = _Client()
        body = admin_router.CreateUserRequest(
            email="New@Example.com",
            password="hunter2ev",
            user_type="lnd",
            auto_confirm=True,
        )
        result = admin_router.create_user(body, admin=("admin-1", client))
        self.assertTrue(result["auto_confirmed"])
        self.assertFalse(result["invited"])
        self.assertTrue(result["email_confirmed"])
        self.assertEqual(client.auth.admin.invited, [])
        self.assertEqual(len(client.auth.admin.created), 1)
        self.assertTrue(client.auth.admin.created[0]["email_confirm"])
        self.assertEqual(client.auth.admin.created[0]["password"], "hunter2ev")

    def test_invite_without_password_sets_password_marker(self):
        # The invite link signs the user in directly and a PKCE landing
        # carries no type=invite, so AuthConfirmPage keys off this marker
        # to demand a password before the app lets them in.
        client = _Client()
        body = admin_router.CreateUserRequest(email="invited@example.com", invite=True)
        result = admin_router.create_user(body, admin=("admin-1", client))
        self.assertTrue(result["invited"])
        _, options = client.auth.admin.invited[0]
        self.assertTrue(options["data"]["invite_password_required"])
        # The created_by_admin bypass still lands via the follow-up patch.
        self.assertTrue(client.auth.admin.updated)
        self.assertTrue(
            client.auth.admin.updated[0][1]["app_metadata"]["created_by_admin"]
        )

    def test_invite_with_password_has_no_marker(self):
        # Nothing left to choose: the admin already set the password, so
        # the link may take the user straight into the app.
        client = _Client()
        body = admin_router.CreateUserRequest(
            email="invited2@example.com", invite=True, password="hunter2ev"
        )
        admin_router.create_user(body, admin=("admin-1", client))
        _, options = client.auth.admin.invited[0]
        self.assertNotIn("invite_password_required", options.get("data", {}))
        patches = [attributes for _, attributes in client.auth.admin.updated]
        self.assertTrue(any("password" in patch for patch in patches))

    def test_invite_keeps_full_name_alongside_marker(self):
        client = _Client()
        body = admin_router.CreateUserRequest(
            email="invited3@example.com", full_name="Test Person", invite=True
        )
        admin_router.create_user(body, admin=("admin-1", client))
        _, options = client.auth.admin.invited[0]
        self.assertEqual(options["data"]["full_name"], "Test Person")
        self.assertTrue(options["data"]["invite_password_required"])


class RateLimitSettingTests(unittest.TestCase):
    def setUp(self):
        rate_limit.invalidate_rate_limits()

    def tearDown(self):
        rate_limit.invalidate_rate_limits()

    def test_setting_overrides_default(self):
        client = _Client(
            settings=[{"key": "parse_rate_limit_per_hour", "value": "5"}]
        )
        with patch(
            "skill_gap_system.api.dependencies.get_supabase_client",
            return_value=client,
        ):
            self.assertEqual(
                rate_limit._setting_limit("parse_rate_limit_per_hour", 20), 5
            )

    def test_invalid_value_falls_back_to_default(self):
        client = _Client(settings=[{"key": "quiz_rate_limit_per_min", "value": "abc"}])
        with patch(
            "skill_gap_system.api.dependencies.get_supabase_client",
            return_value=client,
        ):
            self.assertEqual(rate_limit._setting_limit("quiz_rate_limit_per_min", 30), 30)

    def test_out_of_range_value_falls_back(self):
        client = _Client(settings=[{"key": "quiz_rate_limit_per_min", "value": "0"}])
        with patch(
            "skill_gap_system.api.dependencies.get_supabase_client",
            return_value=client,
        ):
            self.assertEqual(rate_limit._setting_limit("quiz_rate_limit_per_min", 30), 30)

    def test_invalidate_forces_re_read(self):
        first = _Client(settings=[{"key": "quiz_rate_limit_per_min", "value": "9"}])
        with patch(
            "skill_gap_system.api.dependencies.get_supabase_client",
            return_value=first,
        ):
            self.assertEqual(rate_limit._setting_limit("quiz_rate_limit_per_min", 30), 9)
            # Cached: a changed DB would be invisible...
            second = _Client(settings=[{"key": "quiz_rate_limit_per_min", "value": "11"}])
            with patch(
                "skill_gap_system.api.dependencies.get_supabase_client",
                return_value=second,
            ):
                self.assertEqual(rate_limit._setting_limit("quiz_rate_limit_per_min", 30), 9)
            # ...until the admin save invalidates the cache.
            rate_limit.invalidate_rate_limits()
            with patch(
                "skill_gap_system.api.dependencies.get_supabase_client",
                return_value=second,
            ):
                self.assertEqual(rate_limit._setting_limit("quiz_rate_limit_per_min", 30), 11)


if __name__ == "__main__":
    unittest.main()
