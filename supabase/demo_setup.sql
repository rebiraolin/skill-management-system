
-- ===== supabase_schema.sql =====
begin;

create extension if not exists pgcrypto;

-- Core domain tables ---------------------------------------------------------

create table public.skills (
    id uuid primary key default gen_random_uuid(),
    skill_key text not null unique check (btrim(skill_key) <> ''),
    label text not null check (btrim(label) <> ''),
    category text not null check (btrim(category) <> ''),
    created_by uuid references auth.users(id) on delete set null,
    created_at timestamptz not null default now()
);

create table public.skill_links (
    source_skill_id uuid not null references public.skills(id) on delete cascade,
    target_skill_id uuid not null references public.skills(id) on delete cascade,
    kind text not null check (kind in ('requires', 'related')),
    required_level integer not null default 1 check (required_level between 1 and 5),
    created_at timestamptz not null default now(),
    primary key (source_skill_id, target_skill_id),
    check (source_skill_id <> target_skill_id)
);

create table public.documents (
    id uuid primary key default gen_random_uuid(),
    uploaded_by uuid references auth.users(id) on delete set null,
    file_name text not null check (btrim(file_name) <> ''),
    file_type text not null check (file_type in ('resume', 'job_description')),
    storage_path text not null unique check (btrim(storage_path) <> ''),
    mime_type text not null check (btrim(mime_type) <> ''),
    file_size integer not null check (file_size >= 0),
    created_at timestamptz not null default now()
);

create table public.roles (
    id uuid primary key default gen_random_uuid(),
    role_key text not null unique check (btrim(role_key) <> ''),
    name text not null check (btrim(name) <> ''),
    source_document_id uuid references public.documents(id) on delete set null,
    is_active boolean not null default true,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create table public.role_requirements (
    role_id uuid not null references public.roles(id) on delete cascade,
    skill_id uuid not null references public.skills(id) on delete restrict,
    required_level integer not null check (required_level between 1 and 5),
    primary key (role_id, skill_id)
);

create table public.role_alternative_groups (
    id uuid primary key default gen_random_uuid(),
    role_id uuid not null references public.roles(id) on delete cascade,
    group_key text not null check (btrim(group_key) <> ''),
    group_label text not null check (btrim(group_label) <> ''),
    created_at timestamptz not null default now(),
    unique (role_id, group_key)
);

create table public.role_alternative_options (
    id uuid primary key default gen_random_uuid(),
    group_id uuid not null references public.role_alternative_groups(id) on delete cascade,
    label text not null check (btrim(label) <> ''),
    sort_order integer not null default 0 check (sort_order >= 0),
    created_at timestamptz not null default now(),
    unique (group_id, label)
);

create table public.role_alternative_option_skills (
    option_id uuid not null references public.role_alternative_options(id) on delete cascade,
    skill_id uuid not null references public.skills(id) on delete restrict,
    required_level integer not null check (required_level between 1 and 5),
    primary key (option_id, skill_id)
);

create table public.employees (
    id uuid primary key references auth.users(id) on delete cascade,
    full_name text not null default '',
    email text not null,
    user_type text not null default 'employee'
        check (user_type in ('employee', 'lnd', 'admin')),
    target_role_id uuid references public.roles(id) on delete set null,
    resume_document_id uuid references public.documents(id) on delete set null,
    bio text,
    location text,
    linkedin_url text,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create table public.employee_skills (
    employee_id uuid not null references public.employees(id) on delete cascade,
    skill_id uuid not null references public.skills(id) on delete restrict,
    level integer not null check (level between 1 and 5),
    source text not null check (source in ('resume', 'self_assessed', 'cascade')),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    primary key (employee_id, skill_id)
);

create table public.employee_experience (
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

create table public.employee_education (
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

create table public.employee_certifications (
    id uuid primary key default gen_random_uuid(),
    employee_id uuid not null references public.employees(id) on delete cascade,
    name text not null check (btrim(name) <> ''),
    issuer text,
    issue_date date,
    expiry_date date,
    credential_id text,
    credential_url text,
    sort_order integer not null default 0,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    check (expiry_date is null or issue_date is null or expiry_date >= issue_date)
);

create table public.employee_publications (
    id uuid primary key default gen_random_uuid(),
    employee_id uuid not null references public.employees(id) on delete cascade,
    title text not null check (btrim(title) <> ''),
    publisher text,
    publication_date date,
    url text,
    summary text,
    sort_order integer not null default 0,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create table public.employee_awards (
    id uuid primary key default gen_random_uuid(),
    employee_id uuid not null references public.employees(id) on delete cascade,
    title text not null check (btrim(title) <> ''),
    issuer text,
    date date,
    description text,
    sort_order integer not null default 0,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create table public.employee_achievements (
    id uuid primary key default gen_random_uuid(),
    employee_id uuid not null references public.employees(id) on delete cascade,
    title text not null check (btrim(title) <> ''),
    description text,
    context text,
    date date,
    sort_order integer not null default 0,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create table public.llm_parse_jobs (
    id uuid primary key default gen_random_uuid(),
    document_id uuid not null references public.documents(id) on delete cascade,
    parse_type text not null check (parse_type in ('resume', 'job_description')),
    status text not null default 'pending'
        check (status in ('pending', 'processing', 'completed', 'failed')),
    raw_response jsonb,
    parsed_employee_id uuid references public.employees(id) on delete set null,
    parsed_role_id uuid references public.roles(id) on delete set null,
    error_message text,
    created_at timestamptz not null default now()
);

-- Foreign-key indexes --------------------------------------------------------

create index skill_links_target_idx
    on public.skill_links (target_skill_id);
create index documents_uploaded_by_idx
    on public.documents (uploaded_by);
create index roles_source_document_idx
    on public.roles (source_document_id);
create index role_requirements_skill_idx
    on public.role_requirements (skill_id);
create index role_alternative_groups_role_idx
    on public.role_alternative_groups (role_id);
create index role_alternative_options_group_idx
    on public.role_alternative_options (group_id, sort_order);
create index role_alternative_option_skills_skill_idx
    on public.role_alternative_option_skills (skill_id);
create index employees_target_role_idx
    on public.employees (target_role_id);
create index employees_resume_document_idx
    on public.employees (resume_document_id);
create index employee_skills_skill_idx
    on public.employee_skills (skill_id);
create index employee_experience_employee_idx
    on public.employee_experience (employee_id, sort_order, start_date desc);
create index employee_education_employee_idx
    on public.employee_education (employee_id, sort_order, start_date desc);
create index employee_certifications_employee_idx
    on public.employee_certifications (employee_id, issue_date desc, sort_order);
create index employee_publications_employee_idx
    on public.employee_publications (employee_id, publication_date desc, sort_order);
create index employee_awards_employee_idx
    on public.employee_awards (employee_id, date desc, sort_order);
create index employee_achievements_employee_idx
    on public.employee_achievements (employee_id, date desc, sort_order);
create index llm_parse_jobs_document_idx
    on public.llm_parse_jobs (document_id);
create index llm_parse_jobs_status_idx
    on public.llm_parse_jobs (status, created_at);
create index llm_parse_jobs_parsed_employee_idx
    on public.llm_parse_jobs (parsed_employee_id);
create index llm_parse_jobs_parsed_role_idx
    on public.llm_parse_jobs (parsed_role_id);

-- Modification timestamps ---------------------------------------------------

create or replace function public.set_updated_at()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
    new.updated_at := now();
    return new;
end;
$$;

revoke all on function public.set_updated_at() from public;

create trigger roles_set_updated_at
before update on public.roles
for each row execute function public.set_updated_at();

create trigger employees_set_updated_at
before update on public.employees
for each row execute function public.set_updated_at();

create trigger employee_skills_set_updated_at
before update on public.employee_skills
for each row execute function public.set_updated_at();

create trigger employee_experience_set_updated_at
before update on public.employee_experience
for each row execute function public.set_updated_at();

create trigger employee_education_set_updated_at
before update on public.employee_education
for each row execute function public.set_updated_at();

create trigger employee_certifications_set_updated_at
before update on public.employee_certifications
for each row execute function public.set_updated_at();

create trigger employee_publications_set_updated_at
before update on public.employee_publications
for each row execute function public.set_updated_at();

create trigger employee_awards_set_updated_at
before update on public.employee_awards
for each row execute function public.set_updated_at();

create trigger employee_achievements_set_updated_at
before update on public.employee_achievements
for each row execute function public.set_updated_at();

-- Authorization helpers -----------------------------------------------------
-- These SECURITY DEFINER helpers avoid recursive RLS checks on employees.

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

-- Prevent an employee from promoting their own account through the profile
-- UPDATE policy. Admins and trusted service-role operations may change roles.

create or replace function public.protect_employee_security_fields()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
    if (select auth.uid()) is not null
       and not public.is_admin()
       and (
           new.id is distinct from old.id
           or new.email is distinct from old.email
           or new.user_type is distinct from old.user_type
       ) then
        raise exception 'Only an administrator may change employee identity or user type';
    end if;

    return new;
end;
$$;

revoke all on function public.protect_employee_security_fields()
    from public, anon, authenticated;

create trigger employees_protect_security_fields
before update on public.employees
for each row execute function public.protect_employee_security_fields();

-- Auth profile provisioning -------------------------------------------------

create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
    insert into public.employees (id, email, full_name, user_type)
    values (
        new.id,
        coalesce(new.email, ''),
        coalesce(
            nullif(new.raw_user_meta_data ->> 'full_name', ''),
            nullif(new.raw_user_meta_data ->> 'name', ''),
            ''
        ),
        'employee'
    );

    return new;
end;
$$;

revoke all on function public.handle_new_user()
    from public, anon, authenticated;

create trigger on_auth_user_created
after insert on auth.users
for each row execute function public.handle_new_user();

-- Row Level Security --------------------------------------------------------

alter table public.skills enable row level security;
alter table public.skill_links enable row level security;
alter table public.documents enable row level security;
alter table public.roles enable row level security;
alter table public.role_requirements enable row level security;
alter table public.role_alternative_groups enable row level security;
alter table public.role_alternative_options enable row level security;
alter table public.role_alternative_option_skills enable row level security;
alter table public.employees enable row level security;
alter table public.employee_skills enable row level security;
alter table public.employee_experience enable row level security;
alter table public.employee_education enable row level security;
alter table public.employee_certifications enable row level security;
alter table public.employee_publications enable row level security;
alter table public.employee_awards enable row level security;
alter table public.employee_achievements enable row level security;
alter table public.llm_parse_jobs enable row level security;

-- API privileges are intentionally broad for authenticated users; the RLS
-- policies below decide which rows and operations each user type may access.
revoke all on table
    public.skills,
    public.skill_links,
    public.documents,
    public.roles,
    public.role_requirements,
    public.role_alternative_groups,
    public.role_alternative_options,
    public.role_alternative_option_skills,
    public.employees,
    public.employee_skills,
    public.employee_experience,
    public.employee_education,
    public.employee_certifications,
    public.employee_publications,
    public.employee_awards,
    public.employee_achievements,
    public.llm_parse_jobs
from anon;

grant select, insert, update, delete on table
    public.skills,
    public.skill_links,
    public.documents,
    public.roles,
    public.role_requirements,
    public.role_alternative_groups,
    public.role_alternative_options,
    public.role_alternative_option_skills,
    public.employees,
    public.employee_skills,
    public.employee_experience,
    public.employee_education,
    public.employee_certifications,
    public.employee_publications,
    public.employee_awards,
    public.employee_achievements,
    public.llm_parse_jobs
to authenticated;

-- The trusted backend uses this role for graph loading, seeding, and
-- authenticated persistence after independently validating the user's JWT.
grant all privileges on all tables in schema public to service_role;
grant all privileges on all sequences in schema public to service_role;

-- Admins: unrestricted CRUD on every application table.

create policy skills_admin_all on public.skills
for all to authenticated
using ((select public.is_admin()))
with check ((select public.is_admin()));

create policy skill_links_admin_all on public.skill_links
for all to authenticated
using ((select public.is_admin()))
with check ((select public.is_admin()));

create policy documents_admin_all on public.documents
for all to authenticated
using ((select public.is_admin()))
with check ((select public.is_admin()));

create policy roles_admin_all on public.roles
for all to authenticated
using ((select public.is_admin()))
with check ((select public.is_admin()));

create policy role_requirements_admin_all on public.role_requirements
for all to authenticated
using ((select public.is_admin()))
with check ((select public.is_admin()));

create policy role_alternative_groups_admin_all
on public.role_alternative_groups
for all to authenticated
using ((select public.is_admin()))
with check ((select public.is_admin()));

create policy role_alternative_options_admin_all
on public.role_alternative_options
for all to authenticated
using ((select public.is_admin()))
with check ((select public.is_admin()));

create policy role_alternative_option_skills_admin_all
on public.role_alternative_option_skills
for all to authenticated
using ((select public.is_admin()))
with check ((select public.is_admin()));

create policy employees_admin_all on public.employees
for all to authenticated
using ((select public.is_admin()))
with check ((select public.is_admin()));

create policy employee_skills_admin_all on public.employee_skills
for all to authenticated
using ((select public.is_admin()))
with check ((select public.is_admin()));

create policy employee_experience_admin_all on public.employee_experience
for all to authenticated
using ((select public.is_admin()))
with check ((select public.is_admin()));

create policy employee_education_admin_all on public.employee_education
for all to authenticated
using ((select public.is_admin()))
with check ((select public.is_admin()));

create policy employee_certifications_admin_all on public.employee_certifications
for all to authenticated
using ((select public.is_admin()))
with check ((select public.is_admin()));

create policy employee_publications_admin_all on public.employee_publications
for all to authenticated
using ((select public.is_admin()))
with check ((select public.is_admin()));

create policy employee_awards_admin_all on public.employee_awards
for all to authenticated
using ((select public.is_admin()))
with check ((select public.is_admin()));

create policy employee_achievements_admin_all on public.employee_achievements
for all to authenticated
using ((select public.is_admin()))
with check ((select public.is_admin()));

create policy llm_parse_jobs_admin_all on public.llm_parse_jobs
for all to authenticated
using ((select public.is_admin()))
with check ((select public.is_admin()));

-- Employees: own profile, skill records, uploads, and parse jobs only.

create policy employees_select_own on public.employees
for select to authenticated
using ((select auth.uid()) is not null and id = (select auth.uid()));

create policy employees_update_own on public.employees
for update to authenticated
using ((select auth.uid()) is not null and id = (select auth.uid()))
with check ((select auth.uid()) is not null and id = (select auth.uid()));

create policy employee_skills_select_own on public.employee_skills
for select to authenticated
using ((select auth.uid()) is not null and employee_id = (select auth.uid()));

create policy employee_skills_update_own on public.employee_skills
for update to authenticated
using ((select auth.uid()) is not null and employee_id = (select auth.uid()))
with check ((select auth.uid()) is not null and employee_id = (select auth.uid()));

create policy employee_experience_owner_all on public.employee_experience
for all to authenticated
using ((select auth.uid()) is not null and employee_id = (select auth.uid()))
with check ((select auth.uid()) is not null and employee_id = (select auth.uid()));

create policy employee_education_owner_all on public.employee_education
for all to authenticated
using ((select auth.uid()) is not null and employee_id = (select auth.uid()))
with check ((select auth.uid()) is not null and employee_id = (select auth.uid()));

create policy employee_certifications_owner_all on public.employee_certifications
for all to authenticated
using ((select auth.uid()) is not null and employee_id = (select auth.uid()))
with check ((select auth.uid()) is not null and employee_id = (select auth.uid()));

create policy employee_publications_owner_all on public.employee_publications
for all to authenticated
using ((select auth.uid()) is not null and employee_id = (select auth.uid()))
with check ((select auth.uid()) is not null and employee_id = (select auth.uid()));

create policy employee_awards_owner_all on public.employee_awards
for all to authenticated
using ((select auth.uid()) is not null and employee_id = (select auth.uid()))
with check ((select auth.uid()) is not null and employee_id = (select auth.uid()));

create policy employee_achievements_owner_all on public.employee_achievements
for all to authenticated
using ((select auth.uid()) is not null and employee_id = (select auth.uid()))
with check ((select auth.uid()) is not null and employee_id = (select auth.uid()));

create policy documents_select_own on public.documents
for select to authenticated
using ((select auth.uid()) is not null and uploaded_by = (select auth.uid()));

create policy llm_parse_jobs_select_own on public.llm_parse_jobs
for select to authenticated
using (
    (select auth.uid()) is not null
    and (
        parsed_employee_id = (select auth.uid())
        or exists (
            select 1
            from public.documents as d
            where d.id = llm_parse_jobs.document_id
              and d.uploaded_by = (select auth.uid())
        )
    )
);

-- Employee application data. L&D users are intentionally excluded from these
-- graph-detail tables and receive only the reference reads listed below.

create policy skill_links_employee_read on public.skill_links
for select to authenticated
using (public.current_user_type() = 'employee');

create policy role_alternative_groups_employee_read
on public.role_alternative_groups
for select to authenticated
using (
    public.current_user_type() = 'employee'
    and exists (
        select 1 from public.roles as r
        where r.id = role_alternative_groups.role_id and r.is_active
    )
);

create policy role_alternative_options_employee_read
on public.role_alternative_options
for select to authenticated
using (
    public.current_user_type() = 'employee'
    and exists (
        select 1
        from public.role_alternative_groups as g
        join public.roles as r on r.id = g.role_id
        where g.id = role_alternative_options.group_id and r.is_active
    )
);

create policy role_alternative_option_skills_employee_read
on public.role_alternative_option_skills
for select to authenticated
using (
    public.current_user_type() = 'employee'
    and exists (
        select 1
        from public.role_alternative_options as o
        join public.role_alternative_groups as g on g.id = o.group_id
        join public.roles as r on r.id = g.role_id
        where o.id = role_alternative_option_skills.option_id and r.is_active
    )
);

-- L&D users may read only skills, active roles, and their requirements. The
-- same reference data is needed by employees for the gap-analysis UI.

create policy skills_employee_lnd_read on public.skills
for select to authenticated
using (public.current_user_type() in ('employee', 'lnd'));

create policy roles_employee_lnd_read on public.roles
for select to authenticated
using (
    public.current_user_type() = 'lnd'
    or (public.current_user_type() = 'employee' and is_active)
);

create policy role_requirements_employee_lnd_read
on public.role_requirements
for select to authenticated
using (
    public.current_user_type() = 'lnd'
    or (
        public.current_user_type() = 'employee'
        and exists (
            select 1 from public.roles as r
            where r.id = role_requirements.role_id and r.is_active
        )
    )
);

commit;


-- ===== supabase_resume_upload.sql =====
-- Resume upload/storage policies for an existing Skill Management schema.
-- Run once in the Supabase SQL Editor. Safe to run again.

begin;

insert into storage.buckets (
    id,
    name,
    public,
    file_size_limit,
    allowed_mime_types
)
values (
    'documents',
    'documents',
    false,
    10485760,
    array[
        'application/pdf',
        'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        'text/plain'
    ]
)
on conflict (id) do update
set
    public = excluded.public,
    file_size_limit = excluded.file_size_limit,
    allowed_mime_types = excluded.allowed_mime_types;

drop policy if exists documents_insert_own on public.documents;
create policy documents_insert_own on public.documents
for insert to authenticated
with check (
    (select auth.uid()) is not null
    and uploaded_by = (select auth.uid())
    and file_type = 'resume'
    and storage_path like (select auth.uid())::text || '/%'
);

drop policy if exists llm_parse_jobs_insert_own_resume on public.llm_parse_jobs;
create policy llm_parse_jobs_insert_own_resume on public.llm_parse_jobs
for insert to authenticated
with check (
    parse_type = 'resume'
    and status = 'pending'
    and (parsed_employee_id is null or parsed_employee_id = (select auth.uid()))
    and parsed_role_id is null
    and exists (
        select 1
        from public.documents as d
        where d.id = llm_parse_jobs.document_id
          and d.uploaded_by = (select auth.uid())
          and d.file_type = 'resume'
    )
);

drop policy if exists documents_storage_insert_own on storage.objects;
create policy documents_storage_insert_own on storage.objects
for insert to authenticated
with check (
    bucket_id = 'documents'
    and (storage.foldername(name))[1] = (select auth.uid())::text
);

drop policy if exists documents_storage_select_own on storage.objects;
create policy documents_storage_select_own on storage.objects
for select to authenticated
using (
    bucket_id = 'documents'
    and (storage.foldername(name))[1] = (select auth.uid())::text
);

drop policy if exists documents_storage_delete_own on storage.objects;
create policy documents_storage_delete_own on storage.objects
for delete to authenticated
using (
    bucket_id = 'documents'
    and (storage.foldername(name))[1] = (select auth.uid())::text
);

drop policy if exists documents_storage_admin_all on storage.objects;
create policy documents_storage_admin_all on storage.objects
for all to authenticated
using (
    bucket_id = 'documents'
    and (select public.is_admin())
)
with check (
    bucket_id = 'documents'
    and (select public.is_admin())
);

commit;


-- ===== supabase_profile_details.sql =====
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


-- ===== supabase_profile_extras.sql =====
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


-- ===== supabase_aspects.sql =====
-- ============================================================================
-- Skill Aspects migration, compositional sub-skills with weights.
--
-- A parent skill WITH aspects has a DERIVED level:
--   derived(parent) = sum(weight_i * effective(aspect_i)), weights sum to 1.
-- Only leaf skills (no aspects) store levels in employee_skills.
-- Contextual proficiency lives in employee_aspect_levels:
--   (employee, parent, aspect) = "how good at <aspect> WHEN IN <parent>".
-- This isolates Python's "Error Handling" from Go's so shared aspect names
-- never leak experience across parents.
--
-- Run after supabase_schema.sql / schema.md baseline. Idempotent guards
-- (IF NOT EXISTS) are used where Postgres allows them.
-- ============================================================================

begin;

-- ----------------------------------------------------------------------------
-- 1. skill_aspects: parent -> aspect weighted edges
-- ----------------------------------------------------------------------------
create table if not exists public.skill_aspects (
  parent_skill_id uuid not null references public.skills(id) on delete cascade,
  aspect_skill_id uuid not null references public.skills(id) on delete cascade,
  weight numeric(6,5) not null default 1.0
    check (weight > 0 and weight <= 1),
  created_by uuid references public.employees(id) on delete set null,
  created_at timestamptz not null default now(),
  constraint chk_no_self_aspect check (parent_skill_id <> aspect_skill_id),
  constraint uq_skill_aspect unique (parent_skill_id, aspect_skill_id)
);

create index if not exists idx_skill_aspects_parent
  on public.skill_aspects(parent_skill_id);
create index if not exists idx_skill_aspects_aspect
  on public.skill_aspects(aspect_skill_id);

-- Weights per parent must sum to 1 (within 1e-4). Enforced at write time so
-- the derived average always lands on the 0..5 scale.
create or replace function public.check_aspect_weight_total()
returns trigger
language plpgsql
as $$
declare
  total numeric;
begin
  select coalesce(sum(weight), 0) into total
  from public.skill_aspects
  where parent_skill_id = coalesce(new.parent_skill_id, old.parent_skill_id);
  -- Allow intermediate states during multi-row admin edits only when the
  -- caller normalizes afterwards; the backend validates sum=1 before save.
  -- Here we only reject obviously broken totals (> 1 + epsilon).
  if total > 1.0001 then
    raise exception 'Aspect weights for parent % sum to %, they must sum to 1',
      coalesce(new.parent_skill_id, old.parent_skill_id), total;
  end if;
  return new;
end;
$$;

drop trigger if exists trg_check_aspect_weight_total on public.skill_aspects;
create trigger trg_check_aspect_weight_total
  after insert or update on public.skill_aspects
  for each row execute function public.check_aspect_weight_total();

-- Aspect cycles would make derivation recurse forever. Requires-edges have
-- their own prevent_skill_cycle(); aspects get an equivalent guard.
create or replace function public.prevent_aspect_cycle()
returns trigger
language plpgsql
as $$
declare
  would_cycle boolean;
begin
  with recursive reachable as (
    select aspect_skill_id as skill_id
    from public.skill_aspects
    where parent_skill_id = new.aspect_skill_id
      and (parent_skill_id, aspect_skill_id) <> (new.parent_skill_id, new.aspect_skill_id)
    union
    select sa.aspect_skill_id
    from public.skill_aspects sa
    join reachable r on sa.parent_skill_id = r.skill_id
    where (sa.parent_skill_id, sa.aspect_skill_id) <> (new.parent_skill_id, new.aspect_skill_id)
  )
  select exists (select 1 from reachable where skill_id = new.parent_skill_id)
  into would_cycle;

  if would_cycle then
    raise exception 'Adding this aspect would create a cycle (% -> %)',
      new.parent_skill_id, new.aspect_skill_id;
  end if;
  return new;
end;
$$;

drop trigger if exists trg_prevent_aspect_cycle on public.skill_aspects;
create trigger trg_prevent_aspect_cycle
  before insert or update on public.skill_aspects
  for each row execute function public.prevent_aspect_cycle();

-- ----------------------------------------------------------------------------
-- 2. employee_aspect_levels: contextual proficiency
-- ----------------------------------------------------------------------------
create table if not exists public.employee_aspect_levels (
  employee_id uuid not null references public.employees(id) on delete cascade,
  parent_skill_id uuid not null references public.skills(id) on delete cascade,
  aspect_skill_id uuid not null references public.skills(id) on delete cascade,
  level numeric(4,2) not null check (level >= 0 and level <= 5),
  source text not null default 'self_assessed'
    check (source in ('resume', 'llm', 'self_assessed', 'cascade', 'derived')),
  updated_at timestamptz not null default now(),
  constraint uq_employee_aspect_level
    unique (employee_id, parent_skill_id, aspect_skill_id),
  constraint chk_no_self_aspect_level
    check (parent_skill_id <> aspect_skill_id)
);

create index if not exists idx_employee_aspect_levels_employee
  on public.employee_aspect_levels(employee_id);
create index if not exists idx_employee_aspect_levels_parent
  on public.employee_aspect_levels(parent_skill_id);
create index if not exists idx_employee_aspect_levels_aspect
  on public.employee_aspect_levels(aspect_skill_id);

-- ----------------------------------------------------------------------------
-- 3. Float levels: employee_skills.level becomes numeric (was int 1..5).
--    Required levels stay int-like but accept numeric for forward compat.
-- ----------------------------------------------------------------------------
-- The portable version (works whether level is int or already numeric):
-- widen to numeric while keeping a sane CHECK. Safe to re-run.
do $$
begin
  begin
    alter table public.employee_skills
      alter column level type numeric(4,2) using level::numeric(4,2);
  exception when others then
    -- already numeric, or table missing in stripped test DBs: ignore
    null;
  end;
end $$;

do $$
begin
  begin
    alter table public.employee_skills
      drop constraint if exists employee_skills_level_check;
    alter table public.employee_skills
      add constraint employee_skills_level_numeric_check
      check (level >= 0 and level <= 5);
  exception when others then null;
  end;
end $$;

-- ----------------------------------------------------------------------------
-- 4. RLS: mirror employee_skills / skill_links conventions
-- ----------------------------------------------------------------------------
alter table public.skill_aspects enable row level security;
alter table public.employee_aspect_levels enable row level security;

-- Skill graph reads: any authenticated user; writes: admin only.
do $$
begin
  if not exists (select 1 from pg_policies where policyname = 'skill_aspects_select') then
    create policy skill_aspects_select on public.skill_aspects
      for select using (auth.uid() is not null);
  end if;
  if not exists (select 1 from pg_policies where policyname = 'skill_aspects_write') then
    create policy skill_aspects_write on public.skill_aspects
      for all using (public.is_admin()) with check (public.is_admin());
  end if;
end $$;

-- Contextual levels: owner + admin only (same as employee_skills).
do $$
begin
  if not exists (select 1 from pg_policies where policyname = 'employee_aspect_levels_owner') then
    create policy employee_aspect_levels_owner on public.employee_aspect_levels
      for all using (employee_id = auth.uid() or public.is_admin())
      with check (employee_id = auth.uid() or public.is_admin());
  end if;
end $$;

-- Legacy supabase_schema.sql-style admin catch-alls (no-ops when is_admin()
-- has a different signature; kept for parity with skills/skill_links).
do $$
begin
  begin
    if not exists (select 1 from pg_policies where policyname = 'skill_aspects_admin_all') then
      create policy skill_aspects_admin_all on public.skill_aspects
        for all to authenticated
        using ((select public.is_admin()))
        with check ((select public.is_admin()));
    end if;
  exception when others then null;
  end;
  begin
    if not exists (select 1 from pg_policies where policyname = 'employee_aspect_levels_admin_all') then
      create policy employee_aspect_levels_admin_all on public.employee_aspect_levels
        for all to authenticated
        using ((select public.is_admin()))
        with check ((select public.is_admin()));
    end if;
  exception when others then null;
  end;
end $$;

commit;


-- ===== supabase_plan_selections.sql =====
-- Per-employee stack/plan selection (which alternative stack a user picked
-- for their target role), persisted so a choice survives a new tab, a new
-- device or a logout. Mirrors how target_role_id is already stored on
-- employees; the frontend reads/writes this table directly under RLS.
--
-- Safe to rerun.

begin;

create extension if not exists pgcrypto;

create table if not exists public.employee_plan_selections (
  employee_id uuid not null references public.employees(id) on delete cascade,
  role_id uuid not null references public.roles(id) on delete cascade,
  -- group label -> chosen option label (single-pick mode)
  selection jsonb not null default '{}'::jsonb,
  -- group label -> array of chosen option labels (compare mode)
  compare_selection jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  primary key (employee_id, role_id)
);

create index if not exists employee_plan_selections_role_idx
on public.employee_plan_selections(role_id);

drop trigger if exists trg_employee_plan_selections_updated_at
on public.employee_plan_selections;
create trigger trg_employee_plan_selections_updated_at
before update on public.employee_plan_selections
for each row execute function public.set_updated_at();

alter table public.employee_plan_selections enable row level security;

revoke all on table public.employee_plan_selections from anon;

grant select, insert, update, delete on table public.employee_plan_selections to authenticated;
grant all privileges on table public.employee_plan_selections to service_role;

drop policy if exists employee_plan_selections_owner_admin_all
on public.employee_plan_selections;
create policy employee_plan_selections_owner_admin_all
on public.employee_plan_selections for all to authenticated
using (employee_id = (select auth.uid()) or (select public.is_admin()))
with check (employee_id = (select auth.uid()) or (select public.is_admin()));

commit;


-- ===== supabase_llm_admin.sql =====
-- =============================================================================
-- Admin-managed LLM configuration & platform settings
-- =============================================================================
-- Gives platform admins full control of the AI layer from the Admin UI:
--   * providers (OpenAI, Anthropic, ...) with API keys stored server-side
--   * models per provider (generative LLMs or decision models like Jev)
--   * which model(s) serve which pipeline task, with priority + params
--   * global platform settings (rate limits, feature flags, ...)
--
-- API keys are written by the backend (service role) and NEVER readable
-- through the anon/authenticated APIs; the frontend only sees a masked
-- suffix + timestamps. The backend serves the effective configuration to
-- the LLM pipeline and hot-reloads it when an admin saves changes.
--
-- Safe to re-run: every statement is idempotent.
-- =============================================================================

begin;

-- ---------------------------------------------------------------------------
-- Providers
-- ---------------------------------------------------------------------------
create table if not exists public.llm_providers (
    id uuid primary key default gen_random_uuid(),
    name text not null unique check (btrim(name) <> ''),
    display_name text not null default '' check (btrim(display_name) <> ''),
    kind text not null default 'llm' check (kind in ('llm', 'decision')),
    adapter text not null default 'openai_compatible'
        check (adapter in ('openai_compatible', 'cohere', 'anthropic', 'system_one')),
    base_url text not null check (btrim(base_url) <> ''),
    api_key text not null default '' check (length(api_key) <= 4096),
    api_key_last4 text not null default '' check (char_length(api_key_last4) <= 4),
    api_key_updated_at timestamptz,
    notes text not null default '',
    sort_order integer not null default 100,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- Models. kind = 'llm' (generative, OpenAI-style chat) or 'decision'
-- (typed judgment models like TypeSafe's Jev, served by their own client).
-- ---------------------------------------------------------------------------
create table if not exists public.llm_models (
    id uuid primary key default gen_random_uuid(),
    provider_id uuid not null references public.llm_providers(id) on delete cascade,
    model_id text not null check (btrim(model_id) <> ''),
    display_name text not null default '',
    kind text not null default 'llm' check (kind in ('llm', 'decision')),
    max_tokens integer not null default 4096 check (max_tokens between 64 and 1000000),
    temperature numeric(4, 3) not null default 0.2 check (temperature >= 0 and temperature <= 2),
    priority integer not null default 100,
    enabled boolean not null default true,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    unique (provider_id, model_id)
);

-- ---------------------------------------------------------------------------
-- Task assignments: which model serves which pipeline task, in which order.
-- priority matches the YAML semantics: lower value = tried first.
-- ---------------------------------------------------------------------------
create table if not exists public.llm_model_tasks (
    model_id uuid not null references public.llm_models(id) on delete cascade,
    task text not null check (task in (
        'resume_parsing',
        'jd_parsing',
        'pii_verification',
        'employee_skill_leveling',
        'job_requirement_leveling',
        'skill_normalization',
        'quiz_generation',
        'spotlight_answer'
    )),
    priority integer not null default 100,
    primary key (model_id, task)
);

create index if not exists llm_model_tasks_task_idx on public.llm_model_tasks (task, priority);

-- ---------------------------------------------------------------------------
-- Platform settings: a flat key/value store so new knobs don't need
-- migrations. value_type tags how the UI should render the value.
-- ---------------------------------------------------------------------------
create table if not exists public.platform_settings (
    key text primary key check (btrim(key) <> ''),
    value text not null default '',
    value_type text not null default 'string' check (value_type in ('string', 'number', 'boolean', 'json')),
    label text not null default '',
    description text not null default '',
    updated_by uuid references public.employees(id) on delete set null,
    updated_at timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- updated_at triggers
-- ---------------------------------------------------------------------------
create or replace function public.llm_config_set_updated_at()
returns trigger
language plpgsql
as $$
begin
    new.updated_at = now();
    return new;
end;
$$;

drop trigger if exists trg_llm_providers_updated_at on public.llm_providers;
create trigger trg_llm_providers_updated_at
before update on public.llm_providers
for each row execute function public.llm_config_set_updated_at();

drop trigger if exists trg_llm_models_updated_at on public.llm_models;
create trigger trg_llm_models_updated_at
before update on public.llm_models
for each row execute function public.llm_config_set_updated_at();

-- ---------------------------------------------------------------------------
-- RLS: admins manage, everyone else sees nothing. The backend uses the
-- service role (RLS bypass) to read the full config including keys.
-- ---------------------------------------------------------------------------
alter table public.llm_providers enable row level security;
alter table public.llm_models enable row level security;
alter table public.llm_model_tasks enable row level security;
alter table public.platform_settings enable row level security;

revoke all on table public.llm_providers, public.llm_models,
    public.llm_model_tasks, public.platform_settings from anon;
grant select, insert, update, delete on table
    public.llm_providers, public.llm_models, public.llm_model_tasks,
    public.platform_settings
to authenticated;

-- Policies are dropped first: unlike the tables/triggers above, CREATE
-- POLICY has no IF NOT EXISTS, so a re-run of this file would otherwise
-- fail with 42710 on databases that already have these policies.
drop policy if exists llm_providers_admin_all on public.llm_providers;
create policy llm_providers_admin_all on public.llm_providers
for all to authenticated
using ((select public.is_admin()))
with check ((select public.is_admin()));

drop policy if exists llm_models_admin_all on public.llm_models;
create policy llm_models_admin_all on public.llm_models
for all to authenticated
using ((select public.is_admin()))
with check ((select public.is_admin()));

drop policy if exists llm_model_tasks_admin_all on public.llm_model_tasks;
create policy llm_model_tasks_admin_all on public.llm_model_tasks
for all to authenticated
using ((select public.is_admin()))
with check ((select public.is_admin()));

drop policy if exists platform_settings_admin_all on public.platform_settings;
create policy platform_settings_admin_all on public.platform_settings
for all to authenticated
using ((select public.is_admin()))
with check ((select public.is_admin()));

-- ---------------------------------------------------------------------------
-- Widening for databases created by an earlier version of this file: the
-- provider kind column, the system_one adapter (TypeSafe Jev / Nace Drex
-- share one wire format, so one decision adapter serves both), and the
-- removal of the provider-level `enabled` flag - providers are containers,
-- only models switch on and off.
-- ---------------------------------------------------------------------------
alter table public.llm_providers
    drop column if exists enabled;
alter table public.llm_providers
    add column if not exists kind text not null default 'llm';
alter table public.llm_providers
    add column if not exists sort_order integer not null default 100;
alter table public.llm_providers
    drop constraint if exists llm_providers_adapter_check;
alter table public.llm_providers
    add constraint llm_providers_adapter_check
    check (adapter in ('openai_compatible', 'cohere', 'anthropic', 'system_one'));

-- ---------------------------------------------------------------------------
-- Default providers: exactly five, all with NO KEY yet. The admin pastes a
-- key in the Admin UI. Providers are containers (URL + key); only MODELS
-- are enabled/disabled, so there is no `enabled` column on providers.
-- Decision providers (TypeSafe Jev, Nace Drex) speak the System One wire
-- format.
-- ---------------------------------------------------------------------------
insert into public.llm_providers (name, display_name, kind, adapter, base_url, notes)
values
    ('openai', 'OpenAI', 'llm', 'openai_compatible', 'https://api.openai.com/v1',
     'Chat Completions API. Create a key at platform.openai.com.'),
    ('anthropic', 'Anthropic', 'llm', 'anthropic', 'https://api.anthropic.com/v1',
     'Claude via the Messages API. Create a key at console.anthropic.com.'),
    ('mistral', 'Mistral', 'llm', 'openai_compatible', 'https://api.mistral.ai/v1',
     'Free Experiment tier (console.mistral.ai).'),
    ('typesafe', 'TypeSafe Jev', 'decision', 'system_one', 'https://api.typesafe.ai',
     'Typed decision model (System One). Console: console.typesafe.ai.'),
    ('nace', 'Nace Drex', 'decision', 'system_one', 'https://drex.nace.ai',
     'Wire-compatible with TypeSafe Jev; model drex-v1.1. Keys: nace_sk_...')
on conflict (name) do nothing;

-- Providers dropped from the default set disappear too, but only while
-- they were never used (no key configured), so admin-configured vendors
-- survive re-runs of this file.
delete from public.llm_providers
where name in ('groq', 'gemini', 'cohere', 'sambanova', 'llm7', 'opencode_zen', 'kilocode')
  and api_key = '';

-- Exactly one default model per provider, kind inherited from the provider.
insert into public.llm_models (provider_id, model_id, display_name, kind, max_tokens, temperature, priority, enabled)
select p.id, v.model_id, v.display_name, p.kind, v.max_tokens, 0.2, 1, false
from public.llm_providers p
join (values
    ('openai',    'gpt-4.1-mini',             'GPT-4.1 mini',   8192),
    ('anthropic', 'claude-sonnet-4-20250514', 'Claude Sonnet 4', 8192),
    ('mistral',   'ministral-8b-2512',        'Ministral 8B',   4096),
    ('typesafe',  'jev-latest',               'Jev (latest)',   1024),
    ('nace',      'drex-v1.1',                'Drex v1.1',      1024)
) as v(provider_name, model_id, display_name, max_tokens)
    on p.name = v.provider_name
where not exists (
    select 1 from public.llm_models existing where existing.provider_id = p.id
);
-- models are born with no task assignments; the admin wires tasks in the UI

-- Models seeded by earlier versions of this file beyond the one-per-provider
-- default are removed, but only while no task routes through them.
delete from public.llm_models m
where not exists (
        select 1 from public.llm_model_tasks t where t.model_id = m.id
    )
  and m.model_id in (
      'gpt-4o',
      'claude-3-5-haiku-20241022',
      'openai/gpt-oss-120b',
      'openai/gpt-oss-20b',
      'gemini-3.8-flash',
      'command-r-plus',
      'Meta-Llama-3.3-70B-Instruct'
  );

-- ---------------------------------------------------------------------------
-- Default platform settings
-- ---------------------------------------------------------------------------
insert into public.platform_settings (key, value, value_type, label, description) values
    ('max_upload_mb', '10', 'number',
     'Max upload size (MB)',
     'Server-side hard cap on uploaded resume/JD files.'),
    ('parse_rate_limit_per_hour', '20', 'number',
     'Resume/JD parses per user per hour',
     'Cost guard for LLM-backed parsing endpoints.'),
    ('quiz_rate_limit_per_min', '30', 'number',
     'Quiz requests per user per minute',
     'Cost guard for the interactive quiz generator.'),
    ('jev_enabled', 'true', 'boolean',
     'TypeSafe Jev decision model',
     'Use typed Jev judgments in the parse pipeline when a decision model is configured.'),
    ('signup_open', 'true', 'boolean',
     'Public sign-up enabled',
     'When off, public sign-up is rejected server-side; admins can still create accounts.'),
    ('signup_allowed_domains', '[]', 'json',
     'Allowed signup email domains',
     'JSON array of email domains allowed to sign up, e.g. ["example.com"]. Subdomains count. Empty array = no restriction. Admin-created accounts bypass this.'),
    ('signup_domain_enforcement', 'enforce', 'string',
     'Signup domain enforcement',
     'enforce: reject signups outside the allowlist. report: allow but log a notice. off: no domain check.')
on conflict (key) do nothing;

-- ---------------------------------------------------------------------------
-- Signup email domain restriction
-- ---------------------------------------------------------------------------
-- Enforced in the database because Supabase Auth handles signups directly:
-- the backend is never in that code path. The knobs live in
-- platform_settings so admins manage them from Admin → AI Models & Settings:
--
--   signup_allowed_domains     json array of domains, e.g. ["example.com"].
--                              Empty array (or not an array) = no restriction.
--   signup_domain_enforcement  enforce (default) | report | off
--   signup_open                'false' closes public signup entirely.
--
-- Bypass rules, in order:
--   * postgres / supabase_admin     - SQL-editor repairs by the platform owner
--   * app_metadata.created_by_admin - accounts created via POST /admin/users
--     (the backend stamps this flag; app_metadata is only writable through
--     the admin API, so a public signup can never forge it)
-- Everyone else is subject to the policy - including the auth service
-- itself, which performs every public signup insert as supabase_auth_admin.
-- (An earlier migration bypassed that role, which made it a silent no-op.)
-- ---------------------------------------------------------------------------

create or replace function public.enforce_signup_email_policy()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
    caller text;
    mode text;
    open_flag text;
    allowed jsonb;
    domain text;
begin
    caller := coalesce(
        nullif(current_setting('request.jwt.claim.role', true), ''),
        nullif(current_setting('role', true), ''),
        ''
    );
    if caller in ('postgres', 'supabase_admin') then
        return new;
    end if;

    -- Admin-created accounts (POST /admin/users).
    if coalesce(new.raw_app_meta_data ->> 'created_by_admin', '') = 'true' then
        return new;
    end if;

    open_flag := coalesce(
        nullif((select ps.value from public.platform_settings as ps where ps.key = 'signup_open'), ''),
        'true'
    );
    if tg_op = 'INSERT' and open_flag = 'false' then
        raise exception 'Sign up is currently closed. Contact an administrator for an account.'
            using errcode = 'check_violation';
    end if;

    mode := coalesce(
        nullif((select ps.value from public.platform_settings as ps where ps.key = 'signup_domain_enforcement'), ''),
        'enforce'
    );
    if mode = 'off' then
        return new;
    end if;

    select ps.value into allowed
    from public.platform_settings as ps
    where ps.key = 'signup_allowed_domains';

    -- Missing, malformed, or empty allowlist: fail open. Locking everyone
    -- out of signup is the worse failure mode.
    if allowed is null or jsonb_typeof(allowed) <> 'array' or jsonb_array_length(allowed) = 0 then
        return new;
    end if;

    if new.email is null or position('@' in new.email) = 0 then
        return new;
    end if;

    domain := lower(split_part(new.email, '@', 2));

    if exists (
        select 1
        from jsonb_array_elements_text(allowed) as d(domain_value)
        where domain = lower(d.domain_value)
           or domain like '%.' || lower(d.domain_value)
    ) then
        return new;
    end if;

    if mode = 'report' then
        raise notice
            'Signup outside the allowlist (allowed in report mode): % (domain %)',
            new.email, domain;
        return new;
    end if;

    raise exception
        'Sign up is limited to these email domains: %',
        (select string_agg(lower(d.domain_value), ', ' order by lower(d.domain_value))
         from jsonb_array_elements_text(allowed) as d(domain_value))
        using errcode = 'check_violation';
end;
$$;

revoke all on function public.enforce_signup_email_policy()
    from public, anon, authenticated;

drop trigger if exists on_auth_user_email_policy on auth.users;
create trigger on_auth_user_email_policy
before insert or update of email on auth.users
for each row execute function public.enforce_signup_email_policy();

commit;


-- ===== supabase_demo_mode.sql =====
-- ---------------------------------------------------------------------------
-- Demo mode: admin role impersonation  (NEW file - do not rerun older ones)
-- ---------------------------------------------------------------------------
-- Run this once in the Supabase SQL editor. It is idempotent (safe to rerun)
-- and only touches what demo mode needs:
--
--   1. employees.demo_view_as     the user type an admin is currently viewing
--                                  as (null = viewing as themselves/admin).
--                                  Honored by the backend ONLY when the row's
--                                  real user_type is 'admin' AND the demo_mode
--                                  platform setting is on, so a non-admin can
--                                  never gain anything from this column.
--   2. protect_employee_security_fields()  extended so non-admins cannot write
--                                  demo_view_as on their own profile row
--                                  (the employees_update_own RLS policy lets
--                                  users update their own row, column-agnostic).
--   3. platform_settings.demo_mode  the on/off switch shown in Admin -> AI
--                                  Models & Settings.
--
-- Demo mode never changes auth: the admin keeps their own Supabase session,
-- JWT and employees.id. Only the role the backend enforces (and the role the
-- frontend renders) is swapped, and turning demo_mode off immediately restores
-- the real admin role.
-- ---------------------------------------------------------------------------

-- 1. Column -----------------------------------------------------------------

alter table public.employees
    add column if not exists demo_view_as text;

do $$
begin
    if not exists (
        select 1
        from pg_constraint
        where conname = 'employees_demo_view_as_check'
          and conrelid = 'public.employees'::regclass
    ) then
        alter table public.employees
            add constraint employees_demo_view_as_check
            check (
                demo_view_as is null
                or demo_view_as in ('employee', 'lnd', 'admin')
            );
    end if;
end $$;

-- 2. Guard the new column with the existing security-fields trigger ---------
-- Same rule as id/email/user_type: only an admin (or the service role, which
-- has no auth.uid()) may write it. CREATE OR REPLACE keeps the trigger name.

create or replace function public.protect_employee_security_fields()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
    if (select auth.uid()) is not null
       and not public.is_admin()
       and (
           new.id is distinct from old.id
           or new.email is distinct from old.email
           or new.user_type is distinct from old.user_type
           or new.demo_view_as is distinct from old.demo_view_as
       ) then
        raise exception 'Only an administrator may change employee identity or user type';
    end if;

    return new;
end;
$$;

revoke all on function public.protect_employee_security_fields()
    from public, anon, authenticated;

-- 3. The on/off switch ------------------------------------------------------

insert into public.platform_settings (key, value, value_type, label, description)
values
    ('demo_mode', 'false', 'boolean',
     'Demo mode',
     'Lets a platform admin view the platform as any user type from the floating "Viewing as" control. Off by default: while off, no impersonation is honored and every admin is themselves again.')
on conflict (key) do nothing;


-- ===== supabase_onboarding.sql =====
-- ---------------------------------------------------------------------------
-- Account-level onboarding flags  (NEW file - safe to run on its own)
-- ---------------------------------------------------------------------------
-- The tour / "getting started" checklist used to remember completion only in
-- one browser's localStorage, so the onboarding replayed on every new
-- browser, device or private window. These columns move that memory onto the
-- account itself: onboarding plays once per ACCOUNT, everywhere.
--
--   onboarding_completed            set when the intro tour finishes
--   onboarding_checklist_dismissed  set when the user dismisses the
--                                   "getting started" checklist
--
-- Both default to false, which is exactly the fresh-account state: every
-- creation path (admin create/invite, public signup, the auth trigger) gets
-- a row with false, so new users see the tour. The frontend reads them with
-- the profile row and writes them through the existing own-row RLS policy
-- (employees_update_own); the security trigger does not guard these columns
-- because a user marking their OWN onboarding done is the intended write.
-- ---------------------------------------------------------------------------

alter table public.employees
    add column if not exists onboarding_completed boolean not null default false;

alter table public.employees
    add column if not exists onboarding_checklist_dismissed boolean not null default false;

