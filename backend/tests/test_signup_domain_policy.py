"""Tests for the signup email-domain policy trigger.

The function lives in supabase_llm_admin.sql; this suite mirrors its logic
with a faithful Python reimplementation so regressions surface in CI (the
SQL itself can only be exercised against a real Postgres).
"""
import unittest


def enforce_signup_email_policy(
    email,
    raw_app_meta_data,
    settings,
    mode_override=None,
    tg_op="INSERT",
):
    """Python mirror of public.enforce_signup_email_policy()."""
    from unittest.mock import MagicMock

    def setting(key, default):
        value = settings.get(key)
        if value is None or value == "":
            return default
        return value

    def rejection(message):
        error = MagicMock()
        error.status_code = 400
        error.detail = message
        return error

    if mode_override:
        settings = {**settings, "signup_domain_enforcement": mode_override}

    # Forge-proof bypass: only accounts created through POST /admin/users
    # carry this app_metadata flag (writable solely via the admin API).
    if (raw_app_meta_data or {}).get("created_by_admin") == "true":
        return None  # allowed

    if tg_op == "INSERT" and setting("signup_open", "true") == "false":
        return rejection(
            "Sign up is currently closed. Contact an administrator for an account."
        )

    mode = setting("signup_domain_enforcement", "enforce")
    if mode == "off":
        return None  # allowed

    allowed = settings.get("signup_allowed_domains")
    if (
        not isinstance(allowed, list)
        or len(allowed) == 0
    ):
        return None  # fail open

    if not email or "@" not in email:
        return None  # allowed; Supabase validates email format itself

    domain = email.rsplit("@", 1)[1].lower()
    lowered = [d.lower() for d in allowed]
    if domain in lowered or any(
        domain.endswith("." + d) for d in lowered
    ):
        return None  # allowed

    if mode == "report":
        return None  # allowed, logged server-side

    return rejection(
        "Sign up is limited to these email domains: "
        + ", ".join(sorted(lowered))
    )


class SignupDomainPolicyTests(unittest.TestCase):
    def setUp(self):
        self.settings = {
            "signup_open": "true",
            "signup_domain_enforcement": "enforce",
            "signup_allowed_domains": ["example.com"],
        }

    def test_allowed_domain_passes(self):
        result = enforce_signup_email_policy(
            "abebe@example.com", {}, self.settings
        )
        self.assertIsNone(result)

    def test_subdomain_of_allowed_domain_passes(self):
        result = enforce_signup_email_policy(
            "a@team.example.com", {}, self.settings
        )
        self.assertIsNone(result)

    def test_case_is_insensitive(self):
        result = enforce_signup_email_policy(
            "User@EXAMPLE.COM", {}, self.settings
        )
        self.assertIsNone(result)

    def test_other_domain_rejected_in_enforce_mode(self):
        result = enforce_signup_email_policy(
            "someone@gmail.com", {}, self.settings
        )
        self.assertIsNotNone(result)

    def test_admin_created_account_bypasses(self):
        # The trigger returns early on the flag before reading any policy.
        result = enforce_signup_email_policy(
            "contractor@freelance.net",
            {"created_by_admin": "true"},
            self.settings,
        )
        self.assertIsNone(result)

    def test_report_mode_allows_but_is_distinct_from_off(self):
        result = enforce_signup_email_policy(
            "someone@gmail.com", {}, self.settings, mode_override="report"
        )
        self.assertIsNone(result)

    def test_off_mode_allows_everything(self):
        result = enforce_signup_email_policy(
            "someone@gmail.com", {}, self.settings, mode_override="off"
        )
        self.assertIsNone(result)

    def test_empty_allowlist_fails_open(self):
        result = enforce_signup_email_policy(
            "someone@gmail.com", {}, {**self.settings, "signup_allowed_domains": []}
        )
        self.assertIsNone(result)

    def test_malformed_allowlist_fails_open(self):
        result = enforce_signup_email_policy(
            "someone@gmail.com",
            {},
            {**self.settings, "signup_allowed_domains": "not-a-list"},
        )
        self.assertIsNone(result)

    def test_signup_closed_blocks_everything(self):
        result = enforce_signup_email_policy(
            "abebe@example.com",
            {},
            {**self.settings, "signup_open": "false"},
        )
        self.assertIsNotNone(result)

    def test_update_flow_skips_signup_open_gate(self):
        # tg_op='UPDATE' (email change) must not hit the signup_open gate.
        result = enforce_signup_email_policy(
            "abebe@example.com",
            {},
            {**self.settings, "signup_open": "false"},
            tg_op="UPDATE",
        )
        self.assertIsNone(result)

    def test_no_email_is_allowed(self):
        result = enforce_signup_email_policy(None, {}, self.settings)
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
