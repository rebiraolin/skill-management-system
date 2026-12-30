"""Seed Supabase from the prototype's ``backend/data/seed/data.js`` fixture.

Run from the backend directory after installing the package:

    python scripts/seed_database.py --dry-run
    python scripts/seed_database.py

``employees.id`` references ``auth.users.id``, so arbitrary mock UUIDs are
not valid. To attach fixture skill profiles to real Auth users, copy
``employee_map.example.json`` and map each fixture id to an existing Auth
user UUID or email, then pass ``--employee-map path/to/map.json``.
"""
from __future__ import annotations

import argparse
import json
import logging
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from skill_gap_system.skill_analysis.skill_graph_loader import load_seed_dict
from skill_gap_system.skill_analysis.categories import CATEGORY_BY_KEY
from skill_gap_system.supabase_store import create_service_client, fetch_all_rows

logger = logging.getLogger("seed_database")
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

BATCH_SIZE = 200
DEFAULT_CATEGORY = "Uncategorized"
BACKEND_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SEED_PATH = BACKEND_ROOT / "data" / "seed" / "data.js"


def _batches(rows: list[dict[str, Any]], size: int = BATCH_SIZE):
    for start in range(0, len(rows), size):
        yield rows[start : start + size]


def _upsert_rows(
    client: Any,
    table: str,
    rows: list[dict[str, Any]],
    *,
    on_conflict: str,
) -> int:
    for batch in _batches(rows):
        (
            client.table(table)
            .upsert(batch, on_conflict=on_conflict)
            .execute()
        )
    logger.info("upserted %d rows into %s", len(rows), table)
    return len(rows)


def normalize_fixture_links(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Resolve fixture links to the schema's one-row-per-pair constraint.

    Exact duplicate pairs collapse. If duplicate entries disagree, a
    prerequisite (``requires``) beats an informational (``related``) link,
    and the highest explicit/override level wins.
    """
    overrides = data.get("linkLevelOverrides") or {}
    by_pair: dict[tuple[str, str], dict[str, Any]] = {}

    for raw in data.get("rawLinks", []):
        source, target = raw[0], raw[1]
        options = raw[2] if len(raw) > 2 and raw[2] else {}
        kind = options.get("kind", "requires")
        if kind == "requires-or":
            kind = "related"
        level = options.get("level")
        if level is None:
            level = overrides.get(f"{source}->{target}", 1)

        candidate = {
            "source_skill_key": source,
            "target_skill_key": target,
            "kind": kind,
            "required_level": int(level),
        }
        pair = (source, target)
        existing = by_pair.get(pair)

        if existing is None:
            by_pair[pair] = candidate
            continue

        existing["required_level"] = max(
            existing["required_level"], candidate["required_level"]
        )
        if candidate["kind"] == "requires":
            existing["kind"] = "requires"

    return list(by_pair.values())


def fixture_summary(data: dict[str, Any]) -> dict[str, int]:
    roles = data.get("roles", [])
    employees = data.get("employees", [])
    return {
        "skills": len(data.get("nodes", [])),
        "fixture_link_entries": len(data.get("rawLinks", [])),
        "database_links": len(normalize_fixture_links(data)),
        "roles": len(roles),
        "role_requirements": sum(len(role.get("required") or {}) for role in roles),
        "alternative_groups": sum(
            len(role.get("alternativeGroups") or {}) for role in roles
        ),
        "alternative_options": sum(
            len(options)
            for role in roles
            for options in (role.get("alternativeGroups") or {}).values()
        ),
        "alternative_option_skills": sum(
            len(option.get("skills") or {})
            for role in roles
            for options in (role.get("alternativeGroups") or {}).values()
            for option in options
        ),
        "fixture_employees": len(employees),
        "fixture_employee_skills": sum(
            len(employee.get("skills") or {}) for employee in employees
        ),
    }


def _seed_skills(client: Any, data: dict[str, Any]) -> dict[str, str]:
    rows = [
        {
            "skill_key": node["id"],
            "label": node.get("label") or node["id"],
            "category": node.get("category") or CATEGORY_BY_KEY.get(node.get("key") or node.get("id"), DEFAULT_CATEGORY),
        }
        for node in data.get("nodes", [])
    ]
    _upsert_rows(client, "skills", rows, on_conflict="skill_key")
    stored = fetch_all_rows(client, "skills", "id,skill_key")
    return {row["skill_key"]: row["id"] for row in stored}


def _seed_links(
    client: Any,
    data: dict[str, Any],
    skill_ids: dict[str, str],
) -> None:
    rows = [
        {
            "source_skill_id": skill_ids[link["source_skill_key"]],
            "target_skill_id": skill_ids[link["target_skill_key"]],
            "kind": link["kind"],
            "required_level": link["required_level"],
        }
        for link in normalize_fixture_links(data)
    ]
    _upsert_rows(
        client,
        "skill_links",
        rows,
        on_conflict="source_skill_id,target_skill_id",
    )


def _seed_roles(
    client: Any,
    data: dict[str, Any],
    skill_ids: dict[str, str],
) -> dict[str, str]:
    fixture_roles = data.get("roles", [])
    role_rows = [
        {
            "role_key": role["id"],
            "name": role.get("name") or role["id"],
            "is_active": True,
        }
        for role in fixture_roles
    ]
    _upsert_rows(client, "roles", role_rows, on_conflict="role_key")
    stored_roles = fetch_all_rows(client, "roles", "id,role_key")
    role_ids = {row["role_key"]: row["id"] for row in stored_roles}

    requirement_rows = [
        {
            "role_id": role_ids[role["id"]],
            "skill_id": skill_ids[skill_key],
            "required_level": int(level),
        }
        for role in fixture_roles
        for skill_key, level in (role.get("required") or {}).items()
    ]
    _upsert_rows(
        client,
        "role_requirements",
        requirement_rows,
        on_conflict="role_id,skill_id",
    )

    group_rows = [
        {
            "role_id": role_ids[role["id"]],
            "group_key": group_key,
            "group_label": group_key.replace("-", " ").replace("_", " ").title(),
        }
        for role in fixture_roles
        for group_key in (role.get("alternativeGroups") or {})
    ]
    _upsert_rows(
        client,
        "role_alternative_groups",
        group_rows,
        on_conflict="role_id,group_key",
    )
    stored_groups = fetch_all_rows(
        client, "role_alternative_groups", "id,role_id,group_key"
    )
    group_ids = {
        (str(row["role_id"]), row["group_key"]): row["id"]
        for row in stored_groups
    }

    option_rows = [
        {
            "group_id": group_ids[(str(role_ids[role["id"]]), group_key)],
            "label": option.get("label") or f"Option {index + 1}",
            "sort_order": index,
        }
        for role in fixture_roles
        for group_key, options in (role.get("alternativeGroups") or {}).items()
        for index, option in enumerate(options)
    ]
    _upsert_rows(
        client,
        "role_alternative_options",
        option_rows,
        on_conflict="group_id,label",
    )
    stored_options = fetch_all_rows(
        client, "role_alternative_options", "id,group_id,label"
    )
    option_ids = {
        (str(row["group_id"]), row["label"]): row["id"]
        for row in stored_options
    }

    option_skill_rows: list[dict[str, Any]] = []
    for role in fixture_roles:
        for group_key, options in (role.get("alternativeGroups") or {}).items():
            group_id = group_ids[(str(role_ids[role["id"]]), group_key)]
            for index, option in enumerate(options):
                label = option.get("label") or f"Option {index + 1}"
                option_id = option_ids[(str(group_id), label)]
                for skill_key, level in (option.get("skills") or {}).items():
                    option_skill_rows.append(
                        {
                            "option_id": option_id,
                            "skill_id": skill_ids[skill_key],
                            "required_level": int(level),
                        }
                    )

    _upsert_rows(
        client,
        "role_alternative_option_skills",
        option_skill_rows,
        on_conflict="option_id,skill_id",
    )
    return role_ids


def _read_employee_map(path: Path | None) -> dict[str, str]:
    if path is None:
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("employee map must be a JSON object")
    return {
        str(fixture_id): str(auth_reference).strip()
        for fixture_id, auth_reference in raw.items()
        if auth_reference
    }


def _seed_mapped_employees(
    client: Any,
    data: dict[str, Any],
    skill_ids: dict[str, str],
    employee_map: dict[str, str],
) -> int:
    if not employee_map:
        logger.warning(
            "skipping %d fixture employees: employees.id references auth.users.id; "
            "pass --employee-map to map fixtures to existing Auth users",
            len(data.get("employees", [])),
        )
        return 0

    profiles = fetch_all_rows(
        client, "employees", "id,full_name,email,user_type"
    )
    profile_by_id = {str(row["id"]): row for row in profiles}
    profile_by_email = {
        str(row["email"]).lower(): row for row in profiles if row.get("email")
    }
    fixtures = {row["id"]: row for row in data.get("employees", [])}
    employee_rows: list[dict[str, Any]] = []
    skill_rows: list[dict[str, Any]] = []

    for fixture_id, auth_reference in employee_map.items():
        fixture = fixtures.get(fixture_id)
        if fixture is None:
            raise ValueError(f"unknown fixture employee id: {fixture_id}")

        profile = profile_by_id.get(auth_reference) or profile_by_email.get(
            auth_reference.lower()
        )
        if profile is None:
            raise ValueError(
                f"{fixture_id} maps to {auth_reference!r}, but that Auth-backed "
                "employee row does not exist"
            )

        employee_id = profile["id"]
        employee_rows.append(
            {
                "id": employee_id,
                "full_name": fixture.get("name") or profile["full_name"],
                "email": profile["email"],
                "user_type": profile["user_type"],
            }
        )
        skill_rows.extend(
            {
                "employee_id": employee_id,
                "skill_id": skill_ids[skill_key],
                "level": int(level),
                "source": "self_assessed",
            }
            for skill_key, level in (fixture.get("skills") or {}).items()
        )

    _upsert_rows(client, "employees", employee_rows, on_conflict="id")
    _upsert_rows(
        client,
        "employee_skills",
        skill_rows,
        on_conflict="employee_id,skill_id",
    )
    return len(employee_rows)


def seed_database(
    client: Any,
    data: dict[str, Any],
    employee_map: dict[str, str] | None = None,
) -> dict[str, int]:
    skill_ids = _seed_skills(client, data)
    _seed_links(client, data, skill_ids)
    _seed_roles(client, data, skill_ids)
    mapped_count = _seed_mapped_employees(
        client, data, skill_ids, employee_map or {}
    )
    summary = fixture_summary(data)
    summary["mapped_employees_seeded"] = mapped_count
    return summary


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--seed-file",
        type=Path,
        help="Override the data.js path from backend settings",
    )
    parser.add_argument(
        "--employee-map",
        type=Path,
        help="JSON mapping of fixture employee ids to existing Auth UUIDs/emails",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Parse and validate fixture counts without connecting to Supabase",
    )
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    seed_path = (args.seed_file or DEFAULT_SEED_PATH).resolve()
    data = load_seed_dict(seed_path)
    summary = fixture_summary(data)

    if args.dry_run:
        print(json.dumps(summary, indent=2, sort_keys=True))
        return 0

    from skill_gap_system.config import Settings

    settings = Settings()
    client = create_service_client(
        settings.supabase_url,
        settings.supabase_service_role_key,
    )
    employee_map = _read_employee_map(args.employee_map)
    result = seed_database(client, data, employee_map)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
