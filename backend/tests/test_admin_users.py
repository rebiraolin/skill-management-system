"""Tests for the admin-only account deactivation router.

Calls the endpoint functions directly with a fake service client (no HTTP
layer, no Supabase project needed).
"""
import unittest
from types import SimpleNamespace

from fastapi import HTTPException

from skill_gap_system.api.routers import admin as admin_router


class _Query:
    def __init__(self, user_types, user_id=None):
        self._user_types = user_types
        self._user_id = user_id

    def select(self, *args):
        return self

    def eq(self, column, value):
        return _Query(self._user_types, value)

    def limit(self, *args, **kwargs):
        return self

    def single(self):
        return self

    def execute(self):
        if self._user_id == "boom":
            raise RuntimeError("db exploded")
        return SimpleNamespace(
            data=(
                {"user_type": self._user_types[self._user_id]}
                if self._user_id in self._user_types
                else None
            )
        )


class _AuthAdmin:
    def __init__(self, users=None, failure=None):
        self.users = users if users is not None else []
        self.failure = failure
        self.calls = []

    def list_users(self, page=1, per_page=1000):
        if self.failure:
            raise self.failure
        # Mirrors supabase-py: returns List[User] directly, no wrapper.
        return list(self.users)

    def update_user_by_id(self, user_id, attributes):
        self.calls.append((user_id, dict(attributes)))
        if self.failure:
            raise self.failure
        if not any(u.id == user_id for u in self.users):
            raise RuntimeError("User not found")
        return SimpleNamespace(
            user=SimpleNamespace(id=user_id, banned_until="2126-01-01T00:00:00Z")
        )


class _FakeClient:
    def __init__(self, user_types, auth_admin):
        self._user_types = user_types
        self.auth = SimpleNamespace(admin=auth_admin)

    def table(self, name):
        assert name == "employees"
        return _Query(self._user_types)


def make_client(user_types=None, users=None, failure=None):
    auth_admin = _AuthAdmin(users=users, failure=failure)
    return _FakeClient(user_types or {}, auth_admin), auth_admin


class RequireAdminTests(unittest.TestCase):
    def test_admin_passes_through(self):
        client, _ = make_client({"admin-1": "admin"})
        result = admin_router.require_admin("admin-1", client)
        self.assertEqual(result[0], "admin-1")

    def test_non_admin_gets_403(self):
        client, _ = make_client({"emp-1": "employee"})
        with self.assertRaises(HTTPException) as ctx:
            admin_router.require_admin("emp-1", client)
        self.assertEqual(ctx.exception.status_code, 403)

    def test_unknown_user_gets_403(self):
        client, _ = make_client({})
        with self.assertRaises(HTTPException) as ctx:
            admin_router.require_admin("ghost", client)
        self.assertEqual(ctx.exception.status_code, 403)

    def test_query_failure_gets_403(self):
        client, _ = make_client({})
        with self.assertRaises(HTTPException) as ctx:
            admin_router.require_admin("boom", client)
        self.assertEqual(ctx.exception.status_code, 403)


class BanTests(unittest.TestCase):
    def test_ban_sets_long_ban_duration(self):
        client, auth_admin = make_client(
            {"admin-1": "admin"},
            users=[SimpleNamespace(id="emp-1", banned_until=None)],
        )
        result = admin_router.ban_user("emp-1", admin=("admin-1", client))
        self.assertTrue(result["banned"])
        self.assertEqual(
            auth_admin.calls,
            [("emp-1", {"ban_duration": admin_router.BAN_DURATION})],
        )

    def test_unban_clears_ban_duration(self):
        client, auth_admin = make_client(
            {"admin-1": "admin"},
            users=[
                SimpleNamespace(id="emp-1", banned_until="2126-01-01T00:00:00Z")
            ],
        )
        result = admin_router.unban_user("emp-1", admin=("admin-1", client))
        self.assertFalse(result["banned"])
        self.assertEqual(auth_admin.calls, [("emp-1", {"ban_duration": "none"})])

    def test_cannot_ban_self(self):
        client, auth_admin = make_client({"admin-1": "admin"})
        with self.assertRaises(HTTPException) as ctx:
            admin_router.ban_user("admin-1", admin=("admin-1", client))
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(auth_admin.calls, [])

    def test_ban_unknown_user_is_404(self):
        client, _ = make_client({"admin-1": "admin"}, users=[])
        with self.assertRaises(HTTPException) as ctx:
            admin_router.ban_user("ghost", admin=("admin-1", client))
        self.assertEqual(ctx.exception.status_code, 404)

    def test_backend_failure_is_502(self):
        client, _ = make_client(
            {"admin-1": "admin"},
            users=[SimpleNamespace(id="emp-1", banned_until=None)],
            failure=RuntimeError("connection reset"),
        )
        with self.assertRaises(HTTPException) as ctx:
            admin_router.ban_user("emp-1", admin=("admin-1", client))
        self.assertEqual(ctx.exception.status_code, 502)


class AuthStatusTests(unittest.TestCase):
    def test_statuses_map_banned_state(self):
        client, _ = make_client(
            {"admin-1": "admin"},
            users=[
                SimpleNamespace(
                    id="emp-1",
                    banned_until="2126-01-01T00:00:00Z",
                    email_confirmed_at="2026-01-01T00:00:00Z",
                ),
                SimpleNamespace(id="emp-2", banned_until=None, email_confirmed_at=None),
                SimpleNamespace(id="emp-3", banned_until="none", email_confirmed_at=None),
            ],
        )
        result = admin_router.auth_status(admin=("admin-1", client))
        self.assertEqual(
            result["statuses"],
            {
                "emp-1": {
                    "banned": True,
                    "banned_until": "2126-01-01T00:00:00Z",
                    "email_confirmed": True,
                },
                "emp-2": {
                    "banned": False,
                    "banned_until": None,
                    "email_confirmed": False,
                },
                "emp-3": {
                    "banned": False,
                    "banned_until": None,
                    "email_confirmed": False,
                },
            },
        )

    def test_statuses_tolerate_missing_confirmation_field(self):
        client, _ = make_client(
            {"admin-1": "admin"},
            users=[SimpleNamespace(id="emp-1", banned_until=None)],
        )
        result = admin_router.auth_status(admin=("admin-1", client))
        self.assertFalse(result["statuses"]["emp-1"]["email_confirmed"])


if __name__ == "__main__":
    unittest.main()
