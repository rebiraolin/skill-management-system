# Skill Management System

**[Try the live demo](https://skill-management-system-zeta.vercel.app)** (no account needed)

A web app that answers two questions for a company:

- **An employee:** what am I missing for the role I want, and what should I learn first?
- **The training team:** which skills is the company short of, and what should we train first?

Built together by Rebira Oli and Biniyam G., a team of two, during a full-time internship
at MMCY (Jul to Oct 2026). This is a portfolio version, published with permission. Every
employee in it is made up.

![An employee's plan: 50% ready for the target role, with suggested next skills](docs/images/employee-plan.jpg)

## The idea

A list of skills does not tell you what to learn first. Skills depend on each other: you
need containers before container orchestration. So the app stores skills as a **graph**,
with 379 skills and 668 links between them, and 46 roles that each ask for certain skills at
certain levels (0 to 5).

With the graph, the app can:

- compare a person with a role, including roles that accept a choice, such as AWS, GCP or Azure
- put the missing skills in an order that can really be learned
- show which skills unlock the most others
- raise the skills underneath when a skill is added, and say why

![Part of the skill graph, coloured by how many people meet each requirement](docs/images/skill-graph.jpg)

## What the training team sees

![Company-wide totals for 120 made-up employees](docs/images/team-overview.jpg)

The dashboard shows who is close to each role, which skills only one person holds, and what
to train first. The training priority is a simple formula that anyone can check:

```text
priority = people whose target role needs the skill
         × people who are below the needed level
         × (1 + average number of levels missing)
```

![Skills ranked by training priority](docs/images/training-priority.jpg)

## Where AI is used, and where it is not

**Rules, not AI, decide the results.** Gaps, readiness, learning order and team numbers come from
ordinary code, so the same input always gives the same answer and the result can be explained
to the employee.

AI only helps with language: reading a résumé or job description, writing quiz questions,
and understanding questions typed into the search box. It is optional. The public demo runs
without it, so the quiz and résumé upload are off and the search matches names only.

## How it is built

| Part | Technology |
| --- | --- |
| Website | React, Vite, Tailwind CSS, D3, Recharts |
| Server | Python, FastAPI |
| Database, login, files | Supabase (PostgreSQL) |

**Privacy is enforced in the database.** Row-level security rules let an employee read only
their own records, even if someone skips the website and calls the database directly.

**The demo needs no account.** The server signs the visitor in to a shared, made-up account and
puts it back to its starting state each time. The password never reaches the browser.

```text
frontend/   website
backend/    server, business rules, tests and data scripts
supabase/   one SQL file that creates the whole database
docs/       notes and images
```

## Run it

You need Python 3.11+, Node.js 20+ and a free Supabase project.

1. In the Supabase SQL editor, run `supabase/demo_setup.sql`, then `supabase_public_demo.sql`.
2. Copy `backend/.env.example` to `backend/.env` and `frontend/.env.example` to `frontend/.env`,
   and fill in the Supabase values. For the demo buttons, set `PUBLIC_DEMO=true` and a
   `DEMO_EMPLOYEE_PASSWORD` in the first file, and `VITE_PUBLIC_DEMO=true` in the second.
3. Install and load the sample data:

   ```bash
   cd backend
   python -m venv .venv
   source .venv/bin/activate        # Windows: .venv\Scripts\activate
   pip install -e .
   python scripts/seed_database.py
   python scripts/generate_fake_employees.py
   python scripts/import_fake_employees.py
   python scripts/save_demo_accounts.py
   python -m uvicorn skill_gap_system.api.main:app --app-dir src --port 8001
   ```

4. In a second terminal:

   ```bash
   cd frontend
   npm install
   npm run dev
   ```

[SETUP.md](SETUP.md) covers AI providers, email and deployment.

## Tests

```bash
cd backend && pip install pytest && python -m pytest     # 287 tests
cd frontend && npm test            # 70 tests
```

## Limits

- Skill levels are mostly self-reported, so results are only as honest as the answers.
- Readiness counts every requirement equally. Someone can be "50% ready" and still lack the
  most important skill for the role.
- The sample employees are generated, so the team numbers show how the app works and say
  nothing about a real company.
- Visitors to the public demo share one account per role. Opening the demo resets it, which
  can undo changes another visitor is making.
