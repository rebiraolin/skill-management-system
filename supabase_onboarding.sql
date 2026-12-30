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
