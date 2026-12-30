"""The public demo must stay off by default and never leak its password."""
import json
import unittest
from unittest.mock import MagicMock, patch

from fastapi import HTTPException

from skill_gap_system.api.routers import demo
from skill_gap_system.config import Settings

ON = Settings(public_demo=True, demo_employee_password="server-only")
OFF = Settings(public_demo=False, demo_employee_password="server-only")
SESSION = {"access_token": "a", "refresh_token": "r"}


class PublicDemoTests(unittest.TestCase):
    def start(self, role, settings, client):
        return demo.start_demo(demo.DemoStart(role=role), client, settings, None)

    def test_off_means_not_found_and_nothing_touched(self):
        client = MagicMock()
        with self.assertRaises(HTTPException) as ctx:
            self.start("employee", OFF, client)
        self.assertEqual(ctx.exception.status_code, 404)
        client.table.assert_not_called()

    def test_start_restores_the_account_without_logging_others_out(self):
        client = MagicMock()
        with patch.object(demo, "sign_in", return_value=SESSION):
            self.assertEqual(self.start("employee", ON, client), SESSION)
        client.table.assert_any_call("employee_skills")
        client.auth.admin.update_user_by_id.assert_not_called()

    def test_broken_login_is_repaired_once(self):
        client = MagicMock()
        with patch.object(demo, "sign_in", side_effect=[None, SESSION]):
            self.assertEqual(self.start("employee", ON, client), SESSION)
        user_id, changes = client.auth.admin.update_user_by_id.call_args.args
        self.assertEqual(user_id, demo.saved_accounts()["employee"]["employee"]["id"])
        self.assertEqual(changes["app_metadata"], {"public_demo": True})

    def test_account_without_the_demo_mark_gets_no_session(self):
        reply = MagicMock(status_code=200)
        reply.json.return_value = {**SESSION, "user": {"app_metadata": {}}}
        with patch.object(demo.httpx, "post", return_value=reply):
            self.assertIsNone(demo.sign_in(ON, "a@example.com", "x"))

    def test_failure_does_not_reveal_the_reason(self):
        with patch.object(demo, "sign_in", side_effect=RuntimeError("server-only")):
            with self.assertRaises(HTTPException) as ctx:
                self.start("lnd", ON, MagicMock())
        self.assertNotIn("server-only", ctx.exception.detail)

    def test_accounts_are_made_up_and_never_admin(self):
        accounts = demo.saved_accounts()
        self.assertNotIn("password", json.dumps(accounts).lower())
        for role, account in accounts.items():
            self.assertEqual(account["employee"]["user_type"], role)
            self.assertTrue(account["employee"]["email"].endswith("@example.com"))


if __name__ == "__main__":
    unittest.main()
