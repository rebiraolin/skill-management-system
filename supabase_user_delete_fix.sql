-- ============================================================================
-- Repair foreign keys that block deleting an auth user
-- ============================================================================
-- Symptom: Supabase -> Authentication -> Users -> Delete user fails with
--   "Database error deleting user".
--
-- Deleting an auth user runs ON DELETE down every foreign key that points at
-- auth.users (and then at public.employees, which references auth.users).
-- Every link in that chain is supposed to be cascade or set null; a single
-- ON DELETE NO ACTION / RESTRICT link anywhere aborts the whole delete and
-- Supabase reports it as a database error.
--
-- The schema files in this repository already use cascade/set null, so the
-- offender is usually a table created outside them (an older draft, a
-- template, manual SQL). This script finds those links and rebuilds them:
--   * nullable column -> ON DELETE SET NULL (keep the row, drop the link)
--   * NOT NULL column  -> ON DELETE CASCADE (the row only exists for that user)
--
-- Safe to re-run: only foreign keys that are neither cascade nor set null
-- are touched, and the second run finds nothing to do.
-- ============================================================================

begin;

do $$
declare
    rec record;
    rule text;
begin
    for rec in
        select c.conname                          as constraint_name,
               c.conrelid::regclass::text         as table_name,
               a.attname                          as column_name,
               a.attnotnull                       as is_not_null,
               rc.confrelid::regclass::text       as ref_table
        from pg_constraint c
        join pg_attribute a
          on a.attrelid = c.conrelid
         and a.attnum = any (c.conkey)
        join pg_constraint rc
          on rc.conrelid = c.confrelid
         and rc.contype = 'p'
        where c.contype = 'f'
          and c.confrelid in ('auth.users'::regclass, 'public.employees'::regclass)
          and pg_get_constraintdef(c.oid) not like '%ON DELETE CASCADE%'
          and pg_get_constraintdef(c.oid) not like '%ON DELETE SET NULL%'
    loop
        rule := case when rec.is_not_null then 'cascade' else 'set null' end;
        execute format('alter table %s drop constraint %I', rec.table_name, rec.constraint_name);
        execute format(
            'alter table %s add constraint %I foreign key (%I) references %s on delete %s',
            rec.table_name, rec.constraint_name, rec.column_name, rec.ref_table, rule
        );
        raise notice 'repaired %: %.% -> % on delete %',
            rec.constraint_name, rec.table_name, rec.column_name, rec.ref_table, rule;
    end loop;
end $$;

commit;

-- Verification: this must return zero rows afterwards.
-- select c.conrelid::regclass::text as table_name, pg_get_constraintdef(c.oid)
-- from pg_constraint c
-- where c.contype = 'f'
--   and c.confrelid in ('auth.users'::regclass, 'public.employees'::regclass)
--   and pg_get_constraintdef(c.oid) not like '%ON DELETE CASCADE%'
--   and pg_get_constraintdef(c.oid) not like '%ON DELETE SET NULL%';
