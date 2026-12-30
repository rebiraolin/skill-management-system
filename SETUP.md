# Local setup

Run the platform on your own machine. You need:

- Python 3.11 or newer
- Node.js 20 or newer
- A Supabase project (database, authentication, file storage)
- At least one AI provider key (you can also add providers later from the
  admin UI, nothing is required to boot)

Never commit `.env` files. The `.env.example` files describe what is
needed.

## 1. Create the database

Open your Supabase project, go to the SQL editor and run these files from
the repository root, in order:

1. `supabase_schema.sql`
2. `supabase_resume_upload.sql`
3. `supabase_profile_details.sql`
4. `supabase_profile_extras.sql`
5. `supabase_aspects.sql`
6. `supabase_plan_selections.sql`
7. `supabase_llm_admin.sql`
8. `supabase_demo_mode.sql` (standalone add-on - safe to run on its own,
   adds the demo-mode column, its trigger guard and the `demo_mode` setting;
   existing databases do not need to rerun any earlier file)
9. `supabase_onboarding.sql` (standalone add-on - adds the account-level
   onboarding flags so the intro tour plays once per account across browsers;
   existing databases do not need to rerun any earlier file)

All of them are safe to run more than once. The seventh one creates the
admin-managed AI configuration and the platform settings.

Then open **Project Settings -> API** and copy:

- Project URL
- Publishable (anon) key, used by the frontend only
- Service role key, used by the backend only. Never put this in a
  `VITE_` variable, the frontend must never see it.

Now open **Authentication -> URL Configuration**:

- Set **Site URL** to your frontend address, for example
  `http://localhost:5173`
- Add `<your frontend address>/auth/confirm` to **Redirect URLs**. Signup
  and password reset links go there, and Supabase rejects the link
  without this entry.
- Turn on **Confirm email** under **Authentication -> Providers -> Email**
  so new accounts have to verify their address.

## 2. Email delivery (Supabase rate limits)

Signup, login verification, invitations and password resets are all sent
by Supabase itself, so email delivery is configured in Supabase, not in
this repository.

Two things to know:

- **Supabase's built-in email service is rate limited.** It allows only a
  small number of messages per hour per account (roughly two to four for
  verification emails). That is fine for trying the app, but during a
  testing session you will quickly see "rate limit exceeded", and in
  production real people will fail to verify their accounts.
- **Configure a real email provider for anything beyond testing.** In
  Supabase open **Project Settings -> Authentication -> SMTP** and enter
  the SMTP details of a provider you have (Postmark, SendGrid, Mailgun,
  Amazon SES, Resend and similar all work). Once SMTP is set, Supabase
  sends through that provider and the limits are the ones your provider
  gives you.

Also check that the sender address and the Site URL / Redirect URLs from
step 1 are correct, otherwise the mail is sent but the link in it does
not work.

For local development you can skip email entirely, see "Development
shortcuts" below.

## 3. Backend

From the repository root:

```bash
cd backend
cp .env.example .env
```

Set at least these values in `backend/.env`:

```env
SUPABASE_URL=https://your-project-ref.supabase.co
SUPABASE_SERVICE_ROLE_KEY=your-service-role-key
SKILL_GRAPH_SOURCE=supabase
```

Provider keys can be left empty here and added later in the admin UI.

Install it:

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
python -m pip install --upgrade pip
python -m pip install -e .
```

## 4. Seed the skills

With the virtual environment active and `backend/.env` filled in:

```bash
python scripts/seed_database.py
```

This loads the skill catalogue, prerequisites, roles and role
requirements. Running it again does not create duplicates.

## 5. Frontend

In a second terminal, from the repository root:

```bash
cd frontend
cp .env.example .env
npm install
```

Set these in `frontend/.env`:

```env
VITE_SUPABASE_URL=https://your-project-ref.supabase.co
VITE_SUPABASE_ANON_KEY=your-publishable-key
VITE_API_BASE_URL=http://localhost:8001
```

`VITE_API_BASE_URL` must match the port the backend actually runs on.

## 6. Start both

Backend terminal, inside `backend` with the virtual environment active:

```bash
python -m uvicorn skill_gap_system.api.main:app --app-dir src --reload --port 8001
```

Frontend terminal, inside `frontend`:

```bash
npm run dev
```

Open the address Vite prints (normally `http://localhost:5173`).

## 7. Create the first administrator

Sign up through the frontend, then in the Supabase SQL editor:

```sql
update public.employees
set user_type = 'admin'
where lower(email) = lower('you@example.com')
returning id, email, user_type;
```

`returning` prints the row that changed. If nothing comes back, no account
matched: check the address with `select email, user_type from
public.employees;` first. Then refresh the browser (or sign out and back
in) so the app reloads the profile.

## 8. Configure the AI layer

Sign in as the administrator and open **Admin -> AI Models & Settings**:

- Add a provider (there are templates for the common ones) and paste its
  API key. Keys are stored server side and are never sent back to the
  browser.
- Add a model under that provider and turn it on.
- Assign the model to the tasks it should serve: resume parsing, JD
  parsing, PII verification, skill leveling, skill normalization, quiz
  generation, spotlight. When several models serve the same task, the one
  with the lower priority number is tried first.
- Platform settings on the same page control upload size, rate limits and
  signups.

Changes take effect on the next request. You do not need to restart
anything.

`config/llm_providers.yaml` is only a bootstrap fallback for a fresh
database with no configuration yet.

## Development shortcuts

To test signup, verification and password reset without an inbox, enable
console auth links on both sides and restart both servers:

```env
# backend/.env
DEV_AUTH_LINKS=true
```

```env
# frontend/.env
VITE_DEV_AUTH_LINKS=true
```

Auth links are then printed in the browser console as `[dev-auth]` lines.
No email is sent in this mode. Never enable these in production.

## Deploy on Vercel

Use two Vercel projects, one per directory. Neither deploys an `.env`
file: everything is read from the environment variables you set in the
Vercel dashboard.

**Frontend project** (root directory `frontend`)

- Build command `npm run build`, output directory `dist` (Vite is
  detected automatically).
- `frontend/vercel.json` rewrites every path to `index.html`, so
  refreshing on a client-side route works.
- Environment variables, needed at build time:
  - `VITE_SUPABASE_URL`
  - `VITE_SUPABASE_ANON_KEY`
  - `VITE_API_BASE_URL` - the URL of the backend project, no trailing
    slash. A production build that still points at localhost prints a
    loud error in the browser console instead of failing with CORS.

**Backend project** (root directory `backend`)

- Vercel installs `backend/requirements.txt` and runs `backend/index.py`,
  which puts `src/` on the path and exposes the FastAPI app.
- `backend/.vercelignore` keeps tests, scripts, virtualenvs and `.env`
  out of the deployed bundle.
- Environment variables:
  - `SUPABASE_URL`
  - `SUPABASE_SERVICE_ROLE_KEY`
  - `SKILL_GRAPH_SOURCE=supabase`
  - `CORS_ORIGINS` - the frontend origin, for example
    `https://your-app.vercel.app`
  - optional: `TYPESAFE_API_KEY`, `JEV_ONLY`, and any provider keys you
    want as a bootstrap fallback

**Two things that bite people**

- Resume and JD parsing call a model and can run longer than the default
  function duration. On a paid plan, raise `maxDuration` for the backend
  function (see `functions` in Vercel's `vercel.json` docs); on the free
  plan long parses will time out and the job stays retryable.
- Set the Supabase Site URL and Redirect URLs to your deployed origins
  (step 1 of this guide) or sign-in emails will link back to localhost.

## Tests

```bash
# frontend
cd frontend
npm run test
npm run lint
npm run build

# backend
cd backend
python -m pytest
```

## Troubleshooting

- **Port conflicts:** pick another port for the backend and set
  `VITE_API_BASE_URL` to exactly the same address.
- **"Redirect URL not allowed":** the `/auth/confirm` redirect is missing
  from Supabase URL Configuration.
- **Nobody can verify their email:** Supabase is rate limiting the
  built-in sender (see step 2). Configure SMTP, or use the console links
  while developing.
- **Supabase cannot delete a user ("Database error deleting user"):**
  some table has a foreign key that is neither cascade nor set null in the
  chain from `auth.users`, so the delete is aborted. Run
  `supabase_user_delete_fix.sql` in the SQL editor; it finds those keys and
  rebuilds them. Note the platform itself never deletes auth users:
  Admin -> Users -> Deactivate is the supported path.
- **Permission denied on a table:** make sure every SQL file from step 1
  was run. If profile tables reject writes on an older database, also run
  `supabase_profile_rls_fix.sql`.
- **Frontend ignores a changed `.env`:** stop and restart `npm run dev`.
- **Graph shows placeholder data:** set `SKILL_GRAPH_SOURCE=supabase` and
  restart the backend.
