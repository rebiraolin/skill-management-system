-- Employee experience and education for the existing Skill Management schema.
-- Run in the Supabase SQL Editor. Safe to run more than once.

begin;

create table if not exists public.employee_experience (
    id uuid primary key default gen_random_uuid(),
    employee_id uuid not null references public.employees(id) on delete cascade,
    company text not null check (btrim(company) <> ''),
    job_title text not null check (btrim(job_title) <> ''),
    start_date date,
    end_date date,
    description text,
    sort_order integer not null default 0,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    check (end_date is null or start_date is null or end_date >= start_date)
);

create table if not exists public.employee_education (
    id uuid primary key default gen_random_uuid(),
    employee_id uuid not null references public.employees(id) on delete cascade,
    institution text not null check (btrim(institution) <> ''),
    degree text,
    field_of_study text,
    start_date date,
    end_date date,
    sort_order integer not null default 0,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    check (end_date is null or start_date is null or end_date >= start_date)
);

-- CREATE TABLE IF NOT EXISTS does not upgrade a table created by an older
-- schema. Add every field used by this feature before creating indexes or
-- exposing the tables through PostgREST.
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

create index if not exists employee_experience_employee_idx
    on public.employee_experience (employee_id, sort_order, start_date desc);
create index if not exists employee_education_employee_idx
    on public.employee_education (employee_id, sort_order, start_date desc);

drop trigger if exists trg_employee_experience_updated_at on public.employee_experience;
drop trigger if exists employee_experience_set_updated_at on public.employee_experience;
create trigger employee_experience_set_updated_at
before update on public.employee_experience
for each row execute function public.set_updated_at();

drop trigger if exists trg_employee_education_updated_at on public.employee_education;
drop trigger if exists employee_education_set_updated_at on public.employee_education;
create trigger employee_education_set_updated_at
before update on public.employee_education
for each row execute function public.set_updated_at();

alter table public.employee_experience enable row level security;
alter table public.employee_education enable row level security;

revoke all on table public.employee_experience, public.employee_education from anon;
grant select, insert, update, delete on table
    public.employee_experience,
    public.employee_education
to authenticated;
grant all privileges on table
    public.employee_experience,
    public.employee_education
to service_role;

drop policy if exists employee_experience_owner_admin_all on public.employee_experience;
create policy employee_experience_owner_admin_all on public.employee_experience
for all to authenticated
using (
    employee_id = (select auth.uid())
    or (select public.is_admin())
)
with check (
    employee_id = (select auth.uid())
    or (select public.is_admin())
);

drop policy if exists employee_education_owner_admin_all on public.employee_education;
create policy employee_education_owner_admin_all on public.employee_education
for all to authenticated
using (
    employee_id = (select auth.uid())
    or (select public.is_admin())
)
with check (
    employee_id = (select auth.uid())
    or (select public.is_admin())
);

commit;
