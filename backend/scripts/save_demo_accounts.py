"""Choose the two demo accounts and save their starting state.

    python scripts/save_demo_accounts.py

Run it after import_fake_employees.py. It writes demo_accounts.json, which the
/demo/start route uses to put the accounts back for every visitor.
"""
from __future__ import annotations

import json

from skill_gap_system.api.routers.demo import CHILD_TABLES, SNAPSHOT
from skill_gap_system.config import Settings
from skill_gap_system.supabase_store import create_service_client

EMPLOYEE_EMAIL = "employee060@example.com"
LND = {"email": "training.team@example.com", "full_name": "Selam Worku"}


def main() -> None:
    settings = Settings()
    client = create_service_client(
        settings.supabase_url, settings.supabase_service_role_key
    )
    table = client.table

    def find(email):
        rows = table("employees").select("*").eq("email", email).execute().data
        return rows[0] if rows else None

    if not find(LND["email"]):
        client.auth.admin.create_user(
            {
                "email": LND["email"],
                "password": settings.demo_employee_password,
                "email_confirm": True,
                "user_metadata": {"full_name": LND["full_name"]},
            }
        )
        table("employees").update(
            {"user_type": "lnd", "full_name": LND["full_name"]}
        ).eq("email", LND["email"]).execute()

    accounts = {}
    for role, email in (("employee", EMPLOYEE_EMAIL), ("lnd", LND["email"])):
        employee = find(email)
        rows = {
            name: table(name).select("*").eq("employee_id", employee["id"]).execute().data
            for name in CHILD_TABLES
        }
        accounts[role] = {"employee": employee, "rows": rows}
        print(role, employee["full_name"], employee["user_type"],
              {k: len(v) for k, v in rows.items() if v})
    SNAPSHOT.write_text(json.dumps(accounts, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
