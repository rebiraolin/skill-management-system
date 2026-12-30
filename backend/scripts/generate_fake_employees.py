"""Generate realistic Acme employee data (v4: target-dominant + varied humans).

Per employee:
  - current_role: Acme R&D job (experience truth). target_role: aspiration,
    ~10% null. Target selection favours same-role / same-family step-up /
    overlapping lateral moves.
  - skills are TARGET-DOMINANT: ~80% from target mandatory + one stack option
    per alt group, jittered by per-person archetype (strong / steady /
    stretched / newcomer). Extras capped at 2-4: 1-hop skill_links neighbours,
    previous-stack residue, foundational git/agile, max 1 same-category
    interest. No level-1 clutter: below-required floors at 2 unless the
    requirement itself is 1; deeper gaps become omits (listed disjointly).
  - cascade parity with the platform: after levels are set, requires-edges
    are enforced upwards (pred bumped to edge level, source='cascade'), the
    same rule POST /cascade and /cascade-batch apply via
    skill_analysis/cascade.py. Imported rows are then indistinguishable from
    UI-produced data (direct=self_assessed, auto=cascade).
  - variety: 6 bio templates, varied experience blurbs, 10+ achievement
    templates, seniors sometimes carry awards/publications, varied tenure,
    education, certs.

Ethiopian names / locations / universities. Current employer always Acme.
JSON only — import after manual review.
"""
from __future__ import annotations

import json
import os
import random
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from supabase import create_client

# backend/ folder; same anchor as src/skill_gap_system/config.py so the
# scripts pick up the same .env no matter the working directory.
REPO_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(dotenv_path=REPO_ROOT / ".env", override=False)

SUPABASE_URL = os.environ.get("SUPABASE_URL", "")
SUPABASE_SERVICE_ROLE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")

DEFAULT_PASSWORD = os.environ.get("DEMO_EMPLOYEE_PASSWORD", "")
OUTPUT_FILE = Path(__file__).resolve().parents[1] / "data" / "fake_employees.json"
NUM_EMPLOYEES = 120
P_NO_TARGET = 0.10

random.seed(20260924)

FIRST_NAMES = [
    "Abebe", "Abel", "Abenezer", "Amanuel", "Aron", "Aschalew", "Bekele", "Bereket",
    "Binyam", "Dawit", "Degsew", "Endalkachew", "Eyoab", "Eyob", "Fikru", "Fitsum",
    "Gedion", "Girma", "Haile", "Henok", "Kaleab", "Kebede", "Kirubel", "Meron",
    "Mesfin", "Mikiyas", "Nahom", "Natnael", "Robel", "Samuel", "Solomon", "Tamrat",
    "Tesfaye", "Tewodros", "Tsion", "Yared", "Yonas", "Zerihun",
    "Almaz", "Aster", "Bethlehem", "Chaltu", "Dereje", "Eyerusalem", "Frehiwot",
    "Genet", "Hanna", "Hirut", "Hiwot", "Kidan", "Lemlem", "Lulit", "Mekdes",
    "Meseret", "Nardos", "Nigist", "Rahel", "Selam", "Senait", "Tigist", "Yodit",
]
LAST_NAMES = [
    "Tesfaye", "Alemu", "Bekele", "Tadesse", "Haile", "Girma", "Hailu", "Worku",
    "Demisse", "Teshome", "Abate", "Assefa", "Berhe", "Desta", "Fikre", "Gebremariam",
    "Gebreslassie", "Kebede", "Lemma", "Mulugeta", "Negash", "Tsegaye", "Wolde",
    "Yimer", "Ayele", "Balcha", "Chernet", "Dagnachew", "Esubalew", "Fanta",
    "Getachew", "Habte", "Jemal", "Kifle", "Mamo", "Tilahun", "Woldemariam", "Zewdie",
]
LOCATIONS_WEIGHTED = (
    ["Addis Ababa, Ethiopia"] * 70 + ["Hawassa, Ethiopia"] * 8
    + ["Adama, Ethiopia"] * 6 + ["Dire Dawa, Ethiopia"] * 5
    + ["Bahir Dar, Ethiopia"] * 4 + ["Mekelle, Ethiopia"] * 3
    + ["Jimma, Ethiopia"] * 2 + ["Gondar, Ethiopia"] * 1
    + ["Remote (Ethiopia)"] * 1
)
UNIVERSITIES = [
    "Addis Ababa University", "Addis Ababa Institute of Technology",
    "Addis Ababa Science and Technology University", "Bahir Dar University",
    "Hawassa University", "Jimma University", "Mekelle University",
    "Adama Science and Technology University", "Dire Dawa University",
    "Arba Minch University", "University of Gondar", "Haramaya University",
]
PREVIOUS_EMPLOYERS = [
    "Ethio Telecom", "Safaricom Ethiopia",
    "Commercial Bank of Ethiopia (IT Division)", "Zemen Bank (Digital Banking)",
    "Ministry of Innovation and Technology",
    "Information Network Security Administration (INSA)", "iCog Labs",
    "Gebeya", "Chapa Financial Technologies", "Yenepay", "Apposit",
    "ZalaTech", "EagleLion System Technology",
    "Hawassa Industrial Park (IT Services)",
]
FAMILY_CERTS = {
    "cloud": [("AWS Certified Solutions Architect - Associate", "Amazon Web Services"),
              ("Microsoft Certified: Azure Fundamentals", "Microsoft")],
    "devops": [("Certified Kubernetes Administrator (CKA)", "CNCF"),
               ("HashiCorp Certified: Terraform Associate", "HashiCorp")],
    "data": [("Snowflake SnowPro Core Certification", "Snowflake"),
             ("Databricks Certified Data Engineer Associate", "Databricks")],
    "security": [("CompTIA Security+", "CompTIA"),
                 ("Certified Ethical Hacker (CEH)", "EC-Council")],
    "agile": [("Professional Scrum Master (PSM)", "Scrum.org"),
              ("Certified ScrumMaster (CSM)", "Scrum Alliance")],
}

BIO_TEMPLATES = [
    "{name} is a {cur} in Acme's R&D department ({city}) with {yrs} years of experience. {tgt} Strongest in {strong}.",
    "{name} works as {cur} at Acme R&D in {city}. {yrs} years in the industry. {tgt} Go-to areas: {strong}.",
    "Acme R&D {cur} based in {city}, {name} brings {yrs} years of experience. {tgt} Known for {strong}.",
    "{name} ({cur}, Acme R&D, {city}) — {yrs} years building software. {tgt} Depth in {strong}.",
    "As {cur} in Acme's R&D team, {name} has spent {yrs} years shipping products. {tgt} Strongest: {strong}.",
    "{name} joined Acme R&D as {cur} and works from {city} with {yrs} years of experience. {tgt} Focus: {strong}.",
]
EXP_BLURBS = [
    "Shipped features with {a} in a cross-functional product team.",
    "Built and operated services around {a}; shared on-call ownership.",
    "Delivered {a} improvements measured against team SLOs.",
    "Partnered with designers and PMs to land {a} work end to end.",
    "Maintained legacy modules while rolling out {a} incrementally.",
]
ACHIEVEMENTS_POOL = [
    ("Cut deployment time with a leaner CI pipeline", "Release went from weekly to daily with fewer rollbacks."),
    ("Stabilised a flaky service the team depended on", "P99 latency halved after a focused profiling effort."),
    ("Led an internal workshop series", "Ran hands-on sessions that onboarded five engineers faster."),
    ("Migrated a critical module without downtime", "Strangler-fig approach kept customers unaffected."),
    ("Built an internal dashboard people actually use", "Replaced spreadsheet status updates for two teams."),
    ("Drove a cost-saving cleanup", "Retired idle resources and cut the monthly bill noticeably."),
    ("Mentored an intern to a return offer", "Weekly pairing and a scoped starter project."),
    ("Wrote the runbook nobody had written", "Incidents now resolve in half the time."),
    ("Prototyped an AI-assisted triage flow", "Adopted by support for first-pass ticket routing."),
    ("Hardened auth on a customer-facing app", "Closed audit findings ahead of schedule."),
    ("Improved test coverage on core paths", "Flaky-suite complaints dropped sharply."),
    ("Shipped an offline-tolerant client update", "Field teams in low-connectivity areas stayed productive."),
]

SENIORITY_RANK = {"junior": 0, "mid": 1, "senior": 2}
ARCHETYPES = ["strong", "steady", "steady", "stretched", "newcomer"]


def classify_role(role_name: str) -> tuple[str, str, int, int]:
    low = role_name.lower()
    if any(k in low for k in ["senior", "lead", "principal", "architect", "manager"]):
        seniority, yrs = "senior", (6, 14)
    elif any(k in low for k in ["junior", "entry", "data entry"]):
        seniority, yrs = "junior", (0, 2)
    elif "mid-level" in low or "mid " in low:
        seniority, yrs = "mid", (3, 6)
    else:
        seniority, yrs = "mid", (2, 8)
    if any(k in low for k in ["security", "cyber"]):
        family = "security"
    elif any(k in low for k in ["design", "ux", "ui ", "ui/", "graphic", "figma"]):
        family = "design"
    elif any(k in low for k in ["qa", "test"]):
        family = "qa"
    elif any(k in low for k in ["devops", "cloud", "snowflake", "platform", "sre"]):
        family = "devops"
    elif any(k in low for k in ["data engineer", "data analyst", "data modeling", "database", "data entry"]):
        family = "data"
    elif any(k in low for k in ["ai", " ml", "ml ", "machine learning", "prompt", "llm"]):
        family = "ai"
    elif any(k in low for k in ["frontend", "front-end", "react", "vue", "angular", "webflow", "shopify", "hubspot", "wordpress"]):
        family = "frontend"
    elif any(k in low for k in ["backend", ".net", "dotnet", "java", "python", "php", "node"]):
        family = "backend"
    elif "full" in low and "stack" in low:
        family = "fullstack"
    else:
        family = "software"
    return seniority, family, yrs[0], yrs[1]


def pick_stack(role_id, groups_by_role, options_by_group, opt_skills_by_option,
               skill_key_by_id):
    choices, skill_map = [], {}
    for g in sorted(groups_by_role.get(role_id, []), key=lambda x: x["group_key"]):
        opts = options_by_group.get(g["id"], [])
        if not opts:
            continue
        opt = random.choice(opts)
        lst = [(skill_key_by_id[os["skill_id"]], int(os["required_level"]))
               for os in opt_skills_by_option.get(opt["id"], [])
               if os["skill_id"] in skill_key_by_id]
        choices.append({"group_label": g["group_label"], "chosen_option": opt["label"],
                        "skills": [{"skill_key": k, "required_level": lv} for k, lv in lst]})
        for k, lv in lst:
            skill_map[k] = max(skill_map.get(k, 0), lv)
    return choices, skill_map


def main() -> None:
    if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY:
        raise SystemExit(
            "Missing SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY. "
            f"Set them in {REPO_ROOT / '.env'} (see .env.example) and retry."
        )
    client = create_client(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY)
    print("Fetching live DB data...")
    skills = client.table("skills").select("id,skill_key,label,category").execute().data
    roles = client.table("roles").select("id,role_key,name").execute().data
    reqs = client.table("role_requirements").select("role_id,skill_id,required_level").execute().data
    groups = client.table("role_alternative_groups").select("id,role_id,group_key,group_label").execute().data
    options = client.table("role_alternative_options").select("id,group_id,label").execute().data
    opt_skills = client.table("role_alternative_option_skills").select("option_id,skill_id,required_level").execute().data
    links = client.table("skill_links").select("source_skill_id,target_skill_id,kind,required_level").execute().data

    skill_key_by_id = {s["id"]: s["skill_key"] for s in skills}
    label_by_key = {s["skill_key"]: s["label"] for s in skills}
    cat_by_key = {s["skill_key"]: s["category"] for s in skills}
    keys_by_cat: dict[str, list[str]] = defaultdict(list)
    for s in skills:
        keys_by_cat[s["category"]].append(s["skill_key"])

    reqs_by_role: dict[str, list[dict]] = defaultdict(list)
    for r in reqs:
        reqs_by_role[r["role_id"]].append(r)
    groups_by_role: dict[str, list[dict]] = defaultdict(list)
    for g in groups:
        groups_by_role[g["role_id"]].append(g)
    options_by_group: dict[str, list[dict]] = defaultdict(list)
    for o in options:
        options_by_group[o["group_id"]].append(o)
    opt_skills_by_option: dict[str, list[dict]] = defaultdict(list)
    for os in opt_skills:
        opt_skills_by_option[os["option_id"]].append(os)

    requires_preds: dict[str, list[tuple[str, int]]] = defaultdict(list)
    neighbours: dict[str, list[str]] = defaultdict(list)
    for l in links:
        src, tgt = skill_key_by_id.get(l["source_skill_id"]), skill_key_by_id.get(l["target_skill_id"])
        if not src or not tgt or src == tgt:
            continue
        neighbours[tgt].append(src)
        neighbours[src].append(tgt)
        if l.get("kind") == "requires":
            requires_preds[tgt].append((src, int(l.get("required_level", 1))))

    usable = [r for r in roles if reqs_by_role.get(r["id"])]
    print(f"  skills={len(skills)} roles={len(roles)} usable={len(usable)} links={len(links)}")

    meta = {r["id"]: classify_role(r["name"]) for r in usable}
    fam_roles: dict[str, list[dict]] = defaultdict(list)
    for r in usable:
        fam_roles[meta[r["id"]][1]].append(r)
    full_skillset = {}
    for r in usable:
        s = {skill_key_by_id[x["skill_id"]] for x in reqs_by_role[r["id"]] if x["skill_id"] in skill_key_by_id}
        for g in groups_by_role.get(r["id"], []):
            for o in options_by_group.get(g["id"], []):
                for os in opt_skills_by_option.get(o["id"], []):
                    if os["skill_id"] in skill_key_by_id:
                        s.add(skill_key_by_id[os["skill_id"]])
        full_skillset[r["id"]] = s

    # Anchor-first assignment: every usable role gets >=2 anchors (people
    # whose skills center on it), so L&D readiness always shows a cohort.
    # Current job is then a plausible stepping stone toward the anchor.
    anchor_seq = [usable[i % len(usable)] for i in range(NUM_EMPLOYEES)]
    random.shuffle(anchor_seq)
    pairs: list[tuple[dict, dict | None]] = []
    for anchor_role in anchor_seq:
        if random.random() < P_NO_TARGET:
            pairs.append((anchor_role, None))
            continue
        if random.random() < 0.30:
            pairs.append((anchor_role, anchor_role))
            continue
        a_sen = SENIORITY_RANK[meta[anchor_role["id"]][0]]
        overlap = [r for r in usable if r["id"] != anchor_role["id"]
                   and len(full_skillset[r["id"]] & full_skillset[anchor_role["id"]]) >= 3]
        pool = [r for r in overlap if SENIORITY_RANK[meta[r["id"]][0]] <= a_sen] or overlap
        if not pool:
            pool = [r for r in fam_roles[meta[anchor_role["id"]][1]]
                    if r["id"] != anchor_role["id"]]
        cur_role = random.choice(pool) if pool else anchor_role
        pairs.append((cur_role, anchor_role))
    random.shuffle(pairs)
    name_pool = [f"{f} {l}" for f in FIRST_NAMES for l in LAST_NAMES]
    random.shuffle(name_pool)

    employees: list[dict[str, Any]] = []
    for idx, (cur, target) in enumerate(pairs, start=1):
        cur_id, cur_name = cur["id"], cur["name"]
        cur_sen, cur_fam, min_y, max_y = meta[cur_id]
        years_exp = random.randint(min_y, max_y)
        archetype = random.choice(ARCHETYPES)
        anchor_preview = target or cur
        if (SENIORITY_RANK[meta[anchor_preview["id"]][0]] - SENIORITY_RANK[cur_sen] >= 2
                and archetype == "strong"):
            archetype = "steady"  # juniors don't walk in Ready to senior roles
        full_name = name_pool[idx - 1]
        email = f"employee{idx:03d}@example.com"
        location = random.choice(LOCATIONS_WEIGHTED)
        city = location.split(",")[0]

        # anchor role for skills: target when set, else current
        anchor = target or cur
        anchor_mand = [(skill_key_by_id[r["skill_id"]], int(r["required_level"]))
                       for r in reqs_by_role[anchor["id"]] if r["skill_id"] in skill_key_by_id]
        anchor_stack_choices, anchor_stack_map = pick_stack(
            anchor["id"], groups_by_role, options_by_group, opt_skills_by_option, skill_key_by_id)
        anchor_req = dict(anchor_mand)
        for k, lv in anchor_stack_map.items():
            anchor_req[k] = max(anchor_req.get(k, 0), lv)

        # Per-person breadth factor: real professionals differ in how much of
        # a role's required breadth they've covered, not just in level. This
        # draws a coverage share that spreads profiles across the whole role
        # (tiny minority covers everything, median ~half, some are focused
        # specialists still early in the stack). Without it every anchor with
        # >=20 requirements produced a 20-skill clone under the hard cap.
        coverage = min(1.0, random.random() ** 2 + random.uniform(0.15, 0.35))

        # archetype -> FIXED missing budget on the anchor set, so the L&D
        # readiness pipeline (Ready=0, Close=1-2, Gap=3-5, Far=6+ missing,
        # mandatory + best stack combo) shows a real cohort per role instead
        # of an all-Far wall. Probabilistic omit/jitter can never overshoot:
        # counts are chosen, then assigned to random skills.
        keys = sorted(anchor_req)
        N = len(keys)
        # Narrow the archetype's missing budget to the uncovered tail: the
        # coverage draw above decides HOW MANY anchor skills are present,
        # the archetype only jitters around that draw.
        coverage_omits = N - max(1, round(coverage * N))
        if archetype == "strong":
            n_omit, n_below, exceed_p = coverage_omits, 0, 0.4
        elif archetype == "steady":
            n_omit = min(coverage_omits + random.randint(0, 1), N - 1)
            n_below = 1 if N - n_omit > 1 else 0
            exceed_p = 0.25
        elif archetype == "stretched":
            n_omit = min(coverage_omits + random.randint(1, 2), N - 1)
            n_below = 1 if N - n_omit > 1 else 0
            exceed_p = 0.2
        else:  # newcomer
            n_omit = min(coverage_omits + random.randint(2, 3), N - 1)
            n_below = 0 if N - n_omit <= 1 else 1
            exceed_p = 0.05
        if archetype == "strong":
            n_omit, n_below, exceed_p = 0, 0, 0.4
        elif archetype == "steady":
            n_omit, n_below = (1, 1) if N > 3 else (0, 1)
            if N <= 1:
                n_omit, n_below = 0, 0
            exceed_p = 0.25
        elif archetype == "stretched":
            n_omit, n_below = (1, 1) if N <= 8 else ((2, 2) if N <= 20 else (2, 3))
            exceed_p = 0.2
        else:  # newcomer
            n_omit, n_below = (1, 1) if N <= 10 else ((2, 2) if N <= 20 else (3, 2))
            exceed_p = 0.05

        random.shuffle(keys)
        omit_set = set(keys[:n_omit])
        below_pool = [k for k in keys if k not in omit_set and anchor_req[k] >= 2]
        random.shuffle(below_pool)
        # req==1 skills cannot go below (floor is meet); convert shortfall to omits,
        # but never omit the last remaining anchor skill
        shortfall = n_below - len(below_pool)
        if shortfall > 0:
            extra_omit = [k for k in keys if k not in omit_set and k not in below_pool][:shortfall]
            extra_omit = extra_omit[: max(0, N - len(omit_set) - 1)]
            omit_set.update(extra_omit)
            n_below = len(below_pool)
        below_set = set(below_pool[:n_below])

        emp: dict[str, dict] = {}
        omitted: list[str] = list(omit_set)
        for k in keys:
            if k in omit_set:
                continue
            lv = anchor_req[k]
            if k in below_set:
                level = max(2, lv - 1)
            elif random.random() < exceed_p:
                level = min(5, lv + 1)
            else:
                level = lv
            emp[k] = {"skill_key": k, "level": level, "source": "self_assessed",
                      "origin": "target-mandatory" if target else "current-mandatory",
                      "anchor_required": lv}
        for sk in anchor_stack_map:
            if sk in emp:
                emp[sk]["origin"] = "target-stack" if target else "current-stack"

        # small extras (cap keeps profile target-dominant)
        present = set(emp)
        extras: list[tuple[str, int, str]] = []
        nb_cands = []
        for k in list(present):
            for nb in neighbours.get(k, []):
                if nb not in present and nb not in nb_cands:
                    nb_cands.append(nb)
        random.shuffle(nb_cands)
        for nb in nb_cands[:2]:
            extras.append((nb, random.randint(2, 3), "adjacent"))
        if random.random() < 0.4:
            for fk in ("git", "agile"):
                if fk in skill_key_by_id.values() and fk not in present and len(extras) < 4:
                    extras.append((fk, random.randint(2, 3), "foundational"))
                    break
        if len(extras) < 4 and random.random() < 0.35:
            anchor_cats = list({cat_by_key.get(k, "") for k in present if cat_by_key.get(k)})
            random.shuffle(anchor_cats)
            for cat in anchor_cats:
                cands = [k for k in keys_by_cat.get(cat, []) if k not in present]
                random.shuffle(cands)
                if cands:
                    extras.append((cands[0], 2, "interest"))
                    break
        for k, lv, org in extras:
            if k not in emp:
                emp[k] = {"skill_key": k, "level": lv, "source": "self_assessed",
                          "origin": org, "anchor_required": None}

        # cascade parity: enforce requires-edges upwards (platform rule)
        for _ in range(10):
            changed = False
            for skill_k, lv in list(((k, v["level"]) for k, v in emp.items())):
                for pred, req_lv in requires_preds.get(skill_k, []):
                    if emp.get(pred, {}).get("level", 0) < req_lv:
                        if pred in emp:
                            if req_lv > emp[pred]["level"]:
                                emp[pred]["level"] = req_lv
                                changed = True
                        else:
                            emp[pred] = {"skill_key": pred, "level": req_lv,
                                         "source": "cascade", "origin": "cascade",
                                         "anchor_required": None}
                            changed = True
            if not changed:
                break

        # Profile-size governor: the platform's cascade rule is transitive
        # (cascade.py), so a handful of assessed skills legitimately pulls in
        # its whole prerequisite closure — cascade is ~60% of all skill rows,
        # and unbounded profiles reach 30-70 rows. But a single fixed cap is
        # what once piled 74% of the company onto "exactly 20 skills", so the
        # bound varies per person (wider for seniors) and trimming keeps the
        # deepest cascade rows, exactly like v5 did minus the shared plateau.
        if cur_sen == "senior":
            ceiling = random.randint(18, 30)
        elif cur_sen == "mid":
            ceiling = random.randint(14, 24)
        else:  # junior
            ceiling = random.randint(10, 18)
        items = list(emp.values())
        core = [s for s in items if s["origin"] in
                ("target-mandatory", "target-stack", "current-mandatory", "current-stack")]
        extra = [s for s in items if s["origin"] not in
                 ("target-mandatory", "target-stack", "current-mandatory", "current-stack", "cascade")]
        casc = [s for s in items if s["origin"] == "cascade"]
        extra = extra[:4]
        skills_list = sorted(core + casc + extra, key=lambda s: (s["origin"], s["skill_key"]))
        if len(skills_list) > ceiling:
            # trim weakest cascade/extra rows first, never core
            skills_list = sorted(core, key=lambda s: s["skill_key"]) + sorted(
                casc + extra, key=lambda s: (-s["level"], s["skill_key"]))[: max(0, ceiling - len(core))]
            skills_list.sort(key=lambda s: (s["origin"], s["skill_key"]))

        strongest = sorted([s for s in skills_list if s.get("anchor_required")],
                           key=lambda s: (-s["level"], s["skill_key"]))[:3]
        strong_labels = [label_by_key.get(s["skill_key"], s["skill_key"]) for s in strongest]
        if target is None:
            tgt_s = "No target role set yet — focused on deepening current craft."
        elif target["id"] == cur_id:
            tgt_s = f"Aiming to keep growing as {cur_name}."
        else:
            tgt_s = f"Working toward {target['name']}."
        bio = random.choice(BIO_TEMPLATES).format(
            name=full_name, cur=cur_name, city=city, yrs=years_exp,
            tgt=tgt_s, strong=", ".join(strong_labels) or cur_name)

        prev_title = cur_name
        for p in ("Senior ", "Lead ", "Principal "):
            if prev_title.startswith(p):
                prev_title = prev_title[len(p):]
                break
        current_year = date.today().year
        acme_start = current_year
        experiences = []
        if years_exp >= 1:
            prev_start_year = current_year - years_exp
            tenure_at_acme = random.randint(1, min(3, years_exp))
            acme_start = current_year - tenure_at_acme
            if acme_start > prev_start_year:
                blurb = random.choice(EXP_BLURBS).format(a=" and ".join(strong_labels[:2]) or cur_name)
                experiences.append({
                    "company": random.choice(PREVIOUS_EMPLOYERS), "job_title": prev_title,
                    "start_date": f"{prev_start_year}-07-01", "end_date": f"{acme_start}-06-30",
                    "description": blurb, "sort_order": 0})
                if cur_sen == "senior" and years_exp >= 8 and random.random() < 0.35:
                    experiences.insert(0, {
                        "company": random.choice(PREVIOUS_EMPLOYERS), "job_title": prev_title,
                        "start_date": f"{prev_start_year}-07-01", "end_date": f"{prev_start_year + 2}-06-30",
                        "description": random.choice(EXP_BLURBS).format(a=strong_labels[-1] if strong_labels else cur_name),
                        "sort_order": 0})
                    for j, x in enumerate(experiences):
                        x["sort_order"] = j
            else:
                acme_start = prev_start_year
        experiences.append({
            "company": "Acme", "job_title": cur_name,
            "start_date": f"{acme_start}-07-01", "end_date": None,
            "description": f"Member of the Acme R&D department as {cur_name}.",
            "sort_order": len(experiences)})

        fam_for_edu = meta[(target or cur)["id"]][1]
        field = {"data": "Data Science", "security": "Cybersecurity",
                 "design": "Human-Computer Interaction", "ai": "Artificial Intelligence",
                 "qa": "Software Engineering"}.get(fam_for_edu, "Computer Science")
        grad_year = max(2008, min(2024, current_year - years_exp - 1 if years_exp >= 1 else current_year - 1))
        education = [{"institution": random.choice(UNIVERSITIES),
                      "degree": "Master of Science" if cur_sen == "senior" and random.random() < 0.5 else "Bachelor of Science",
                      "field_of_study": field, "start_date": f"{grad_year - 4}-09-01", "sort_order": 0}]

        cert_pool: list[tuple[str, str]] = []
        blob = f"{cur_name} {(target['name'] if target else '')}".lower()
        if any(k in blob for k in ["aws", "azure", "gcp", "cloud", "devops", "kubernetes", "snowflake"]):
            cert_pool += FAMILY_CERTS["cloud"] + FAMILY_CERTS["devops"]
        if "data" in blob or cur_fam == "data":
            cert_pool += FAMILY_CERTS["data"]
        if "secur" in blob or "cyber" in blob:
            cert_pool += FAMILY_CERTS["security"]
        if "agile" in blob or "scrum" in blob or cur_sen == "senior":
            cert_pool += FAMILY_CERTS["agile"]
        certifications = []
        if cert_pool and random.random() < 0.55:
            for j, (cname, issuer) in enumerate(random.sample(cert_pool, min(len(cert_pool), random.randint(1, 2)))):
                iy = random.randint(2021, 2024)
                certifications.append({"name": cname, "issuer": issuer,
                                       "issue_date": f"{iy}-{(idx % 12) + 1:02d}-15",
                                       "expiry_date": f"{iy + 3}-{(idx % 12) + 1:02d}-15",
                                       "credential_id": f"Acme-{idx:03d}-{j+1}",
                                       "credential_url": None, "sort_order": j})

        awards, publications = [], []
        if cur_sen == "senior" and random.random() < 0.30:
            awards.append({"title": random.choice(["Innovation Award", "Technical Excellence Award", "Mentor of the Year"]),
                           "issuer": "Acme", "date": f"{current_year - 1}-{(idx % 12) + 1:02d}-10",
                           "description": "Recognised within Acme R&D.", "sort_order": 0})
        if (fam_for_edu == "ai" or cur_sen == "senior") and random.random() < 0.18:
            publications.append({"title": f"Applied {strong_labels[0]} lessons from Acme R&D" if strong_labels else "Notes from Acme R&D practice",
                                 "publisher": random.choice(["IEEE", "ACM"]), "publication_date": f"{current_year - 1}-06-01",
                                 "url": None, "summary": "Practice report from delivery work.", "sort_order": 0})

        ach_title, ach_desc = random.choice(ACHIEVEMENTS_POOL)
        achievements = [{"title": ach_title, "description": ach_desc, "context": "At Acme",
                         "date": f"{current_year - 1}-11-01", "sort_order": 0}]
        if random.random() < 0.30:
            t2, d2 = random.choice(ACHIEVEMENTS_POOL)
            if t2 != ach_title:
                achievements.append({"title": t2, "description": d2, "context": "At Acme",
                                     "date": f"{current_year - 2}-05-01", "sort_order": 1})

        employees.append({
            "email": email, "full_name": full_name, "display_name": f"Employee {idx}",
            "user_type": "employee",
            "current_role_id": cur_id, "current_role_key": cur["role_key"], "current_role_name": cur_name,
            "target_role_id": target["id"] if target else None,
            "target_role_key": target["role_key"] if target else None,
            "target_role_name": target["name"] if target else None,
            "target_stack_choices": anchor_stack_choices if target else [],
            "omitted_target_skills": sorted(set(omitted) - {s["skill_key"] for s in skills_list}),
            "bio": bio, "location": location,
            "linkedin_url": f"https://linkedin.com/in/employee{idx:03d}-acme",
            "password": DEFAULT_PASSWORD, "years_experience": years_exp,
            "archetype": archetype,
            "skills": skills_list, "experience": experiences, "education": education,
            "certifications": certifications, "publications": publications, "awards": awards,
            "achievements": achievements,
            "_anchor_id": anchor["id"],
            "_anchor_req": anchor_req,
        })

    # Guarantee pass: every usable role shows a Ready/Close cohort in L&D.
    # Anchors were budgeted for it, but extras/cascade aside, verify against
    # the anchor set and top up the closest anchored employee if needed.
    by_anchor: dict[str, list[int]] = defaultdict(list)
    for i, e in enumerate(employees):
        by_anchor[e["_anchor_id"]].append(i)
    topped_up = 0
    for role_id, idxs in by_anchor.items():
        def anchor_missing(e):
            lv = {s["skill_key"]: s["level"] for s in e["skills"]}
            return sum(lv.get(k, 0) < v for k, v in e["_anchor_req"].items())
        best_i = min(idxs, key=lambda i: anchor_missing(employees[i]))
        while anchor_missing(employees[best_i]) > 1:
            e = employees[best_i]
            lv = {s["skill_key"]: s["level"] for s in e["skills"]}
            fixed = False
            for k, v in sorted(e["_anchor_req"].items()):
                if lv.get(k, 0) < v:
                    hit = next((s for s in e["skills"] if s["skill_key"] == k), None)
                    if hit is not None:
                        hit["level"] = v
                    else:
                        e["skills"].append({"skill_key": k, "level": v,
                                           "source": "self_assessed",
                                           "origin": "target-mandatory",
                                           "anchor_required": v})
                        e["omitted_target_skills"] = [
                            o for o in e["omitted_target_skills"] if o != k]
                    topped_up += 1
                    fixed = True
                    break
            if not fixed:
                break
    print(f"  guarantee pass: topped up {topped_up} anchor skills")
    for e in employees:
        del e["_anchor_id"]
        del e["_anchor_req"]

    output = {
        "generated_at": date.today().isoformat(),
        "generator": "v6 coverage-breadth profiles + missing budgets + readiness guarantee + cascade parity",
        "total_employees": len(employees),
        "default_password": DEFAULT_PASSWORD,
        "note": "Review before import. Skills anchor on target (or current when no target); origin marks provenance; source=cascade rows are platform-identical auto-fill.",
        "employees": employees,
    }
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_FILE.write_text(json.dumps(output, indent=2), encoding="utf-8")
    print(f"Wrote {len(employees)} employees to {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
