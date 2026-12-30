begin;

create extension if not exists pgcrypto;

create table if not exists public.employee_certifications (
  id uuid primary key default gen_random_uuid(),
  employee_id uuid not null references public.employees(id) on delete cascade,
  name text not null,
  issuer text,
  issue_date date,
  expiry_date date,
  credential_id text,
  credential_url text,
  sort_order integer not null default 0,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint employee_certifications_date_order check (
    expiry_date is null or issue_date is null or expiry_date >= issue_date
  )
);

create table if not exists public.employee_publications (
  id uuid primary key default gen_random_uuid(),
  employee_id uuid not null references public.employees(id) on delete cascade,
  title text not null,
  publisher text,
  publication_date date,
  url text,
  summary text,
  sort_order integer not null default 0,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.employee_awards (
  id uuid primary key default gen_random_uuid(),
  employee_id uuid not null references public.employees(id) on delete cascade,
  title text not null,
  issuer text,
  date date,
  description text,
  sort_order integer not null default 0,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.employee_achievements (
  id uuid primary key default gen_random_uuid(),
  employee_id uuid not null references public.employees(id) on delete cascade,
  title text not null,
  description text,
  context text,
  date date,
  sort_order integer not null default 0,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- Upgrade older versions of these tables instead of assuming CREATE TABLE
-- supplied every field. This keeps the migration safe to rerun.
alter table public.employee_certifications
  add column if not exists issuer text,
  add column if not exists issue_date date,
  add column if not exists expiry_date date,
  add column if not exists credential_id text,
  add column if not exists credential_url text,
  add column if not exists sort_order integer not null default 0,
  add column if not exists created_at timestamptz not null default now(),
  add column if not exists updated_at timestamptz not null default now();

alter table public.employee_publications
  add column if not exists publisher text,
  add column if not exists publication_date date,
  add column if not exists url text,
  add column if not exists summary text,
  add column if not exists sort_order integer not null default 0,
  add column if not exists created_at timestamptz not null default now(),
  add column if not exists updated_at timestamptz not null default now();

alter table public.employee_awards
  add column if not exists issuer text,
  add column if not exists date date,
  add column if not exists description text,
  add column if not exists sort_order integer not null default 0,
  add column if not exists created_at timestamptz not null default now(),
  add column if not exists updated_at timestamptz not null default now();

alter table public.employee_achievements
  add column if not exists description text,
  add column if not exists context text,
  add column if not exists date date,
  add column if not exists sort_order integer not null default 0,
  add column if not exists created_at timestamptz not null default now(),
  add column if not exists updated_at timestamptz not null default now();

create index if not exists employee_certifications_employee_idx
  on public.employee_certifications(employee_id, issue_date desc, sort_order);
create index if not exists employee_publications_employee_idx
  on public.employee_publications(employee_id, publication_date desc, sort_order);
create index if not exists employee_awards_employee_idx
  on public.employee_awards(employee_id, date desc, sort_order);
create index if not exists employee_achievements_employee_idx
  on public.employee_achievements(employee_id, date desc, sort_order);

drop trigger if exists trg_employee_certifications_updated_at on public.employee_certifications;
create trigger trg_employee_certifications_updated_at
before update on public.employee_certifications
for each row execute function public.set_updated_at();

drop trigger if exists trg_employee_publications_updated_at on public.employee_publications;
create trigger trg_employee_publications_updated_at
before update on public.employee_publications
for each row execute function public.set_updated_at();

drop trigger if exists trg_employee_awards_updated_at on public.employee_awards;
create trigger trg_employee_awards_updated_at
before update on public.employee_awards
for each row execute function public.set_updated_at();

drop trigger if exists trg_employee_achievements_updated_at on public.employee_achievements;
create trigger trg_employee_achievements_updated_at
before update on public.employee_achievements
for each row execute function public.set_updated_at();

alter table public.employee_certifications enable row level security;
alter table public.employee_publications enable row level security;
alter table public.employee_awards enable row level security;
alter table public.employee_achievements enable row level security;

revoke all on table public.employee_certifications from anon;
revoke all on table public.employee_publications from anon;
revoke all on table public.employee_awards from anon;
revoke all on table public.employee_achievements from anon;

grant select, insert, update, delete on table public.employee_certifications to authenticated;
grant select, insert, update, delete on table public.employee_publications to authenticated;
grant select, insert, update, delete on table public.employee_awards to authenticated;
grant select, insert, update, delete on table public.employee_achievements to authenticated;

grant all privileges on table public.employee_certifications to service_role;
grant all privileges on table public.employee_publications to service_role;
grant all privileges on table public.employee_awards to service_role;
grant all privileges on table public.employee_achievements to service_role;

drop policy if exists employee_certifications_owner_admin_all on public.employee_certifications;
create policy employee_certifications_owner_admin_all
on public.employee_certifications for all to authenticated
using (employee_id = (select auth.uid()) or (select public.is_admin()))
with check (employee_id = (select auth.uid()) or (select public.is_admin()));

drop policy if exists employee_publications_owner_admin_all on public.employee_publications;
create policy employee_publications_owner_admin_all
on public.employee_publications for all to authenticated
using (employee_id = (select auth.uid()) or (select public.is_admin()))
with check (employee_id = (select auth.uid()) or (select public.is_admin()));

drop policy if exists employee_awards_owner_admin_all on public.employee_awards;
create policy employee_awards_owner_admin_all
on public.employee_awards for all to authenticated
using (employee_id = (select auth.uid()) or (select public.is_admin()))
with check (employee_id = (select auth.uid()) or (select public.is_admin()));

drop policy if exists employee_achievements_owner_admin_all on public.employee_achievements;
create policy employee_achievements_owner_admin_all
on public.employee_achievements for all to authenticated
using (employee_id = (select auth.uid()) or (select public.is_admin()))
with check (employee_id = (select auth.uid()) or (select public.is_admin()));

commit;
