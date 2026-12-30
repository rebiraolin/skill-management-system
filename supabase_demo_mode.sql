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
