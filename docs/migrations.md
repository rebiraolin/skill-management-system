# Database Migrations

This project talks to a **Supabase** Postgres database. Schema changes are
plain SQL files in the repository root, applied by hand through Supabase's
SQL editor (or `psql`) — there is no Alembic/ORM migration chain here.

> An earlier version of this document described an Alembic workflow in
> `backend/alembic/`. That directory never existed in this repository; the
> description was left over from another project. This file now documents
> what the repo actually does.

## The Workflow

```
edit the schema → add/extend a root-level supabase_*.sql file → apply it
```

### 1. Write the SQL

Create or extend a root-level `supabase_<topic>.sql` file. Every file must be
**safe to rerun** (idempotent): `create table if not exists`,
`drop ... if exists` before `create ...`, `grant`s repeated on every run.

### 2. Apply it

Open Supabase → **SQL Editor** → paste the file → run. The order in
`SETUP.md` ("Configure Supabase") is the canonical list for a fresh project;
add new files to that list.

### 3. Keep RLS and GRANT in step

RLS policies and `GRANT`s are independent: a migration with correct policies
but no grant applies cleanly and then fails at runtime with
`permission denied for table` (42501) for every query. The pattern every new
table follows (see `supabase_plan_selections.sql` for a complete example):

1. `create table ...`
2. `create index ...` (if useful)
3. `updated_at` trigger via the shared `public.set_updated_at()` function
4. `alter table ... enable row level security`
5. `revoke all on table ... from anon`
6. `grant <ops> on table ... to authenticated` (and `all` to `service_role`)
7. `drop policy if exists ...` + `create policy ...`

Then test the table end-to-end **with a real authenticated user** — reading
the SQL is not sufficient.

## Which file owns what

| File | Owns |
|---|---|
| `supabase_schema.sql` | Core schema, helper functions, base RLS, Auth trigger |
| `supabase_resume_upload.sql` | Private document storage + upload RLS |
| `supabase_profile_details.sql` / `supabase_profile_extras.sql` | Employee profile tables |
| `supabase_aspects.sql` | Aspect (contextual skill) tables |
| `supabase_plan_selections.sql` | Per-employee stack/plan selection |
| `supabase_profile_rls_fix.sql` | RLS corrections for the profile tables |
| `supabase_demo_mode.sql` | Demo mode: `employees.demo_view_as`, its security trigger guard, and the `demo_mode` setting |
| `supabase_demo_mode_revert.sql` | Undoes the demo-mode file (restore trigger → drop column → delete setting) |
| `supabase_onboarding.sql` | Account-level onboarding flags: `employees.onboarding_completed` / `onboarding_checklist_dismissed` |
