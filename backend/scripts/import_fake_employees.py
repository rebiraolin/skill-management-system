"""Import fake employee data from JSON file into Supabase database.

This script:
1. Creates Supabase Auth users for each employee
2. Creates employee profiles in the employees table
3. Inserts employee_skills, experience, education, certifications, publications, awards, achievements

Credentials come from backend/.env (SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY),
loaded the same way as the app config (src/skill_gap_system/config.py).

Usage:
    python scripts/import_fake_employees.py            # import only
    python scripts/import_fake_employees.py --wipe     # delete previous
        fake-employee rows (scoped to the emails in the JSON) first, then
        import. Prompts for confirmation unless --yes is also passed.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from supabase import create_client
from supabase.client import ClientOptions

# backend/ folder; same anchor as src/skill_gap_system/config.py so the
# scripts pick up the same .env no matter the working directory.
REPO_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(dotenv_path=REPO_ROOT / ".env", override=False)

import os  # noqa: E402  (must come after load_dotenv)

SUPABASE_URL = os.environ.get("SUPABASE_URL", "")
SUPABASE_SERVICE_ROLE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY:
    sys.exit(
        "Missing SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY. "
        f"Set them in {REPO_ROOT / '.env'} (see .env.example) and retry."
    )

INPUT_FILE = Path(__file__).resolve().parents[1] / "data" / "fake_employees.json"

BATCH_SIZE = 50

# Child tables keyed by employee_id (auth user id); delete these before the
# profiles and the auth users themselves. Order matters only for readability
# — no FK enforces delete order here, but children-first is safest.
EMPLOYEE_TABLES = (
    "employee_achievements",
    "employee_awards",
    "employee_publications",
    "employee_certifications",
    "employee_education",
    "employee_experience",
    "employee_skills",
    "employees",
)


def get_supabase_client():
    return create_client(
        SUPABASE_URL,
        SUPABASE_SERVICE_ROLE_KEY,
        options=ClientOptions(
            postgrest_client_timeout=30,
            storage_client_timeout=30,
            schema="public",
        ),
    )


def load_employee_data() -> dict[str, Any]:
    with open(INPUT_FILE, "r") as f:
        return json.load(f)


def list_all_auth_users(client) -> list[tuple[str, str]]:
    """List every auth user as (email, id) pairs.

    supabase-py versions disagree on the return shape of list_users():
    some wrap it in an object with `.users`, some return a bare list,
    some a dict. Normalize all three and paginate until exhausted."""
    users: list = []
    page = 1
    while True:
        try:
            resp = client.auth.admin.list_users(page=page, per_page=200)
        except TypeError:
            # Older supabase-py: list_users() takes no arguments.
            resp = client.auth.admin.list_users()
            page = 0  # single shot; no pagination possible
        batch = getattr(resp, "users", None)
        if batch is None and isinstance(resp, dict):
            batch = resp.get("users", [])
        elif batch is None and isinstance(resp, list):
            batch = resp
        if not batch:
            break
        users.extend(batch)
        if page == 0 or len(batch) < 200:
            break
        page += 1

    pairs = []
    for user in users:
        email = getattr(user, "email", None)
        user_id = getattr(user, "id", None)
        if email is None and isinstance(user, dict):
            email, user_id = user.get("email"), user.get("id")
        if email and user_id:
            pairs.append((email, user_id))
    return pairs


def create_auth_users(client, employees: list[dict[str, Any]]) -> dict[str, str]:
    """Create Supabase Auth users and return mapping of email -> user_id."""
    print(f"Creating {len(employees)} auth users...")
    email_to_id = {}
    
    for i, emp in enumerate(employees):
        email = emp["email"]
        password = emp["password"]
        full_name = emp["full_name"]
        
        try:
            # Create user via admin API
            response = client.auth.admin.create_user({
                "email": email,
                "password": password,
                "email_confirm": True,
                "user_metadata": {
                    "full_name": full_name,
                }
            })
            
            if response.user:
                user_id = response.user.id
                email_to_id[email] = user_id
                print(f"  [{i+1}/{len(employees)}] Created user: {email} -> {user_id}")
            else:
                print(f"  [{i+1}/{len(employees)}] Failed to create user: {email}")
                
        except Exception as e:
            # Check if user already exists
            if "already registered" in str(e).lower() or "already exists" in str(e).lower():
                # Try to get existing user
                try:
                    for existing_email, user_id in list_all_auth_users(client):
                        if existing_email == email:
                            email_to_id[email] = user_id
                            print(f"  [{i+1}/{len(employees)}] User already exists: {email} -> {user_id}")
                            break
                except Exception:
                    print(f"  [{i+1}/{len(employees)}] Error checking existing user: {email}: {e}")
            else:
                print(f"  [{i+1}/{len(employees)}] Error creating user {email}: {e}")
        
        # Small delay to avoid rate limiting
        time.sleep(0.1)
    
    print(f"Successfully created/found {len(email_to_id)} users")
    return email_to_id


def upsert_employees(client, employees: list[dict[str, Any]], email_to_id: dict[str, str]) -> int:
    """Upsert employee profiles."""
    print("Upserting employee profiles...")
    rows = []
    
    for emp in employees:
        email = emp["email"]
        user_id = email_to_id.get(email)
        if not user_id:
            print(f"  Skipping {email}: no auth user ID")
            continue
        
        rows.append({
            "id": user_id,
            "full_name": emp["full_name"],
            "email": email,
            "user_type": emp["user_type"],
            "target_role_id": emp["target_role_id"],
            "bio": emp.get("bio"),
            "location": emp.get("location"),
            "linkedin_url": emp.get("linkedin_url"),
        })
    
    if rows:
        for i in range(0, len(rows), BATCH_SIZE):
            batch = rows[i:i+BATCH_SIZE]
            client.table("employees").upsert(batch, on_conflict="id").execute()
            print(f"  Upserted batch {i//BATCH_SIZE + 1}: {len(batch)} employees")
    
    return len(rows)


def upsert_employee_skills(client, employees: list[dict[str, Any]], email_to_id: dict[str, str], skill_key_to_id: dict[str, str]) -> int:
    """Upsert employee skills."""
    print("Upserting employee skills...")
    rows = []
    
    for emp in employees:
        email = emp["email"]
        user_id = email_to_id.get(email)
        if not user_id:
            continue
        
        for skill in emp.get("skills", []):
            skill_key = skill["skill_key"]
            skill_id = skill_key_to_id.get(skill_key)
            if not skill_id:
                continue
            
            rows.append({
                "employee_id": user_id,
                "skill_id": skill_id,
                "level": skill["level"],
                "source": skill["source"],
            })
    
    if rows:
        for i in range(0, len(rows), BATCH_SIZE):
            batch = rows[i:i+BATCH_SIZE]
            client.table("employee_skills").upsert(batch, on_conflict="employee_id,skill_id").execute()
            print(f"  Upserted batch {i//BATCH_SIZE + 1}: {len(batch)} skills")
    
    return len(rows)


def insert_employee_experience(client, employees: list[dict[str, Any]], email_to_id: dict[str, str]) -> int:
    """Insert employee experience."""
    print("Inserting employee experience...")
    rows = []
    
    for emp in employees:
        email = emp["email"]
        user_id = email_to_id.get(email)
        if not user_id:
            continue
        
        for exp in emp.get("experience", []):
            s, t = exp.get("start_date"), exp.get("end_date")
            if s and t and t < s:
                print(f"  SKIP bad experience dates for {email}: {s} > {t}")
                continue
            rows.append({
                "employee_id": user_id,
                "company": exp["company"],
                "job_title": exp["job_title"],
                "start_date": exp["start_date"],
                "end_date": exp["end_date"],
                "description": exp.get("description"),
                "sort_order": exp.get("sort_order", 0),
            })
    
    if rows:
        for i in range(0, len(rows), BATCH_SIZE):
            batch = rows[i:i+BATCH_SIZE]
            client.table("employee_experience").insert(batch).execute()
            print(f"  Inserted batch {i//BATCH_SIZE + 1}: {len(batch)} experience entries")
    
    return len(rows)


def insert_employee_education(client, employees: list[dict[str, Any]], email_to_id: dict[str, str]) -> int:
    """Insert employee education."""
    print("Inserting employee education...")
    rows = []
    
    for emp in employees:
        email = emp["email"]
        user_id = email_to_id.get(email)
        if not user_id:
            continue
        
        for edu in emp.get("education", []):
            rows.append({
                "employee_id": user_id,
                "institution": edu["institution"],
                "degree": edu.get("degree"),
                "field_of_study": edu.get("field_of_study"),
                "start_date": edu.get("start_date"),
                "sort_order": edu.get("sort_order", 0),
            })
    
    if rows:
        for i in range(0, len(rows), BATCH_SIZE):
            batch = rows[i:i+BATCH_SIZE]
            client.table("employee_education").insert(batch).execute()
            print(f"  Inserted batch {i//BATCH_SIZE + 1}: {len(batch)} education entries")
    
    return len(rows)


def insert_employee_certifications(client, employees: list[dict[str, Any]], email_to_id: dict[str, str]) -> int:
    """Insert employee certifications."""
    print("Inserting employee certifications...")
    rows = []
    
    for emp in employees:
        email = emp["email"]
        user_id = email_to_id.get(email)
        if not user_id:
            continue
        
        for cert in emp.get("certifications", []):
            s, t = cert.get("issue_date"), cert.get("expiry_date")
            if s and t and t < s:
                print(f"  SKIP bad cert dates for {email}: {s} > {t}")
                continue
            rows.append({
                "employee_id": user_id,
                "name": cert["name"],
                "issuer": cert.get("issuer"),
                "issue_date": cert.get("issue_date"),
                "expiry_date": cert.get("expiry_date"),
                "credential_id": cert.get("credential_id"),
                "credential_url": cert.get("credential_url"),
                "sort_order": cert.get("sort_order", 0),
            })
    
    if rows:
        for i in range(0, len(rows), BATCH_SIZE):
            batch = rows[i:i+BATCH_SIZE]
            client.table("employee_certifications").insert(batch).execute()
            print(f"  Inserted batch {i//BATCH_SIZE + 1}: {len(batch)} certifications")
    
    return len(rows)


def insert_employee_publications(client, employees: list[dict[str, Any]], email_to_id: dict[str, str]) -> int:
    """Insert employee publications."""
    print("Inserting employee publications...")
    rows = []
    
    for emp in employees:
        email = emp["email"]
        user_id = email_to_id.get(email)
        if not user_id:
            continue
        
        for pub in emp.get("publications", []):
            rows.append({
                "employee_id": user_id,
                "title": pub["title"],
                "publisher": pub.get("publisher"),
                "publication_date": pub.get("publication_date"),
                "url": pub.get("url"),
                "summary": pub.get("summary"),
                "sort_order": pub.get("sort_order", 0),
            })
    
    if rows:
        for i in range(0, len(rows), BATCH_SIZE):
            batch = rows[i:i+BATCH_SIZE]
            client.table("employee_publications").insert(batch).execute()
            print(f"  Inserted batch {i//BATCH_SIZE + 1}: {len(batch)} publications")
    
    return len(rows)


def insert_employee_awards(client, employees: list[dict[str, Any]], email_to_id: dict[str, str]) -> int:
    """Insert employee awards."""
    print("Inserting employee awards...")
    rows = []
    
    for emp in employees:
        email = emp["email"]
        user_id = email_to_id.get(email)
        if not user_id:
            continue
        
        for award in emp.get("awards", []):
            rows.append({
                "employee_id": user_id,
                "title": award["title"],
                "issuer": award.get("issuer"),
                "date": award.get("date"),
                "description": award.get("description"),
                "sort_order": award.get("sort_order", 0),
            })
    
    if rows:
        for i in range(0, len(rows), BATCH_SIZE):
            batch = rows[i:i+BATCH_SIZE]
            client.table("employee_awards").insert(batch).execute()
            print(f"  Inserted batch {i//BATCH_SIZE + 1}: {len(batch)} awards")
    
    return len(rows)


def insert_employee_achievements(client, employees: list[dict[str, Any]], email_to_id: dict[str, str]) -> int:
    """Insert employee achievements."""
    print("Inserting employee achievements...")
    rows = []
    
    for emp in employees:
        email = emp["email"]
        user_id = email_to_id.get(email)
        if not user_id:
            continue
        
        for ach in emp.get("achievements", []):
            rows.append({
                "employee_id": user_id,
                "title": ach["title"],
                "description": ach.get("description"),
                "context": ach.get("context"),
                "date": ach.get("date"),
                "sort_order": ach.get("sort_order", 0),
            })
    
    if rows:
        for i in range(0, len(rows), BATCH_SIZE):
            batch = rows[i:i+BATCH_SIZE]
            client.table("employee_achievements").insert(batch).execute()
            print(f"  Inserted batch {i//BATCH_SIZE + 1}: {len(batch)} achievements")
    
    return len(rows)


def wipe_fake_employees(client, employees: list[dict[str, Any]]) -> int:
    """Delete rows belonging to the fake-employee emails from every
    employee-scoped table plus their Supabase Auth users.

    Scoped strictly to the emails in the JSON (employee*@example.com), so
    real accounts are never touched. Returns the number of auth users
    removed."""
    emails = {emp["email"] for emp in employees}
    print(f"Wiping existing fake-employee data for {len(emails)} emails...")

    # Resolve user ids from Auth (source of truth for employee_id keys).
    existing = list_all_auth_users(client)
    user_ids = [user_id for email, user_id in existing if email in emails]
    print(f"  Found {len(user_ids)} existing auth users to remove")

    # Delete child rows in batches by employee_id.
    for table in EMPLOYEE_TABLES:
        removed = 0
        for i in range(0, len(user_ids), BATCH_SIZE):
            batch = user_ids[i:i + BATCH_SIZE]
            client.table(table).delete().in_("employee_id" if table != "employees" else "id", batch).execute()
            removed += len(batch)
        print(f"  {table}: deleted rows for {removed} users")

    # Delete the auth users last.
    for user_id in user_ids:
        client.auth.admin.delete_user(user_id)
        time.sleep(0.05)
    print(f"  auth.users: deleted {len(user_ids)} users")
    return len(user_ids)


def main():
    print("=" * 60)
    print("Importing fake employee data into Supabase")
    print("=" * 60)

    # Flags: --wipe deletes previous fake-employee rows before importing,
    # --yes skips the confirmation prompt (for CI / scripted runs).
    wipe = "--wipe" in sys.argv
    assume_yes = "--yes" in sys.argv

    # Load data
    data = load_employee_data()
    employees = data["employees"]
    print(f"Loaded {len(employees)} employees from {INPUT_FILE}")
    print(f"Default password: {data['default_password']}")
    print()

    # Get client
    client = get_supabase_client()

    if wipe:
        if not assume_yes:
            answer = input(
                f"Delete existing fake-employee rows for {len(employees)} "
                "emails from the DB? Type 'yes' to continue: "
            )
            if answer.strip().lower() != "yes":
                print("Aborted (nothing deleted).")
                sys.exit(1)
        wipe_fake_employees(client, employees)
        print()

    
    # Fetch skill key to ID mapping
    print("Fetching skills mapping...")
    skills = client.table("skills").select("id,skill_key").execute()
    skill_key_to_id = {row["skill_key"]: row["id"] for row in skills.data}
    print(f"  Found {len(skill_key_to_id)} skills")
    
    # Step 1: Create auth users
    email_to_id = create_auth_users(client, employees)
    print()
    
    if not email_to_id:
        print("ERROR: No auth users created. Exiting.")
        sys.exit(1)
    
    # Step 2: Upsert employee profiles
    upsert_employees(client, employees, email_to_id)
    print()
    
    # Step 3: Upsert employee skills
    upsert_employee_skills(client, employees, email_to_id, skill_key_to_id)
    print()
    
    # Step 4: Insert experience
    insert_employee_experience(client, employees, email_to_id)
    print()
    
    # Step 5: Insert education
    insert_employee_education(client, employees, email_to_id)
    print()
    
    # Step 6: Insert certifications
    insert_employee_certifications(client, employees, email_to_id)
    print()
    
    # Step 7: Insert publications
    insert_employee_publications(client, employees, email_to_id)
    print()
    
    # Step 8: Insert awards
    insert_employee_awards(client, employees, email_to_id)
    print()
    
    # Step 9: Insert achievements
    insert_employee_achievements(client, employees, email_to_id)
    print()
    
    print("=" * 60)
    print("Import complete!")
    print("=" * 60)
    print(f"All employees can login with password: {data['default_password']}")


if __name__ == "__main__":
    main()