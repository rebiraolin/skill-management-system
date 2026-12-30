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
