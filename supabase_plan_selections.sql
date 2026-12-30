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
