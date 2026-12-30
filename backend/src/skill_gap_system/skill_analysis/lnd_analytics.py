"""L&D analytics (aggregate workforce statistics).

Pure-function module: takes a graph context, a list of employee snapshots
(id + name + levels dict + skill sources), and a list of RoleView objects,
returns the data structures the L&D dashboard needs.

All metrics account for alternative stacks, an employee is considered to
have a gap if they don't meet all mandatory requirements AND at least one
complete alternative stack per group (per the platform spec).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from skill_gap_system.skill_analysis.learning_paths import RoleView
from skill_gap_system.skill_analysis.skill_graph import SkillGraphContext


# ------------------------------------------------------------------
# Data classes
# ------------------------------------------------------------------

@dataclass
class EmployeeSnapshot:
    employee_id: str
    name: str
    levels: dict[str, int] = field(default_factory=dict)
    sources: dict[str, str] = field(default_factory=dict)
    target_role_id: str | None = None


@dataclass
class WorkforceOverview:
    employee_count: int
    role_count: int
    total_skills: int
    avg_skills_per_employee: float
    median_skills_per_employee: float
    avg_skill_level: float
    employees_without_skills: int
    skills_with_demand: int
    skills_with_gaps: int
    total_training_demand: float  # gap-points across all employees/roles
    individual_gap_instances: int
    novice_level_share: float    # % of recorded levels at 1-2
    expert_level_share: float    # % of recorded levels at 4-5


@dataclass
class CompositionRow:
    bucket: str
    label: str
    count: int


@dataclass
class ExpertiseDepth:
    novice: int       # levels 1-2
    independent: int  # level 3
    expert: int       # levels 4-5
    total: int


@dataclass
class GapDemandRow:
    skill: str
    label: str
    demand: int
    short_count: int
    gap_points: float


@dataclass
class RoleDemandRequirement:
    role_id: str
    role_name: str
    required_level: int


@dataclass
class RoleDemandMatrixRow:
    skill: str
    label: str
    demand: int
    requirements: list[RoleDemandRequirement]


@dataclass
class InternalMobilityRow:
    role_id: str
    name: str
    count: int
    ready: int
    close: int   # 1-2 skills missing
    avg_missing: float
    skills_keys: list[str]
    skill_levels: dict[str, int]   # skill -> max required level for this role
    covered: dict[str, int]        # skill -> cohort members meeting that level
    short_skills: list[str]        # demanded skills no cohort member meets


@dataclass
class ShallowCoverageRow:
    skill: str
    label: str
    holders: int      # employees with any recorded level
    qualified: int    # employees at the max required level
    max_req: int
    demand: int
    qualified_pct: float


@dataclass
class RolePipelineRow:
    role_id: str
    name: str
    ready: int
    close: int   # 1-2 missing
    gap: int     # 3-5 missing
    far: int     # 6+ missing
    total: int
    min_missing: int
    gap_points: float
    employees_with_gaps: int
    skills: list[str]
    skill_levels: dict[str, int]   # skill -> max required level for this role
    covered: dict[str, int]        # skill -> employees meeting that level
    short_skills: list[str]        # demanded skills nobody meets (zero coverage)


@dataclass
class BottleneckSkill:
    skill: str
    label: str
    unlock_score: int
    demand: int
    score: int   # unlock_score * (1 + demand * 2)


@dataclass
class TrainingPriorityRow:
    skill: str
    label: str
    demand: int
    short_count: int
    avg_gap: float
    priority: float


@dataclass
class BusFactorRow:
    skill: str
    label: str
    holders: int
    demand: int
    max_req: int
    risk: str   # 'critical' or 'high'
    recorded_holders: int = 0


@dataclass
class DistributionRow:
    skill: str
    label: str
    counts: list[int]   # index 0..5 -> level


@dataclass
class CategoryCoverageRow:
    category: str
    skills: int
    demanded: int
    avg_level: float
    coverage: float    # % of (employee, demanded skill) pairs with level >= 1
    employees_with_any: int  # breadth: employees holding >=1 category skill
    gap_points: float
    skills_keys: list[str]
    covered: dict[str, int]  # demanded skill -> employees holding it (L1+)


@dataclass
class TopHeldSkillRow:
    skill: str
    label: str
    holders: int
    avg_level: float
    demand: int


@dataclass
class LevelHistogram:
    counts: list[int]                # index 0..5 across all employee-skill pairs
    employees_without_skills: int


@dataclass
class SourceBreakdown:
    resume: int
    self_assessed: int
    cascade: int
    derived: int = 0
    other: int = 0


@dataclass
class LndReport:
    overview: WorkforceOverview
    role_pipeline: list[RolePipelineRow]
    high_leverage: list[BottleneckSkill]
    training_priority: list[TrainingPriorityRow]
    bus_factor: list[BusFactorRow]
    distribution: list[DistributionRow]
    category_coverage: list[CategoryCoverageRow]
    top_held: list[TopHeldSkillRow]
    level_histogram: LevelHistogram
    source_breakdown: SourceBreakdown
    internal_mobility: list[InternalMobilityRow]
    workforce_composition: list[CompositionRow]
    expertise_depth: ExpertiseDepth
    gap_demand: list[GapDemandRow]
    role_demand_matrix: list[RoleDemandMatrixRow]
    shallow_coverage: list[ShallowCoverageRow]

    def to_dict(self, graph: SkillGraphContext) -> dict:
        # Serialization boundary: EVERY float aggregate is rounded here, so
        # no binary float dust (e.g. 3 - 2.307 = 0.6930000000000001 from
        # float employee levels) ever reaches the dashboard. Sorting above
        # still uses the raw values, so rounding never changes row order.
        return {
            "overview": {
                "employee_count": self.overview.employee_count,
                "role_count": self.overview.role_count,
                "total_skills": self.overview.total_skills,
                "avg_skills_per_employee": self.overview.avg_skills_per_employee,
                "median_skills_per_employee": self.overview.median_skills_per_employee,
                "avg_skill_level": self.overview.avg_skill_level,
                "employees_without_skills": self.overview.employees_without_skills,
                "skills_with_demand": self.overview.skills_with_demand,
                "skills_with_gaps": self.overview.skills_with_gaps,
                "total_training_demand": round(self.overview.total_training_demand, 1),
                "individual_gap_instances": self.overview.individual_gap_instances,
                "novice_level_share": self.overview.novice_level_share,
                "expert_level_share": self.overview.expert_level_share,
            },
            "workforce_composition": [
                {
                    "bucket": r.bucket, "label": r.label, "count": r.count,
                }
                for r in self.workforce_composition
            ],
            "expertise_depth": {
                "novice": self.expertise_depth.novice,
                "independent": self.expertise_depth.independent,
                "expert": self.expertise_depth.expert,
                "total": self.expertise_depth.total,
            },
            "role_pipeline": [
                {
                    "role_id": r.role_id,
                    "name": r.name, "ready": r.ready, "close": r.close,
                    "gap": r.gap, "far": r.far, "total": r.total,
                    "min_missing": r.min_missing,
                    "gap_points": round(r.gap_points, 1),
                    "employees_with_gaps": r.employees_with_gaps,
                    "skills": r.skills,
                    "skill_levels": r.skill_levels,
                    "covered": r.covered,
                    "short_skills": r.short_skills,
                }
                for r in self.role_pipeline
            ],
            "high_leverage": [
                {
                    "skill": s.skill, "label": s.label,
                    "unlock_score": s.unlock_score, "demand": s.demand,
                    "score": s.score,
                }
                for s in self.high_leverage
            ],
            "training_priority": [
                {
                    "skill": s.skill, "label": s.label,
                    "demand": s.demand, "short_count": s.short_count,
                    "avg_gap": round(s.avg_gap, 1),
                    "priority": round(s.priority, 1),
                }
                for s in self.training_priority
            ],
            "bus_factor": [
                {
                    "skill": s.skill, "label": s.label,
                    "holders": s.holders, "demand": s.demand,
                    "max_req": s.max_req, "risk": s.risk,
                    "recorded_holders": s.recorded_holders,
                }
                for s in self.bus_factor
            ],
            "distribution": [
                {
                    "skill": s.skill, "label": s.label, "counts": s.counts,
                }
                for s in self.distribution
            ],
            "category_coverage": [
                {
                    "category": c.category, "skills": c.skills,
                    "demanded": c.demanded, "avg_level": round(c.avg_level, 2),
                    "coverage": round(c.coverage, 1),
                    "employees_with_any": c.employees_with_any,
                    "gap_points": round(c.gap_points, 1), "skills_keys": c.skills_keys,
                    "covered": c.covered,
                }
                for c in self.category_coverage
            ],
            "top_held": [
                {
                    "skill": s.skill, "label": s.label,
                    "holders": s.holders, "avg_level": round(s.avg_level, 2),
                    "demand": s.demand,
                }
                for s in self.top_held
            ],
            "level_histogram": {
                "counts": self.level_histogram.counts,
                "employees_without_skills": self.level_histogram.employees_without_skills,
            },
            "source_breakdown": {
                "resume": self.source_breakdown.resume,
                "self_assessed": self.source_breakdown.self_assessed,
                "cascade": self.source_breakdown.cascade,
                "derived": self.source_breakdown.derived,
                "other": self.source_breakdown.other,
            },
            "internal_mobility": [
                {
                    "role_id": m.role_id, "name": m.name, "count": m.count,
                    "ready": m.ready, "close": m.close,
                    "avg_missing": round(m.avg_missing, 1),
                    "skills_keys": m.skills_keys,
                    "skill_levels": m.skill_levels,
                    "covered": m.covered,
                    "short_skills": m.short_skills,
                }
                for m in self.internal_mobility
            ],
            "gap_demand": [
                {
                    "skill": g.skill, "label": g.label, "demand": g.demand,
                    "short_count": g.short_count, "gap_points": round(g.gap_points, 1),
                }
                for g in self.gap_demand
            ],
            "role_demand_matrix": [
                {
                    "skill": r.skill, "label": r.label, "demand": r.demand,
                    "requirements": [
                        {
                            "role_id": req.role_id,
                            "role_name": req.role_name,
                            "required_level": req.required_level,
                        }
                        for req in r.requirements
                    ],
                }
                for r in self.role_demand_matrix
            ],
            "shallow_coverage": [
                {
                    "skill": s.skill, "label": s.label,
                    "holders": s.holders, "qualified": s.qualified,
                    "max_req": s.max_req, "demand": s.demand,
                    "qualified_pct": round(s.qualified_pct, 1),
                }
                for s in self.shallow_coverage
            ],
        }


# ------------------------------------------------------------------
# Internal helpers
# ------------------------------------------------------------------

def _demand_count_for_skill(skill: str, roles: list[RoleView]) -> int:
    """How many roles demand `skill` (mandatory OR via an alternative
    option). Port of prototype.getDemandCount."""
    count = 0
    for r in roles:
        if skill in r.mandatory:
            count += 1
            continue
        found = False
        for options in r.alternative_groups.values():
            for _label, skills in options:
                if skill in skills:
                    found = True
                    break
            if found:
                break
        if found:
            count += 1
    return count


def _demanded_max_levels(roles: list[RoleView]) -> dict[str, float]:
    """Skill -> deepest level any role asks for (mandatory or alternative)."""
    out: dict[str, float] = {}
    for r in roles:
        for skill, lvl in r.mandatory.items():
            out[skill] = max(out.get(skill, 0), lvl)
        for options in r.alternative_groups.values():
            for _label, skills in options:
                for skill, lvl in skills.items():
                    out[skill] = max(out.get(skill, 0), lvl)
    return out


def _skills_held_buckets(
    nonzero_counts: list[int], target_buckets: int = 5
) -> list[tuple[int, int]]:
    """Consecutive (low, high) skills-held bands for the workforce
    composition chart, derived from the actual distribution.

    Fixed edges (1-5, 6-10, 11-15, 16+) collapse most real workforces
    into one huge "16+" band, so instead pick ~`target_buckets` edges
    spread across the quantiles of the nonzero counts. Each band then
    holds a comparable share of employees and stays informative. With
    few distinct values, one band per value is returned."""
    distinct = sorted(set(nonzero_counts))
    if len(distinct) <= target_buckets:
        return [(v, v) for v in distinct]
    edges = sorted(
        {
            distinct[round(i * (len(distinct) - 1) / target_buckets)]
            for i in range(target_buckets)
        }
    )
    bands: list[tuple[int, int]] = []
    for i, low in enumerate(edges):
        high = edges[i + 1] - 1 if i + 1 < len(edges) else distinct[-1]
        bands.append((low, high))
    return bands


def _composition_label(low: int, high: int, is_last: bool) -> str:
    if low == high:
        return str(low)
    return f"{low}+" if is_last else f"{low}-{high}"


def build_answer_menu(
    graph: SkillGraphContext,
    employees: list[EmployeeSnapshot],
    roles: list[RoleView],
    me: dict | None = None,
    max_items: int = 12,
) -> list[dict]:
    """Candidate truths for open workforce questions (spotlight answers).

    Code computes every candidate deterministically from effective
    snapshots; Jev only matches the query to one of them (or none). Each
    item: {id, title, summary, detail, link}. Workforce items need L&D-wide
    data (lnd/admin only); personal items need the viewer's own levels.
    """
    menu: list[dict] = []
    max_req = _demanded_max_levels(roles)

    if employees and max_req:
        stats: dict[str, dict] = {}
        for skill, req in max_req.items():
            if req <= 0:
                continue
            held = [e.levels[skill] for e in employees if e.levels.get(skill, 0) > 0]
            if not held:
                continue
            qualified = sum(1 for lvl in held if lvl >= req)
            gap_points = sum(max(0, req - e.levels.get(skill, 0)) for e in employees)
            stats[skill] = {
                "holders": len(held),
                "qualified": qualified,
                "share": qualified / len(held),
                "avg": sum(held) / len(held),
                "gaps": gap_points,
                "req": req,
                "demand": _demand_count_for_skill(skill, roles),
            }

        def skill_item(item_id, skill, title, detail, link):
            menu.append({"id": item_id, "title": title, "summary": f"{title}. {detail}",
                         "detail": detail, "link": link})

        if stats:
            weakest = min(stats, key=lambda s: (stats[s]["share"], -stats[s]["demand"], s))
            st = stats[weakest]
            skill_item(
                "ans:weakest", weakest,
                f"{graph.label(weakest)} is the weakest link",
                f"Only {st['qualified']} of {st['holders']} holders reach "
                f"L{st['req']} · demanded by {st['demand']} role(s)",
                "/lnd/risk",
            )
            deep = {s: st for s, st in stats.items() if st["holders"] >= 2}
            if deep:
                strongest = max(deep, key=lambda s: (deep[s]["avg"], deep[s]["holders"], s))
                st = stats[strongest]
                skill_item(
                    "ans:strongest", strongest,
                    f"{graph.label(strongest)} runs deepest",
                    f"Held by {st['holders']} · average level L{st['avg']:.1f}",
                    "/lnd/strengths",
                )
            most_held = max(stats, key=lambda s: (stats[s]["holders"], s))
            st = stats[most_held]
            skill_item(
                "ans:most_held", most_held,
                f"{graph.label(most_held)} is the most widespread skill",
                f"Held by {st['holders']} employee(s) · demanded by {st['demand']} role(s)",
                "/lnd/strengths",
            )
            gappy = {s: st for s, st in stats.items() if st["gaps"] > 0}
            if gappy:
                biggest = max(gappy, key=lambda s: (gappy[s]["gaps"], gappy[s]["demand"], s))
                st = stats[biggest]
                skill_item(
                    "ans:biggest_gap", biggest,
                    f"{graph.label(biggest)} needs the most training",
                    f"{st['gaps']:.0f} missing levels across the workforce",
                    "/lnd/priority",
                )
            most_demanded = max(stats, key=lambda s: (stats[s]["demand"], s))
            if stats[most_demanded]["demand"] > 1:
                st = stats[most_demanded]
                skill_item(
                    "ans:most_demanded", most_demanded,
                    f"{graph.label(most_demanded)} is the most demanded skill",
                    f"Required by {st['demand']} roles · {st['holders']} holder(s)",
                    "/lnd/demand",
                )

        if roles and employees:
            readiness = []
            for role in roles:
                cohort = [e for e in employees if e.levels]
                if not cohort:
                    continue
                ready = sum(1 for e in cohort if _missing_count_for_role(e.levels, role) == 0)
                gaps = sum(_gap_points_for_role(e.levels, role) for e in cohort)
                readiness.append((role, ready, gaps))
            if readiness:
                role, ready, gaps = max(readiness, key=lambda t: (t[1], -t[2], t[0].role_id))
                menu.append({
                    "id": "ans:closest_role",
                    "title": f"{role.name} is closest to staffed",
                    "summary": f"{role.name} is closest to staffed. {ready} employee(s) fully ready.",
                    "detail": f"{ready} ready · {gaps:.0f} missing levels company-wide",
                    "link": "/lnd/readiness",
                })
                gappy_roles = [t for t in readiness if t[2] > 0]
                if gappy_roles:
                    role, ready, gaps = max(gappy_roles, key=lambda t: (t[2], t[0].role_id))
                    menu.append({
                        "id": "ans:riskiest_role",
                        "title": f"{role.name} carries the biggest shortfall",
                        "summary": f"{role.name} carries the biggest shortfall. {gaps:.0f} missing levels.",
                        "detail": f"{gaps:.0f} missing levels · {ready} fully ready",
                        "link": "/lnd/readiness",
                    })

        categories: dict[str, list[str]] = {}
        for k in graph.keys:
            categories.setdefault(graph.category_by_key.get(k) or "Uncategorized", []).append(k)
        weakest_cat = None
        for category in sorted(categories):
            demanded = [k for k in categories[category]
                        if _demand_count_for_skill(k, roles) > 0]
            if not demanded or not employees:
                continue
            held_pairs = sum(1 for e in employees for k in demanded if e.levels.get(k, 0) > 0)
            coverage = held_pairs / (len(employees) * len(demanded))
            key = (coverage, -len(demanded), category)
            if weakest_cat is None or key < weakest_cat[0]:
                weakest_cat = (key, category, coverage, len(demanded))
        if weakest_cat is not None and weakest_cat[0][0] < 1.0:
            _key, category, coverage, demanded_count = weakest_cat
            menu.append({
                "id": "ans:weakest_category",
                "title": f"{category} is the thinnest category",
                "summary": f"{category} is the thinnest category. {coverage:.0%} coverage.",
                "detail": f"{coverage:.0%} of role-demanded pairs held · {demanded_count} demanded skills",
                "link": "/lnd/categories",
            })

    if me and me.get("levels"):
        levels = {k: float(v) for k, v in me["levels"].items() if float(v or 0) > 0}
        if levels:
            top_skill = max(sorted(levels), key=lambda s: (levels[s], s))
            menu.append({
                "id": "ans:my_strongest",
                "title": f"Your deepest skill is {graph.label(top_skill)}",
                "summary": f"Your deepest skill is {graph.label(top_skill)} at L{levels[top_skill]:g}.",
                "detail": f"Held at L{levels[top_skill]:g}",
                "link": "/",
            })
            target = next(
                (r for r in roles if r.role_id == me.get("target_role_id")), None
            )
            if target is not None:
                requirements = _selected_requirements(levels, target)
                if requirements:
                    gaps = sorted(
                        ((req - levels.get(skill, 0), skill, req)
                         for skill, req in requirements.items()
                         if levels.get(skill, 0) < req),
                        reverse=True,
                    )
                    if gaps:
                        gap, skill, req = gaps[0]
                        cur = levels.get(skill, 0)
                        menu.append({
                            "id": "ans:my_gap",
                            "title": f"Your biggest gap to {target.name} is {graph.label(skill)}",
                            "summary": f"Your biggest gap to {target.name} is {graph.label(skill)}.",
                            "detail": f"L{cur:g} now, needs L{req:g}",
                            "link": "/",
                        })
                    else:
                        menu.append({
                            "id": "ans:my_ready",
                            "title": f"You are ready for {target.name}",
                            "summary": f"You meet every requirement for {target.name}.",
                            "detail": "All requirements met",
                            "link": "/",
                        })

    return menu[:max_items]


def _selected_requirements(emp_levels, role):
    """Best complete option combination by shortfall count, then gap points.

    Merge overlapping skills by maximum level, never sum duplicate requirements.
    This is an analytical best-fit path, not an employee's saved path choice.
    """
    from itertools import product
    groups = [options for _, options in sorted(role.alternative_groups.items())]
    if any(not options for options in groups):
        return None
    candidates = product(*groups) if groups else [()]
    best = None
    best_score = None
    for combination in candidates:
        requirements = dict(role.mandatory)
        for _, skills in combination:
            for skill, level in skills.items():
                requirements[skill] = max(requirements.get(skill, 0), level)
        score = (sum(emp_levels.get(k, 0) < v for k, v in requirements.items()),
                 sum(max(0, v - emp_levels.get(k, 0)) for k, v in requirements.items()),
                 tuple(sorted(requirements.items())))
        if best_score is None or score < best_score:
            best, best_score = requirements, score
    return best


def _missing_count_for_role(emp_levels, role):
    requirements = _selected_requirements(emp_levels, role)
    return sum(emp_levels.get(k, 0) < v for k, v in requirements.items()) if requirements is not None else 999


def _gap_points_for_role(emp_levels, role):
    requirements = _selected_requirements(emp_levels, role)
    return sum(max(0, v - emp_levels.get(k, 0)) for k, v in requirements.items()) if requirements is not None else 0


def _role_skill_keys(role: RoleView) -> list[str]:
    """Every skill the role touches (mandatory + all alternative options)."""
    keys = set(role.mandatory)
    for options in role.alternative_groups.values():
        for _label, skills in options:
            keys.update(skills)
    return sorted(keys)


def _role_skill_levels(role: RoleView) -> dict[str, int]:
    """Skill -> the level this role asks for (max across mandatory and
    alternative options), for graph visualizations."""
    levels = dict(role.mandatory)
    for options in role.alternative_groups.values():
        for _label, skills in options:
            for skill, req in skills.items():
                levels[skill] = max(levels.get(skill, 0), req)
    return levels


def _max_required_level_across_roles(
    skill: str, roles: list[RoleView]
) -> int:
    max_req = 0
    for r in roles:
        if skill in r.mandatory:
            max_req = max(max_req, r.mandatory[skill])
        for options in r.alternative_groups.values():
            for _label, skills in options:
                if skill in skills:
                    max_req = max(max_req, skills[skill])
    return max_req


# ------------------------------------------------------------------
# Main computation
# ------------------------------------------------------------------

def compute_lnd_report(
    graph: SkillGraphContext,
    employees: list[EmployeeSnapshot],
    roles: list[RoleView],
    top_distribution_skills: int = 5,
    max_list_entries: int = 50,
) -> LndReport:
    """Compute the full L&D dashboard report. All metrics are aggregate
    (no individual employee data is exposed).

    ``max_list_entries`` is deliberately generous: the dashboard paginates
    its skill lists ("See more"), so the API returns enough rows to fill
    several pages."""
    # --- Overview ---
    total_skills = len(graph.keys)
    skills_with_demand = sum(
        1 for k in graph.keys if _demand_count_for_skill(k, roles) > 0
    )
    total_assignments = sum(len(e.levels) for e in employees)
    avg_skills = total_assignments / len(employees) if employees else 0.0
    avg_level = (
        sum(
            lvl
            for e in employees
            for lvl in e.levels.values()
        ) / total_assignments
        if total_assignments else 0.0
    )
    employees_without_skills = sum(1 for e in employees if not e.levels)

    skill_counts = sorted(len(e.levels) for e in employees)
    if skill_counts:
        mid = len(skill_counts) // 2
        if len(skill_counts) % 2:
            median_skills = float(skill_counts[mid])
        else:
            median_skills = (skill_counts[mid - 1] + skill_counts[mid]) / 2
    else:
        median_skills = 0.0

    # Max requirement per demanded skill, reused by gap counts, gap demand
    # and shallow coverage below.
    max_req_by_skill: dict[str, int] = {
        k: _max_required_level_across_roles(k, roles)
        for k in graph.keys
    }
    skills_with_gaps = sum(
        1 for k, max_req in max_req_by_skill.items()
        if max_req > 0
        and any(e.levels.get(k, 0) < max_req for e in employees)
    )

    # Level depth shares across every recorded employee-skill pair.
    # Derived levels are floats, so bucket by rounding (L2.4 counts as L2).
    def _bucket(lvl) -> int:
        try:
            return int(round(float(lvl)))
        except (TypeError, ValueError):
            return 0

    novice_levels = sum(1 for e in employees for lvl in e.levels.values() if _bucket(lvl) <= 2)
    independent_levels = sum(
        1 for e in employees for lvl in e.levels.values() if _bucket(lvl) == 3
    )
    expert_levels = sum(
        1 for e in employees for lvl in e.levels.values() if _bucket(lvl) >= 4
    )
    total_recorded_levels = novice_levels + independent_levels + expert_levels

    # Target-role training needs: only employees with recorded skills and an
    # active target role. Missing profiles are data gaps, not confirmed deficits.
    assessed = [e for e in employees if e.levels]
    role_lookup = {r.role_id: r for r in roles}
    target_gaps = {}
    target_demand = {}
    for employee in assessed:
        role = role_lookup.get(employee.target_role_id)
        if role is None:
            continue
        requirements = _selected_requirements(employee.levels, role)
        if requirements is None:
            continue
        for skill, required in requirements.items():
            target_demand.setdefault(skill, set()).add(role.role_id)
            gap = max(0, required - employee.levels.get(skill, 0))
            if gap:
                target_gaps.setdefault(skill, []).append(gap)
    total_gap_sum = sum(sum(gaps) for gaps in target_gaps.values())
    total_gap_count = sum(len(gaps) for gaps in target_gaps.values())
    skills_with_gaps = len(target_gaps)

    overview = WorkforceOverview(
        employee_count=len(employees),
        role_count=len(roles),
        total_skills=total_skills,
        avg_skills_per_employee=round(avg_skills, 1),
        median_skills_per_employee=round(median_skills, 1),
        avg_skill_level=round(avg_level, 2),
        employees_without_skills=employees_without_skills,
        skills_with_demand=skills_with_demand,
        skills_with_gaps=skills_with_gaps,
        total_training_demand=total_gap_sum,
        individual_gap_instances=total_gap_count,
        novice_level_share=(
            round(novice_levels / total_recorded_levels * 100, 1)
            if total_recorded_levels else 0.0
        ),
        expert_level_share=(
            round(expert_levels / total_recorded_levels * 100, 1)
            if total_recorded_levels else 0.0
        ),
    )

    # --- Workforce composition (employees by skills-held bucket) ---
    # Bands derive from the actual distribution (quantile edges) instead of
    # fixed 1-5/6-10/11-15/16+ cuts, which would lump most workforces into a
    # single "16+" band and hide where the mass actually sits.
    employees_without_held = sum(1 for e in employees if not e.levels)
    nonzero_held = [len(e.levels) for e in employees if e.levels]
    workforce_composition: list[CompositionRow] = [
        CompositionRow(
            bucket="0",
            label="No recorded skills",
            count=employees_without_held,
        )
    ]
    if nonzero_held:
        bands = _skills_held_buckets(nonzero_held)
        band_counts = {band: 0 for band in bands}
        for e in employees:
            held = len(e.levels)
            if not held:
                continue
            for band in bands:
                if band[0] <= held <= band[1]:
                    band_counts[band] += 1
                    break
        for index, (low, high) in enumerate(bands):
            is_last = index == len(bands) - 1
            label = _composition_label(low, high, is_last)
            workforce_composition.append(
                CompositionRow(
                    bucket=f"{low}-{high}",
                    label=label,
                    count=band_counts[(low, high)],
                )
            )

    expertise_depth = ExpertiseDepth(
        novice=novice_levels,
        independent=independent_levels,
        expert=expert_levels,
        total=total_recorded_levels,
    )

    # --- Role readiness pipeline ---
    pipeline: list[RolePipelineRow] = []
    for role in roles:
        buckets = {"ready": 0, "close": 0, "gap": 0, "far": 0}
        min_missing = float("inf")
        gap_points = 0
        employees_with_gaps = 0
        for e in assessed:
            m = _missing_count_for_role(e.levels, role)
            if m == 0:
                buckets["ready"] += 1
            elif m <= 2:
                buckets["close"] += 1
            elif m <= 5:
                buckets["gap"] += 1
            else:
                buckets["far"] += 1
            if m < min_missing:
                min_missing = m
            points = _gap_points_for_role(e.levels, role)
            gap_points += points
            if m > 0:
                employees_with_gaps += 1
        role_skill_levels = _role_skill_levels(role)
        pipeline.append(RolePipelineRow(
            role_id=role.role_id,
            name=role.name,
            ready=buckets["ready"], close=buckets["close"],
            gap=buckets["gap"], far=buckets["far"],
            total=len(assessed),
            min_missing=0 if min_missing == float("inf") else min_missing,
            gap_points=gap_points,
            employees_with_gaps=employees_with_gaps,
            skills=_role_skill_keys(role),
            skill_levels=role_skill_levels,
            covered={
                s: sum(
                    1 for e in employees if e.levels.get(s, 0) >= req
                )
                for s, req in role_skill_levels.items()
            },
            short_skills=sorted(
                s for s, req in role_skill_levels.items()
                if not any(e.levels.get(s, 0) >= req for e in employees)
            ),
        ))

    # --- High-leverage bottleneck skills ---
    # Ranked by unlock_score * (1 + demand * 2), training these has the
    # highest ripple effect across the graph.
    high_leverage: list[BottleneckSkill] = []
    for k in graph.keys:
        score = graph.unlock_score(k)
        if score <= 0:
            continue
        demand = _demand_count_for_skill(k, roles)
        high_leverage.append(BottleneckSkill(
            skill=k, label=graph.label(k),
            unlock_score=score, demand=demand,
            score=score * (1 + demand * 2),
        ))
    high_leverage.sort(key=lambda b: b.score, reverse=True)
    high_leverage = high_leverage[:max_list_entries]

    # Custom index; each employee contributes once per skill on their best-fit
    # target path. No unrelated role or unselected alternative adds a gap.
    training_priority = []
    for skill, gaps in target_gaps.items():
        demand = len(target_demand[skill])
        average = sum(gaps) / len(gaps)
        training_priority.append(TrainingPriorityRow(skill, graph.label(skill), demand,
            len(gaps), average, demand * len(gaps) * (1 + average)))
    training_priority.sort(key=lambda row: (-row.priority, row.skill))
    training_priority_top = training_priority[:max_list_entries]

    # --- Bus factor / coverage risk ---
    # Skills required by roles but held by at most 1 employee at the
    # required level.
    bus_factor: list[BusFactorRow] = []
    demanded: set[str] = set()
    for r in roles:
        demanded.update(r.mandatory.keys())
        for options in r.alternative_groups.values():
            for _label, skills in options:
                demanded.update(skills.keys())

    for k in demanded:
        demand = _demand_count_for_skill(k, roles)
        if demand == 0:
            continue
        max_req = max_req_by_skill.get(k, 0)
        holders = sum(
            1 for e in employees if e.levels.get(k, 0) >= max_req
        )
        if holders <= 1:
            bus_factor.append(BusFactorRow(
                skill=k, label=graph.label(k),
                holders=holders, demand=demand, max_req=max_req,
                risk="critical" if holders == 0 else "high",
                recorded_holders=sum(e.levels.get(k, 0) > 0 for e in employees),
            ))
    bus_factor.sort(key=lambda b: (b.holders, -b.demand))
    bus_factor = bus_factor[:max_list_entries]

    gap_demand = [GapDemandRow(skill, graph.label(skill), len(target_demand[skill]),
                    len(gaps), sum(gaps)) for skill, gaps in target_gaps.items()]
    gap_demand.sort(key=lambda row: (-row.gap_points, row.skill))
    # All rows are returned so the overview and Demand total reconcile.

    # --- Role demand matrix ---
    # Top skills by role demand with the level each role asks for, so the
    # dashboard can render a skill x role heatmap.
    matrix_rows: list[tuple[int, int, str, list[RoleDemandRequirement]]] = []
    for k in demanded:
        demand = _demand_count_for_skill(k, roles)
        if demand == 0:
            continue
        requirements: list[RoleDemandRequirement] = []
        for r in roles:
            level = r.mandatory.get(k)
            if level is None:
                option_levels = [
                    skills[k]
                    for options in r.alternative_groups.values()
                    for _label, skills in options
                    if k in skills
                ]
                level = max(option_levels) if option_levels else None
            if level is not None:
                requirements.append(RoleDemandRequirement(
                    role_id=r.role_id, role_name=r.name,
                    required_level=level,
                ))
        matrix_rows.append((demand, max_req_by_skill.get(k, 0), k, requirements))
    matrix_rows.sort(key=lambda row: (-row[0], -row[1]))
    role_demand_matrix = [
        RoleDemandMatrixRow(
            skill=k, label=graph.label(k), demand=demand,
            requirements=requirements,
        )
        for demand, _max_req, k, requirements in matrix_rows[:30]
    ]

    # --- Shallow coverage ---
    # Skills many employees hold, but almost nobody holds at the level the
    # roles actually require. These need depth, not first exposure.
    shallow_coverage: list[ShallowCoverageRow] = []
    for k in demanded:
        max_req = max_req_by_skill.get(k, 0)
        demand = _demand_count_for_skill(k, roles)
        if max_req <= 0 or demand == 0:
            continue
        holders = sum(1 for e in employees if e.levels.get(k, 0) > 0)
        qualified = sum(
            1 for e in employees if e.levels.get(k, 0) >= max_req
        )
        if holders < 2 or qualified == 0:
            continue
        qualified_pct = qualified / holders * 100
        if qualified_pct >= 50:
            continue
        shallow_coverage.append(ShallowCoverageRow(
            skill=k, label=graph.label(k),
            holders=holders, qualified=qualified,
            max_req=max_req, demand=demand,
            qualified_pct=qualified_pct,
        ))
    shallow_coverage.sort(key=lambda s: (s.holders - s.qualified, -s.demand))
    shallow_coverage = shallow_coverage[:max_list_entries]

    # --- Skill level distribution ---
    # For the most pressing skills, a histogram of how many employees are
    # at each level (0-5). Level 0 = no recorded skill (missing row).
    distribution: list[DistributionRow] = []
    for tp in training_priority_top[:top_distribution_skills]:
        counts = [
            sum(
                1 for e in employees
                if _bucket(e.levels.get(tp.skill, 0)) == lvl
            )
            for lvl in range(0, 6)
        ]
        distribution.append(DistributionRow(
            skill=tp.skill, label=tp.label, counts=counts,
        ))

    # --- Category coverage ---
    categories: dict[str, list[str]] = {}
    for k in graph.keys:
        categories.setdefault(graph.category_by_key.get(k) or "Uncategorized", []).append(k)

    category_coverage: list[CategoryCoverageRow] = []
    for category in sorted(categories):
        keys = sorted(categories[category])
        demanded_keys = [
            k for k in keys if _demand_count_for_skill(k, roles) > 0
        ]
        skills_count = len(keys)
        demanded_count = len(demanded_keys)
        if demanded_keys:
            level_sum = sum(
                e.levels.get(k, 0)
                for e in employees for k in demanded_keys
            )
            avg_cat_level = level_sum / (len(employees) * len(demanded_keys)) if employees else 0.0
            held_pairs = sum(
                1 for e in employees for k in demanded_keys
                if e.levels.get(k, 0) > 0
            )
            coverage = (held_pairs / (len(employees) * len(demanded_keys)) * 100) if employees and demanded_keys else 0.0
            gap_points = sum(sum(target_gaps.get(k, [])) for k in demanded_keys)
        else:
            avg_cat_level = 0.0
            coverage = 0.0
            gap_points = 0
        employees_with_any = sum(
            1 for e in employees
            if any(e.levels.get(k, 0) > 0 for k in keys)
        )
        category_coverage.append(CategoryCoverageRow(
            category=category,
            skills=skills_count,
            demanded=demanded_count,
            avg_level=avg_cat_level,
            coverage=coverage,
            employees_with_any=employees_with_any,
            gap_points=gap_points,
            skills_keys=keys,
            covered={
                k: sum(1 for e in employees if e.levels.get(k, 0) > 0)
                for k in demanded_keys
            },
        ))
    category_coverage.sort(key=lambda c: -c.gap_points)

    # --- Most held skills ---
    top_held: list[TopHeldSkillRow] = []
    for k in graph.keys:
        holders = sum(1 for e in employees if e.levels.get(k, 0) > 0)
        if holders == 0:
            continue
        holder_levels = [
            e.levels[k] for e in employees if e.levels.get(k, 0) > 0
        ]
        top_held.append(TopHeldSkillRow(
            skill=k, label=graph.label(k),
            holders=holders,
            avg_level=sum(holder_levels) / len(holder_levels),
            demand=_demand_count_for_skill(k, roles),
        ))
    top_held.sort(key=lambda s: (-s.holders, -s.avg_level))
    top_held = top_held[:max_list_entries]

    # --- Workforce-wide level histogram ---
    histogram_counts = [0] * 6
    for e in employees:
        for lvl in e.levels.values():
            idx = _bucket(lvl)
            if 0 <= idx <= 5:
                histogram_counts[idx] += 1
    level_histogram = LevelHistogram(
        counts=histogram_counts,
        employees_without_skills=employees_without_skills,
    )

    # --- Source breakdown ---
    source_counts = {"resume": 0, "self_assessed": 0, "cascade": 0, "derived": 0}
    other = 0
    for e in employees:
        for source in e.sources.values():
            if source in source_counts:
                source_counts[source] += 1
            else:
                other += 1
    source_breakdown = SourceBreakdown(other=other, **source_counts)

    # --- Internal mobility (target role readiness) ---
    # Where employees are aiming and how close each aspiring cohort already
    # is to stepping into the role.
    role_by_id = {r.role_id: r for r in roles}
    aspiring: dict[str, list[EmployeeSnapshot]] = {}
    for e in employees:
        if e.target_role_id:
            aspiring.setdefault(e.target_role_id, []).append(e)

    internal_mobility: list[InternalMobilityRow] = []
    for role_id, cohort in aspiring.items():
        role = role_by_id.get(role_id)
        if role is None:
            continue
        cohort = [e for e in cohort if e.levels]
        if not cohort:
            continue
        missing_counts = [
            _missing_count_for_role(e.levels, role)
            for e in cohort
        ] if role else [0] * len(cohort)
        role_skill_levels = _role_skill_levels(role) if role else {}
        internal_mobility.append(InternalMobilityRow(
            role_id=role_id,
            name=role.name if role else "Unknown role",
            count=len(cohort),
            ready=sum(1 for m in missing_counts if m == 0),
            close=sum(1 for m in missing_counts if 1 <= m <= 2),
            avg_missing=(
                sum(missing_counts) / len(missing_counts)
                if missing_counts else 0.0
            ),
            skills_keys=_role_skill_keys(role) if role else [],
            skill_levels=role_skill_levels,
            covered={
                s: sum(
                    1 for e in cohort if e.levels.get(s, 0) >= req
                )
                for s, req in role_skill_levels.items()
            },
            short_skills=sorted(
                s for s, req in role_skill_levels.items()
                if not any(e.levels.get(s, 0) >= req for e in cohort)
            ),
        ))
    internal_mobility.sort(key=lambda m: -m.count)

    return LndReport(
        overview=overview,
        role_pipeline=pipeline,
        high_leverage=high_leverage,
        training_priority=training_priority_top,
        bus_factor=bus_factor,
        distribution=distribution,
        category_coverage=category_coverage,
        top_held=top_held,
        level_histogram=level_histogram,
        source_breakdown=source_breakdown,
        internal_mobility=internal_mobility,
        workforce_composition=workforce_composition,
        expertise_depth=expertise_depth,
        gap_demand=gap_demand,
        role_demand_matrix=role_demand_matrix,
        shallow_coverage=shallow_coverage,
    )
