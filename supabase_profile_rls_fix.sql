-- Repair script for the error:
--   'Unable to save award: column "role" does not exist.'
--
-- The application code never writes a "role" column on employee_awards, so
-- this error means the live database holds a stale object referencing a
-- dropped "role" column. The two usual suspects:
--   1. An RLS policy or trigger created against an older draft of a
--      profile-detail table that HAD a "role" column.
--   2. (Most likely) A stale draft of the SECURITY DEFINER helpers
--      current_user_type()/is_admin()/is_lnd() that reads employees.role
--      instead of employees.user_type. Every owner-or-admin policy calls
--      is_admin(), so a stale function breaks INSERT/UPDATE on ALL profile
--      tables at policy-evaluation time - even though the tables
--      themselves are fine.
--
-- This script rebuilds the helper functions, the policies and the triggers
-- on all profile-detail tables, makes sure every column the app uses
-- exists, and reloads the PostgREST schema cache. Safe to run more than
-- once.
--
-- Run in the Supabase SQL Editor as the postgres role.

begin;

create extension if not exists pgcrypto;

-- ---------------------------------------------------------------------------
-- 1. Make sure every column the app writes actually exists (no-op when the
--    tables are current).
-- ---------------------------------------------------------------------------

alter table public.employee_experience
  add column if not exists company text,
  add column if not exists job_title text,
  add column if not exists start_date date,
  add column if not exists end_date date,
  add column if not exists description text,
  add column if not exists sort_order integer not null default 0,
  add column if not exists created_at timestamptz not null default now(),
  add column if not exists updated_at timestamptz not null default now();

alter table public.employee_education
  add column if not exists institution text,
  add column if not exists degree text,
  add column if not exists field_of_study text,
  add column if not exists start_date date,
  add column if not exists end_date date,
  add column if not exists sort_order integer not null default 0,
  add column if not exists created_at timestamptz not null default now(),
  add column if not exists updated_at timestamptz not null default now();

alter table public.employee_certifications
  add column if not exists name text,
  add column if not exists issuer text,
  add column if not exists issue_date date,
  add column if not exists expiry_date date,
  add column if not exists credential_id text,
  add column if not exists credential_url text,
  add column if not exists sort_order integer not null default 0,
  add column if not exists created_at timestamptz not null default now(),
  add column if not exists updated_at timestamptz not null default now();

alter table public.employee_publications
  add column if not exists title text,
  add column if not exists publisher text,
  add column if not exists publication_date date,
  add column if not exists url text,
  add column if not exists summary text,
  add column if not exists sort_order integer not null default 0,
  add column if not exists created_at timestamptz not null default now(),
  add column if not exists updated_at timestamptz not null default now();

alter table public.employee_awards
  add column if not exists title text,
  add column if not exists issuer text,
  add column if not exists date date,
  add column if not exists description text,
  add column if not exists sort_order integer not null default 0,
  add column if not exists created_at timestamptz not null default now(),
  add column if not exists updated_at timestamptz not null default now();

alter table public.employee_achievements
  add column if not exists title text,
  add column if not exists description text,
  add column if not exists context text,
  add column if not exists date date,
  add column if not exists sort_order integer not null default 0,
  add column if not exists created_at timestamptz not null default now(),
  add column if not exists updated_at timestamptz not null default now();

-- ---------------------------------------------------------------------------
-- 2. Rebuild the authorization helpers. Every owner-or-admin policy calls
--    is_admin(), which calls current_user_type(). If a stale draft of either
--    function still reads employees.role (an older name for user_type), every
--    policy evaluation fails with 'column "role" does not exist'. Recreating
--    them from the current schema removes that stale body.
-- ---------------------------------------------------------------------------

create or replace function public.current_user_type()
returns text
language sql
stable
security definer
set search_path = ''
as $$
    select e.user_type
    from public.employees as e
    where e.id = (select auth.uid())
$$;

create or replace function public.is_admin()
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
    select coalesce(public.current_user_type() = 'admin', false)
$$;

create or replace function public.is_lnd()
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
    select coalesce(public.current_user_type() = 'lnd', false)
$$;

revoke all on function public.current_user_type() from public, anon;
revoke all on function public.is_admin() from public, anon;
revoke all on function public.is_lnd() from public, anon;
grant execute on function public.current_user_type() to authenticated, service_role;
grant execute on function public.is_admin() to authenticated, service_role;
grant execute on function public.is_lnd() to authenticated, service_role;

-- ---------------------------------------------------------------------------
-- 3. Drop EVERY policy on the profile-detail tables. This removes any stale
--    policy that still references a dropped column (e.g. "role").
-- ---------------------------------------------------------------------------

do $$
declare
  target_tables text[] := array[
    'employee_experience',
    'employee_education',
    'employee_certifications',
    'employee_publications',
    'employee_awards',
    'employee_achievements'
  ];
  t text;
  p record;
begin
  foreach t in array target_tables loop
    for p in
      select policyname from pg_policies
      where schemaname = 'public' and tablename = t
    loop
      execute format('drop policy if exists %I on public.%I', p.policyname, t);
    end loop;
  end loop;
end $$;

-- ---------------------------------------------------------------------------
-- 4. Recreate the correct owner-or-admin policies (same rules the app's
--    schema ships with).
-- ---------------------------------------------------------------------------

drop trigger if exists trg_employee_experience_updated_at on public.employee_experience;
drop trigger if exists employee_experience_set_updated_at on public.employee_experience;
drop trigger if exists trg_employee_education_updated_at on public.employee_education;
drop trigger if exists employee_education_set_updated_at on public.employee_education;
drop trigger if exists trg_employee_certifications_updated_at on public.employee_certifications;
drop trigger if exists trg_employee_publications_updated_at on public.employee_publications;
drop trigger if exists trg_employee_awards_updated_at on public.employee_awards;
drop trigger if exists employee_awards_set_updated_at on public.employee_awards;
drop trigger if exists trg_employee_achievements_updated_at on public.employee_achievements;

create trigger trg_employee_experience_set_updated_at
  before update on public.employee_experience
  for each row execute function public.set_updated_at();
create trigger trg_employee_education_set_updated_at
  before update on public.employee_education
  for each row execute function public.set_updated_at();
create trigger trg_employee_certifications_set_updated_at
  before update on public.employee_certifications
  for each row execute function public.set_updated_at();
create trigger trg_employee_publications_set_updated_at
  before update on public.employee_publications
  for each row execute function public.set_updated_at();
create trigger trg_employee_awards_set_updated_at
  before update on public.employee_awards
  for each row execute function public.set_updated_at();
create trigger trg_employee_achievements_set_updated_at
  before update on public.employee_achievements
  for each row execute function public.set_updated_at();

-- ---------------------------------------------------------------------------
-- 4. Recreate the policies.
-- ---------------------------------------------------------------------------

create policy employee_experience_owner_admin_all on public.employee_experience
  for all to authenticated
  using (employee_id = (select auth.uid()) or (select public.is_admin()))
  with check (employee_id = (select auth.uid()) or (select public.is_admin()));

create policy employee_education_owner_admin_all on public.employee_education
  for all to authenticated
  using (employee_id = (select auth.uid()) or (select public.is_admin()))
  with check (employee_id = (select auth.uid()) or (select public.is_admin()));

create policy employee_certifications_owner_admin_all on public.employee_certifications
  for all to authenticated
  using (employee_id = (select auth.uid()) or (select public.is_admin()))
  with check (employee_id = (select auth.uid()) or (select public.is_admin()));

create policy employee_publications_owner_admin_all on public.employee_publications
  for all to authenticated
  using (employee_id = (select auth.uid()) or (select public.is_admin()))
  with check (employee_id = (select auth.uid()) or (select public.is_admin()));

create policy employee_awards_owner_admin_all on public.employee_awards
  for all to authenticated
  using (employee_id = (select auth.uid()) or (select public.is_admin()))
  with check (employee_id = (select auth.uid()) or (select public.is_admin()));

create policy employee_achievements_owner_admin_all on public.employee_achievements
  for all to authenticated
  using (employee_id = (select auth.uid()) or (select public.is_admin()))
  with check (employee_id = (select auth.uid()) or (select public.is_admin()));

-- ---------------------------------------------------------------------------
-- 5. Grants (harmless if already present).
-- ---------------------------------------------------------------------------

alter table public.employee_experience enable row level security;
alter table public.employee_education enable row level security;
alter table public.employee_certifications enable row level security;
alter table public.employee_publications enable row level security;
alter table public.employee_awards enable row level security;
alter table public.employee_achievements enable row level security;

revoke all on table
  public.employee_experience,
  public.employee_education,
  public.employee_certifications,
  public.employee_publications,
  public.employee_awards,
  public.employee_achievements
from anon;

grant select, insert, update, delete on table
  public.employee_experience,
  public.employee_education,
  public.employee_certifications,
  public.employee_publications,
  public.employee_awards,
  public.employee_achievements
to authenticated;

grant all privileges on table
  public.employee_experience,
  public.employee_education,
  public.employee_certifications,
  public.employee_publications,
  public.employee_awards,
  public.employee_achievements
to service_role;

commit;

-- Force PostgREST to drop its cached table/policy definitions.
notify pgrst, 'reload schema';

-- ---------------------------------------------------------------------------
-- 6. Diagnostics (run these separately if the error ever comes back).
--    They list every object in the live database whose body still mentions
--    a "role" column - the stale object will show up here.
-- ---------------------------------------------------------------------------
--
-- select schemaname, tablename, policyname
-- from pg_policies
-- where schemaname = 'public' and qual ilike '%role%' or with_check ilike '%role%';
--
-- select tgname, pg_get_triggerdef(oid)
-- from pg_trigger
-- where tgrelid in (select oid from pg_class where relnamespace = 'public'::regnamespace)
--   and not tgisinternal
--   and pg_get_triggerdef(oid) ilike '%role%';
--
-- select proname, prosrc
-- from pg_proc
-- where pronamespace = 'public'::regnamespace
--   and (prosrc ilike '%.role%' or prosrc ilike '%role% =%');
