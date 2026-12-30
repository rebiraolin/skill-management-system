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
