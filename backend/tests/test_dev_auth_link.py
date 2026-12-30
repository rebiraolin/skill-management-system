"""Tests for the dev-only auth-link endpoint (flag-gated, no email sent)."""
import unittest
from types import SimpleNamespace

from fastapi import HTTPException

from skill_gap_system.api.routers import dev as dev_router
from skill_gap_system.config import Settings


class _AuthAdmin:
    def __init__(self, failure=None):
        self.failure = failure
        self.calls = []

    def generate_link(self, params):
        self.calls.append(dict(params))
        if self.failure:
            raise self.failure
        if params.get("email") == "taken@example.com":
            raise RuntimeError("User already registered")
        return SimpleNamespace(
            properties=SimpleNamespace(
                action_link="https://example.com/auth/confirm?token_hash=abc",
                email_otp="123456",
                verification_type=params["type"],
            ),
            user=SimpleNamespace(id="user-1"),
        )


class _FakeClient:
    def __init__(self, auth_admin):
        self.auth = SimpleNamespace(admin=auth_admin)


def call(body, auth_admin, dev_links=True):
    settings = Settings(dev_auth_links=dev_links)
    return dev_router.dev_auth_link(
        dev_router.DevLinkRequest(**body),
        client=_FakeClient(auth_admin),
        settings=settings,
    )


class DevAuthLinkTests(unittest.TestCase):
    def test_disabled_flag_hides_endpoint(self):
        auth_admin = _AuthAdmin()
        with self.assertRaises(HTTPException) as ctx:
            call({"type": "signup", "email": "a@x.co", "password": "x"},
                 auth_admin, dev_links=False)
        self.assertEqual(ctx.exception.status_code, 404)
        self.assertEqual(auth_admin.calls, [])

    def test_signup_builds_params_with_password_and_data(self):
        auth_admin = _AuthAdmin()
        result = call(
            {
                "type": "signup",
                "email": " new@x.co ",
                "password": "Secret1!",
                "full_name": "New User",
                "redirect_to": "https://app/auth/confirm",
            },
            auth_admin,
        )
        self.assertEqual(
            result["action_link"],
            "https://example.com/auth/confirm?token_hash=abc",
        )
        (params,) = auth_admin.calls
        self.assertEqual(params["type"], "signup")
        self.assertEqual(params["email"], "new@x.co")
        self.assertEqual(params["password"], "Secret1!")
        self.assertEqual(
            params["options"],
            {
                "redirect_to": "https://app/auth/confirm",
                "data": {"full_name": "New User"},
            },
        )

    def test_magiclink_and_recovery_omit_password(self):
        for link_type in ("magiclink", "recovery"):
            auth_admin = _AuthAdmin()
            call(
                {
                    "type": link_type,
                    "email": "u@x.co",
                    "redirect_to": "https://app/auth/confirm",
                },
                auth_admin,
            )
            (params,) = auth_admin.calls
            self.assertEqual(params["type"], link_type)
            self.assertNotIn("password", params)
            self.assertEqual(
                params["options"], {"redirect_to": "https://app/auth/confirm"}
            )

    def test_signup_requires_password(self):
        auth_admin = _AuthAdmin()
        with self.assertRaises(HTTPException) as ctx:
            call({"type": "signup", "email": "a@x.co"}, auth_admin)
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertEqual(auth_admin.calls, [])

    def test_blank_email_rejected(self):
        auth_admin = _AuthAdmin()
        with self.assertRaises(HTTPException) as ctx:
            call({"type": "recovery", "email": "   "}, auth_admin)
        self.assertEqual(ctx.exception.status_code, 400)

    def test_existing_account_is_400(self):
        auth_admin = _AuthAdmin()
        with self.assertRaises(HTTPException) as ctx:
            call(
                {
                    "type": "signup",
                    "email": "taken@example.com",
                    "password": "Secret1!",
                },
                auth_admin,
            )
        self.assertEqual(ctx.exception.status_code, 400)

    def test_backend_failure_is_502(self):
        auth_admin = _AuthAdmin(failure=RuntimeError("connection reset"))
        with self.assertRaises(HTTPException) as ctx:
            call({"type": "recovery", "email": "u@x.co"}, auth_admin)
        self.assertEqual(ctx.exception.status_code, 502)


if __name__ == "__main__":
    unittest.main()
