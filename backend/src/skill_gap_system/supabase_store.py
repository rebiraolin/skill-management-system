"""Server-side Supabase access for persistent graph data.

The service-role key used here bypasses Row Level Security. This module must
only be imported by trusted backend code and CLI scripts; the key must never
be returned to the frontend.
"""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime
from typing import Any

from skill_gap_system.skill_analysis.learning_paths import RoleView
from skill_gap_system.skill_analysis.lnd_analytics import EmployeeSnapshot
from skill_gap_system.skill_analysis.skill_graph import SkillGraphContext
from skill_gap_system.skill_analysis.skill_graph_loader import from_database_rows

PAGE_SIZE = 1000

logger = logging.getLogger(__name__)

_DATE_FORMATS = ("%Y-%m-%d", "%Y-%m", "%d %b %Y", "%b %Y", "%B %Y", "%Y", "%m/%Y")


def _coerce_date(value: Any) -> str | None:
    """Normalize the LLM's free-text dates into ISO ``YYYY-MM-DD`` or None."""
    text = str(value or "").strip()
    if not text or text.lower() in {"present", "current", "now"}:
        return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return None


class SupabaseConfigurationError(RuntimeError):
    """Raised when server-side Supabase credentials are incomplete."""


def download_document_bytes(client: Any, storage_path: str, *, attempts: int = 2, delay: float = 1.5) -> bytes:
    """Download one document, retrying once.

    The storage fetch is the flakiest call in the parse pipeline (large file,
    connection reuse, provider blips). One retry costs a second and saves an
    entire parse - and its claim on the job row.
    """
    bucket = client.storage.from_("documents")
    last: Exception | None = None
    for attempt in range(attempts):
        try:
            return bucket.download(storage_path)
        except Exception as exc:  # transport / 5xx: retryable
            last = exc
            logger.warning(
                "document download failed (attempt %d/%d): %s",
                attempt + 1,
                attempts,
                exc,
            )
            if attempt + 1 < attempts:
                time.sleep(delay)
    assert last is not None
    raise last


def create_service_client(url: str, service_role_key: str):
    """Create the official synchronous Supabase Python client lazily."""
    if not url.strip() or not service_role_key.strip():
        raise SupabaseConfigurationError(
            "SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are both required"
        )

    try:
        from supabase import create_client
        from supabase.client import ClientOptions
    except ImportError as exc:  # pragma: no cover - exercised in deployment
        raise SupabaseConfigurationError(
            "The 'supabase' package is not installed. Run 'pip install -e .' "
            "from the backend directory."
        ) from exc

    return create_client(
        url.strip(),
        service_role_key.strip(),
        options=ClientOptions(
            # 15s was shorter than a large PDF download over a slow link, so
            # the parse died on a storage timeout instead of parsing.
            postgrest_client_timeout=30,
            storage_client_timeout=90,
            schema="public",
        ),
    )


#: Safety valve for fetch_all_rows: 100 pages x 1000 rows. Hitting it means
#: the server ignored `.range()` (or the table grew past anything this app
#: supports) - fail loudly instead of handing out a silently short list.
MAX_FETCH_PAGES = 100


def fetch_all_rows(
    client: Any,
    table: str,
    columns: str,
    *,
    eq: dict[str, Any] | None = None,
    order_by: str | None = None,
) -> list[dict[str, Any]]:
    """Read all rows without depending on the project's API row limit.

    PostgREST caps a single response (``max_rows``), so any list the product
    treats as complete - the skill catalogue, the spotlight's role catalogue
    and people directory - must be paged instead of `.limit()`-ed to an
    arbitrary number that quietly drops everything past it.

    ``eq`` equality filters are re-applied to every page. Pass ``order_by``
    when the table has no natural order: paging without a deterministic ORDER
    BY can repeat or skip rows between pages.
    """
    rows: list[dict[str, Any]] = []
    offset = 0
    pages = 0

    while True:
        query = client.table(table).select(columns)
        for column, value in (eq or {}).items():
            query = query.eq(column, value)
        if order_by:
            query = query.order(order_by)
        response = query.range(offset, offset + PAGE_SIZE - 1).execute()
        page = list(response.data or [])
        rows.extend(page)
        if len(page) < PAGE_SIZE:
            return rows
        offset += PAGE_SIZE
        pages += 1
        if pages >= MAX_FETCH_PAGES:
            raise RuntimeError(
                f"fetch_all_rows({table}) exceeded {MAX_FETCH_PAGES} pages; "
                "refusing to return a truncated list"
            )


def load_skill_graph(client: Any) -> SkillGraphContext:
    """Load skills and links from Supabase into the existing graph model."""
    skills = fetch_all_rows(client, "skills", "id,skill_key,label,category")
    if not skills:
        raise ValueError(
            "Supabase contains no skills. Run backend/scripts/seed_database.py first."
        )

    links = fetch_all_rows(
        client,
        "skill_links",
        "source_skill_id,target_skill_id,kind,required_level",
    )
    key_by_id = {str(row["id"]): row["skill_key"] for row in skills}
    graph_links: list[dict[str, Any]] = []

    for row in links:
        source_id = str(row["source_skill_id"])
        target_id = str(row["target_skill_id"])
        try:
            source_key = key_by_id[source_id]
            target_key = key_by_id[target_id]
        except KeyError as exc:
            raise ValueError(
                "skill_links contains a reference to a skill not returned by skills"
            ) from exc

        graph_links.append(
            {
                "source_skill_key": source_key,
                "target_skill_key": target_key,
                "kind": row.get("kind", "requires"),
                "required_level": row.get("required_level", 1),
            }
        )

    graph_links.sort(
        key=lambda row: (
            row["source_skill_key"],
            row["target_skill_key"],
            row["kind"],
        )
    )

    # Aspects are optional (pre-aspect databases won't have the table yet).
    graph_aspects: list[dict[str, Any]] = []
    try:
        aspect_rows = fetch_all_rows(
            client, "skill_aspects",
            "parent_skill_id,aspect_skill_id,weight",
        )
        for row in aspect_rows:
            parent_key = key_by_id.get(str(row["parent_skill_id"]))
            aspect_key = key_by_id.get(str(row["aspect_skill_id"]))
            if parent_key and aspect_key:
                graph_aspects.append({
                    "parent": parent_key,
                    "aspect": aspect_key,
                    "weight": row.get("weight", 1.0),
                })
    except Exception:
        graph_aspects = []
    return from_database_rows(skills, graph_links, graph_aspects)


def load_employee_skill_levels(
    client: Any,
    employee_id: str,
) -> dict[str, float]:
    """Return one employee's persisted levels keyed by public skill key.

    Returns GLOBAL leaf levels only. Callers that need aspect-derived
    parents should also call load_employee_aspect_levels() and merge via
    aspects.merge_effective_levels().
    """
    response = (
        client.table("employee_skills")
        .select("skill_id,level")
        .eq("employee_id", employee_id)
        .execute()
    )
    rows = list(response.data or [])
    if not rows:
        return {}

    skills = fetch_all_rows(client, "skills", "id,skill_key")
    key_by_id = {str(row["id"]): row["skill_key"] for row in skills}
    levels: dict[str, float] = {}
    for row in rows:
        key = key_by_id.get(str(row["skill_id"]))
        if not key:
            continue
        try:
            level = round(float(row["level"]), 2)
        except (TypeError, ValueError):
            continue
        if level > levels.get(key, 0):
            levels[key] = level
    return levels


def load_employee_aspect_levels(
    client: Any,
    employee_id: str,
) -> dict[tuple[str, str], float]:
    """Return contextual aspect levels keyed by (parent_key, aspect_key).

    Empty dict when the database predates the aspects migration.
    """
    try:
        response = (
            client.table("employee_aspect_levels")
            .select("parent_skill_id,aspect_skill_id,level")
            .eq("employee_id", employee_id)
            .execute()
        )
    except Exception:
        return {}
    rows = list(response.data or [])
    if not rows:
        return {}
    try:
        skills = fetch_all_rows(client, "skills", "id,skill_key")
    except Exception:
        return {}
    key_by_id = {str(row["id"]): row["skill_key"] for row in skills}
    out: dict[tuple[str, str], float] = {}
    for row in rows:
        parent = key_by_id.get(str(row.get("parent_skill_id")))
        aspect = key_by_id.get(str(row.get("aspect_skill_id")))
        if not parent or not aspect:
            continue
        try:
            out[(parent, aspect)] = round(float(row.get("level", 0)), 2)
        except (TypeError, ValueError):
            continue
    return out


def load_all_aspect_levels(
    client: Any,
) -> dict[str, dict[tuple[str, str], float]]:
    """Bulk-load every employee's contextual aspect levels.

    Returns {employee_id: {(parent_key, aspect_key): level}}. Empty when
    the database predates the aspects migration. Used by L&D analytics so
    derived parent levels count the same as directly recorded ones.
    """
    try:
        aspect_rows = fetch_all_rows(
            client,
            "employee_aspect_levels",
            "employee_id,parent_skill_id,aspect_skill_id,level",
        )
    except Exception:
        return {}
    if not aspect_rows:
        return {}
    try:
        skills = fetch_all_rows(client, "skills", "id,skill_key")
    except Exception:
        return {}
    key_by_id = {str(row["id"]): row["skill_key"] for row in skills}
    out: dict[str, dict[tuple[str, str], float]] = {}
    for row in aspect_rows:
        parent = key_by_id.get(str(row.get("parent_skill_id")))
        aspect = key_by_id.get(str(row.get("aspect_skill_id")))
        if not parent or not aspect:
            continue
        try:
            level = round(float(row.get("level", 0)), 2)
        except (TypeError, ValueError):
            continue
        if level <= 0:
            continue
        out.setdefault(str(row.get("employee_id")), {})[(parent, aspect)] = level
    return out


def load_effective_snapshots(client: Any, graph=None) -> list:
    """Workforce snapshots with aspect-derived parent levels folded in.

    L&D metrics must see the same effective levels employees see: without
    this, every role demanding a derived parent (e.g. Python) would show a
    universal false gap. Derived-only skills are tagged source='derived'.
    Gracefully degrades to plain snapshots on pre-aspect databases.
    """
    from dataclasses import replace

    from skill_gap_system.skill_analysis.aspects import merge_effective_levels

    employees = load_workforce_snapshots(client)
    aspects = list(getattr(graph, "aspects", None) or [])
    if not aspects:
        return employees
    grouped: dict = {}
    for entry in aspects:
        grouped.setdefault(entry.parent, []).append(entry)
    if not grouped:
        return employees
    all_contextual = load_all_aspect_levels(client)
    if not all_contextual:
        return employees
    enriched = []
    for snap in employees:
        contextual = all_contextual.get(snap.employee_id, {})
        if not contextual:
            enriched.append(snap)
            continue
        merged = merge_effective_levels(snap.levels, contextual, grouped)
        levels = dict(snap.levels)
        sources = dict(snap.sources)
        for skill, level in merged.items():
            if skill not in levels:
                levels[skill] = level
                sources[skill] = "derived"
        enriched.append(replace(snap, levels=levels, sources=sources))
    return enriched


_ANALYTICS_BUNDLE: dict = {"ts": 0.0, "employees": None, "roles": None}


def load_analytics_bundle(client: Any, graph=None, ttl_seconds: float = 60.0):
    """Cached (snapshots, role views) for interactive analytics endpoints.

    Spotlight answer judgments fire per debounced keystroke; re-reading the
    whole workforce each time would be wasteful. Entries older than the TTL
    are refreshed. Pass ttl_seconds=0 to always reload.
    """
    import time

    now = time.monotonic()
    cached_ts = float(_ANALYTICS_BUNDLE.get("ts", 0.0) or 0.0)
    if (
        _ANALYTICS_BUNDLE.get("employees") is not None
        and now - cached_ts < ttl_seconds
    ):
        return _ANALYTICS_BUNDLE["employees"], _ANALYTICS_BUNDLE["roles"]
    employees = load_effective_snapshots(client, graph)
    try:
        roles = load_active_role_views(client)
    except Exception:
        roles = []
    _ANALYTICS_BUNDLE.update(ts=now, employees=employees, roles=roles)
    return employees, roles


def load_effective_employee_levels(    client: Any,
    employee_id: str,
    graph=None,
) -> dict[str, float]:
    """Global leaf levels overlaid with aspect-derived parents (display-ready)."""
    from skill_gap_system.skill_analysis.aspects import merge_effective_levels

    global_levels = load_employee_skill_levels(client, employee_id)
    if graph is None or not getattr(graph, "aspects", None):
        return global_levels
    contextual = load_employee_aspect_levels(client, employee_id)
    aspects_by_parent: dict[str, list] = {}
    for entry in graph.aspects:
        aspects_by_parent.setdefault(entry.parent, []).append(entry)
    return merge_effective_levels(global_levels, contextual, aspects_by_parent)


def persist_employee_aspect_changes(
    client: Any,
    employee_id: str,
    changes: list[Any],
    source: str = "self_assessed",
) -> None:
    """Persist contextual aspect edits: change.{parent, aspect, new_level}.

    new_level <= 0 deletes the contextual row (falls back to global).
    """
    if not changes:
        return
    skills = fetch_all_rows(client, "skills", "id,skill_key")
    id_by_key = {row["skill_key"]: str(row["id"]) for row in skills}

    upserts = []
    delete_pairs: list[tuple[str, str]] = []
    for change in changes:
        parent = getattr(change, "parent", None) or getattr(change, "parent_skill", None)
        aspect = getattr(change, "aspect", None) or getattr(change, "skill", None)
        level = float(getattr(change, "new_level", 0) or 0)
        if not parent or not aspect or parent not in id_by_key or aspect not in id_by_key:
            continue
        if level > 0:
            upserts.append({
                "employee_id": employee_id,
                "parent_skill_id": id_by_key[parent],
                "aspect_skill_id": id_by_key[aspect],
                "level": round(level, 2),
                "source": source,
            })
        else:
            delete_pairs.append((id_by_key[parent], id_by_key[aspect]))

    if upserts:
        (
            client.table("employee_aspect_levels")
            .upsert(upserts, on_conflict="employee_id,parent_skill_id,aspect_skill_id")
            .execute()
        )
    for parent_id, aspect_id in delete_pairs:
        (
            client.table("employee_aspect_levels")
            .delete()
            .eq("employee_id", employee_id)
            .eq("parent_skill_id", parent_id)
            .eq("aspect_skill_id", aspect_id)
            .execute()
        )


def persist_employee_skill_changes(
    client: Any,
    employee_id: str,
    changes: list[Any],
) -> None:
    """Persist a cascade diff for one authenticated employee."""
    if not changes:
        return

    skills = fetch_all_rows(client, "skills", "id,skill_key")
    id_by_key = {row["skill_key"]: str(row["id"]) for row in skills}
    unknown = sorted({change.skill for change in changes} - id_by_key.keys())
    if unknown:
        raise ValueError(
            "Cannot persist unknown skill keys: " + ", ".join(unknown)
        )

    # Collapse to one change per skill (the last one wins) so a single
    # PostgREST upsert never proposes the same (employee_id, skill_id) row
    # twice - Postgres rejects that with error 21000.
    collapsed: dict[str, Any] = {}
    for change in changes:
        collapsed[change.skill] = change
    changes = list(collapsed.values())

    upserts = [
        {
            "employee_id": employee_id,
            "skill_id": id_by_key[change.skill],
            "level": round(float(change.new_level), 2),
            "source": "self_assessed" if change.is_direct else "cascade",
        }
        for change in changes
        if float(change.new_level or 0) > 0
    ]
    delete_ids = [
        id_by_key[change.skill]
        for change in changes
        if float(change.new_level or 0) <= 0
    ]

    if upserts:
        (
            client.table("employee_skills")
            .upsert(upserts, on_conflict="employee_id,skill_id")
            .execute()
        )
    if delete_ids:
        (
            client.table("employee_skills")
            .delete()
            .eq("employee_id", employee_id)
            .in_("skill_id", delete_ids)
            .execute()
        )


def persist_resume_assessments(
    client: Any,
    employee_id: str,
    assessments: list[Any],
) -> dict[str, float]:
    """Upsert positive, graph-validated resume assessments.

    Duplicate assessments are collapsed to their highest level so a single
    PostgREST upsert never attempts to affect the same composite key twice.
    """
    levels_by_key: dict[str, float] = {}
    source_by_key: dict[str, str] = {}
    for assessment in assessments:
        try:
            level = round(float(assessment.level), 2)
        except (TypeError, ValueError):
            continue
        if level > 0 and level > levels_by_key.get(assessment.skill, 0):
            levels_by_key[assessment.skill] = level
            source = getattr(assessment, "source", None)
            # The DB column only accepts resume/cascade here; anything else
            # (the model's 'llm' default included) is still a resume parse.
            source_by_key[assessment.skill] = (
                source if source in ("resume", "cascade") else "resume"
            )
    if not levels_by_key:
        return {}

    skills = fetch_all_rows(client, "skills", "id,skill_key")
    id_by_key = {row["skill_key"]: str(row["id"]) for row in skills}
    unknown = sorted(set(levels_by_key) - id_by_key.keys())
    if unknown:
        raise ValueError(
            "Cannot persist unknown resume skill keys: " + ", ".join(unknown)
        )

    # Preserve employee-reviewed positive levels when a resume is uploaded again.
    protected = set()
    offset = 0
    while True:
        existing = list(client.table("employee_skills").select("skill_id,source")
            .eq("employee_id", employee_id).eq("source", "self_assessed")
            .range(offset, offset + PAGE_SIZE - 1).execute().data or [])
        protected.update(str(row["skill_id"]) for row in existing)
        if len(existing) < PAGE_SIZE:
            break
        offset += PAGE_SIZE
    levels_by_key = {key: level for key, level in levels_by_key.items() if id_by_key[key] not in protected}
    if not levels_by_key:
        return {}

    rows = [
        {
            "employee_id": employee_id,
            "skill_id": id_by_key[skill_key],
            "level": level,
            "source": source_by_key[skill_key],
        }
        for skill_key, level in sorted(levels_by_key.items())
    ]
    (
        client.table("employee_skills")
        .upsert(rows, on_conflict="employee_id,skill_id")
        .execute()
    )
    return levels_by_key


def _safe_level(value: Any) -> int:
    """Coerce LLM-provided role levels to the database's supported 1-5 scale."""
    try:
        return max(1, min(5, int(value)))
    except (TypeError, ValueError):
        return 1


def _slug(value: str, fallback: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug or fallback


def create_published_role(
    client: Any,
    *,
    document_id: str,
    role_key: str,
    role: Any,
) -> dict[str, Any]:
    """Persist one resolved JD as an active role and its requirement tree.

    There is no human review step: the parsed role goes straight into the
    catalogue. PostgREST calls are not transactional, so this helper removes
    the parent role on failure. The schema's cascading foreign keys then
    remove any already-created requirement/group/option rows.
    """
    skills = fetch_all_rows(client, "skills", "id,skill_key")
    id_by_key = {row["skill_key"]: str(row["id"]) for row in skills}
    used_keys = {
        requirement.skill
        for requirement in role.mandatory
    }
    for group in role.alternative_groups:
        for option in group.options:
            used_keys.update(requirement.skill for requirement in option.skills)
    unknown = sorted(used_keys - id_by_key.keys())
    if unknown:
        raise ValueError("Cannot create role with unknown skill keys: " + ", ".join(unknown))

    role_row: dict[str, Any] | None = None
    try:
        response = (
            client.table("roles")
            .insert({
                "role_key": role_key,
                "name": role.title.strip() or "Untitled role",
                "source_document_id": document_id,
                "is_active": True,
            })
            .execute()
        )
        rows = list(response.data or [])
        if not rows:
            raise RuntimeError("Supabase did not return the created role")
        role_row = rows[0]
        role_id = str(role_row["id"])

        mandatory_by_skill: dict[str, int] = {}
        for requirement in role.mandatory:
            mandatory_by_skill[requirement.skill] = max(
                mandatory_by_skill.get(requirement.skill, 0),
                _safe_level(requirement.required_level),
            )
        if mandatory_by_skill:
            (
                client.table("role_requirements")
                .upsert([
                    {
                        "role_id": role_id,
                        "skill_id": id_by_key[skill_key],
                        "required_level": level,
                    }
                    for skill_key, level in sorted(mandatory_by_skill.items())
                ], on_conflict="role_id,skill_id")
                .execute()
            )

        used_group_keys: set[str] = set()
        for group_index, group in enumerate(role.alternative_groups, start=1):
            base_group_key = _slug(group.group_label, f"group-{group_index}")
            group_key = base_group_key
            suffix = 2
            while group_key in used_group_keys:
                group_key = f"{base_group_key}-{suffix}"
                suffix += 1
            used_group_keys.add(group_key)

            group_response = (
                client.table("role_alternative_groups")
                .insert({
                    "role_id": role_id,
                    "group_key": group_key,
                    "group_label": group.group_label.strip() or f"Option group {group_index}",
                })
                .execute()
            )
            group_rows = list(group_response.data or [])
            if not group_rows:
                raise RuntimeError("Supabase did not return the created alternative group")
            group_id = str(group_rows[0]["id"])

            used_option_labels: set[str] = set()
            for option_index, option in enumerate(group.options, start=1):
                base_label = option.label.strip() or f"Option {option_index}"
                option_label = base_label
                suffix = 2
                while option_label in used_option_labels:
                    option_label = f"{base_label} ({suffix})"
                    suffix += 1
                used_option_labels.add(option_label)

                option_response = (
                    client.table("role_alternative_options")
                    .insert({
                        "group_id": group_id,
                        "label": option_label,
                        "sort_order": option_index - 1,
                    })
                    .execute()
                )
                option_rows = list(option_response.data or [])
                if not option_rows:
                    raise RuntimeError("Supabase did not return the created alternative option")
                option_id = str(option_rows[0]["id"])

                option_by_skill: dict[str, int] = {}
                for requirement in option.skills:
                    option_by_skill[requirement.skill] = max(
                        option_by_skill.get(requirement.skill, 0),
                        _safe_level(requirement.required_level),
                    )
                if option_by_skill:
                    (
                        client.table("role_alternative_option_skills")
                        .upsert([
                            {
                                "option_id": option_id,
                                "skill_id": id_by_key[skill_key],
                                "required_level": level,
                            }
                            for skill_key, level in sorted(option_by_skill.items())
                        ], on_conflict="option_id,skill_id")
                        .execute()
                    )
        return role_row
    except Exception:
        if role_row is not None:
            client.table("roles").delete().eq("id", str(role_row["id"])).execute()
        raise


def _norm_key(value: Any) -> str:
    return str(value or "").strip().lower()


def _insert_new_rows(
    client: Any,
    table: str,
    employee_id: str,
    rows: list[dict[str, Any]],
    key_fields: list[str],
) -> int:
    """Insert only rows whose identifying fields this EMPLOYEE does not
    already have.

    Re-parsing the same resume therefore never duplicates entries, while
    manually created rows are always preserved. The dedupe is scoped to the
    employee on purpose: two colleagues holding the same certification or
    having worked at the same company must both get their rows.
    """
    if not rows:
        return 0
    existing = (
        client.table(table)
        .select(",".join(key_fields))
        .eq("employee_id", employee_id)
        .execute()
    )
    existing_keys = {
        tuple(_norm_key(row.get(field)) for field in key_fields)
        for row in list(existing.data or [])
    }
    fresh = [
        row for row in rows
        if tuple(_norm_key(row.get(field)) for field in key_fields) not in existing_keys
    ]
    if not fresh:
        return 0
    client.table(table).insert(fresh).execute()
    return len(fresh)


def persist_resume_profile(
    client: Any,
    employee_id: str,
    parsed_resume: Any,
) -> dict[str, int]:
    """Automatically fill the employee's profile from a parsed resume.

    Skills are handled by ``persist_resume_assessments``; this covers work
    experience, education, certifications, publications, awards, and
    achievements, plus the bio summary. Existing rows are never overwritten
    or duplicated, only genuinely new items are inserted, and the bio is
    only set when it is still empty.
    """
    added: dict[str, int] = {}

    summary = str(parsed_resume.summary or "").strip()
    if summary:
        response = (
            client.table("employees")
            .select("bio")
            .eq("id", employee_id)
            .execute()
        )
        rows = list(response.data or [])
        if rows and not str(rows[0].get("bio") or "").strip():
            (
                client.table("employees")
                .update({"bio": summary})
                .eq("id", employee_id)
                .execute()
            )
            added["bio"] = 1

    experiences = []
    for item in parsed_resume.work_experience:
        company = str(item.company or "").strip() or "Unknown company"
        title = str(item.title or "").strip() or "Unknown title"
        experiences.append({
            "employee_id": employee_id,
            "company": company,
            "job_title": title,
            "start_date": _coerce_date(item.start_date),
            "end_date": _coerce_date(item.end_date),
            "description": str(item.description or "").strip() or None,
        })
    count = _insert_new_rows(
        client, "employee_experience", employee_id, experiences,
        ["company", "job_title", "start_date"],
    )
    if count:
        added["experience"] = count

    education = []
    for item in parsed_resume.education:
        institution = str(item.institution or "").strip() or "Unknown institution"
        education.append({
            "employee_id": employee_id,
            "institution": institution,
            "degree": str(item.degree or "").strip() or None,
            "field_of_study": str(item.field_of_study or "").strip() or None,
            "start_date": _coerce_date(item.graduation_year),
        })
    count = _insert_new_rows(
        client, "employee_education", employee_id, education,
        ["institution", "degree", "field_of_study"],
    )
    if count:
        added["education"] = count

    certifications = [
        {
            "employee_id": employee_id,
            "name": str(name or "").strip(),
        }
        for name in parsed_resume.certifications
        if str(name or "").strip()
    ]
    count = _insert_new_rows(client, "employee_certifications", employee_id, certifications, ["name"])
    if count:
        added["certifications"] = count

    publications = []
    for item in parsed_resume.publications:
        title = str(item.title or "").strip()
        if not title:
            continue
        publications.append({
            "employee_id": employee_id,
            "title": title,
            "publisher": str(item.publisher or "").strip() or None,
            "publication_date": _coerce_date(item.publication_date),
            "url": str(item.url or "").strip() or None,
            "summary": str(item.summary or "").strip() or None,
        })
    count = _insert_new_rows(client, "employee_publications", employee_id, publications, ["title"])
    if count:
        added["publications"] = count

    awards = []
    for item in parsed_resume.awards:
        title = str(item.title or "").strip()
        if not title:
            continue
        awards.append({
            "employee_id": employee_id,
            "title": title,
            "issuer": str(item.issuer or "").strip() or None,
            "date": _coerce_date(item.date),
            "description": str(item.description or "").strip() or None,
        })
    count = _insert_new_rows(client, "employee_awards", employee_id, awards, ["title", "issuer"])
    if count:
        added["awards"] = count

    achievements = []
    for item in parsed_resume.achievements:
        title = str(item.title or "").strip()
        if not title:
            continue
        achievements.append({
            "employee_id": employee_id,
            "title": title,
            "description": str(item.description or "").strip() or None,
            "context": str(item.context or "").strip() or None,
            "date": _coerce_date(item.date),
        })
    count = _insert_new_rows(client, "employee_achievements", employee_id, achievements, ["title"])
    if count:
        added["achievements"] = count

    return added


def load_workforce_snapshots(client: Any) -> list[EmployeeSnapshot]:
    """Load every employee's aggregate skill levels for L&D analytics.

    Each snapshot carries the employee id, display name, persisted levels
    keyed by skill key, the source of each level, and the target role id.
    Only aggregate-safe fields are selected, no personal profile data.
    """
    employees = [row for row in fetch_all_rows(client, "employees", "id,full_name,email,target_role_id,user_type")
                 if row.get("user_type") == "employee"]
    skills = fetch_all_rows(client, "skills", "id,skill_key")
    key_by_id = {str(row["id"]): row["skill_key"] for row in skills}
    skill_rows = fetch_all_rows(
        client, "employee_skills", "employee_id,skill_id,level,source"
    )

    levels_by_employee: dict[str, dict[str, float]] = {}
    sources_by_employee: dict[str, dict[str, str]] = {}
    for row in skill_rows:
        skill_key = key_by_id.get(str(row["skill_id"]))
        if not skill_key:
            continue
        employee_id = str(row["employee_id"])
        levels = levels_by_employee.setdefault(employee_id, {})
        sources = sources_by_employee.setdefault(employee_id, {})
        try:
            level = round(float(row["level"]), 2)
        except (TypeError, ValueError):
            continue
        if level > levels.get(skill_key, 0):
            levels[skill_key] = level
            sources[skill_key] = str(row.get("source") or "unknown")

    return [
        EmployeeSnapshot(
            employee_id=str(row["id"]),
            name=row.get("full_name") or row.get("email") or "Employee",
            levels=levels_by_employee.get(str(row["id"]), {}),
            sources=sources_by_employee.get(str(row["id"]), {}),
            target_role_id=str(row["target_role_id"]) if row.get("target_role_id") else None,
        )
        for row in employees
    ]


def load_active_role_views(client: Any) -> list[RoleView]:
    """Load all active roles as flat RoleView objects for L&D analytics."""
    roles = fetch_all_rows(client, "roles", "id,name")
    skills = fetch_all_rows(client, "skills", "id,skill_key")
    key_by_id = {str(row["id"]): row["skill_key"] for row in skills}
    requirements = fetch_all_rows(
        client, "role_requirements", "role_id,skill_id,required_level"
    )
    groups = fetch_all_rows(
        client, "role_alternative_groups", "id,role_id,group_label"
    )
    options = fetch_all_rows(
        client, "role_alternative_options", "id,group_id,label,sort_order"
    )
    option_skills = fetch_all_rows(
        client, "role_alternative_option_skills", "option_id,skill_id,required_level"
    )

    views: list[RoleView] = []
    for role in roles:
        role_id = str(role["id"])
        mandatory = {
            key_by_id[str(row["skill_id"])]: int(row["required_level"])
            for row in requirements
            if str(row["role_id"]) == role_id and str(row["skill_id"]) in key_by_id
        }
        alternative_groups: dict[str, list[tuple[str, dict[str, int]]]] = {}
        for group in groups:
            if str(group["role_id"]) != role_id:
                continue
            group_options: list[tuple[str, dict[str, int]]] = []
            for option in options:
                if str(option["group_id"]) != str(group["id"]):
                    continue
                skills_map = {
                    key_by_id[str(row["skill_id"])]: int(row["required_level"])
                    for row in option_skills
                    if str(row["option_id"]) == str(option["id"])
                    and str(row["skill_id"]) in key_by_id
                }
                if skills_map:
                    group_options.append((option.get("label") or "Option", skills_map))
            if group_options:
                alternative_groups[group["group_label"]] = group_options
        views.append(
            RoleView(
                role_id=role_id,
                name=role["name"],
                mandatory=mandatory,
                alternative_groups=alternative_groups,
            )
        )
    return views
