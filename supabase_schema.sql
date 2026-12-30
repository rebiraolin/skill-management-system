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
