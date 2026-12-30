from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any, Iterable

from skill_gap_system.skill_analysis.skill_graph import SkillGraphContext

def load_seed_dict(path: str | Path) -> dict[str, Any]:
    """Load a ``data.js`` fixture in an isolated Node.js VM context.

    Python cannot natively parse JavaScript IIFEs, `const` declarations, 
    or comments. Since Node.js is already installed (for the frontend),
    Node evaluates the fixture with only a synthetic ``window`` object and
    prints strict JSON back to Python.
    """
    resolved_path = Path(path).resolve()

    script = (
        "const fs=require('fs'),vm=require('vm');"
        "const file=process.argv[1];"
        "const sandbox={window:{}};"
        "vm.createContext(sandbox);"
        "vm.runInContext(fs.readFileSync(file,'utf8'),sandbox,{filename:file});"
        "process.stdout.write(JSON.stringify(sandbox.window.SKILL_DATA));"
    )

    try:
        result = subprocess.run(
            ["node", "-e", script, str(resolved_path)],
            capture_output=True,
            text=True,
            check=True,
        )
        data = json.loads(result.stdout)
    except FileNotFoundError:
        raise RuntimeError(
            "Node.js is required to parse .js seed files in the backend, "
            "but the 'node' command was not found. Ensure Node is installed "
            "and in your system PATH."
        )
    except subprocess.CalledProcessError as e:
        raise ValueError(f"Failed to parse data.js using Node.js:\n{e.stderr}")
    except json.JSONDecodeError as e:
        raise ValueError(
            f"Node did not return valid JSON. Output:\n{result.stdout}\nError: {e}"
        ) from e

    if not isinstance(data, dict):
        raise ValueError("data.js did not export a SKILL_DATA object")
    return data


def from_seed_file(path: str | Path) -> SkillGraphContext:
    """Build a graph from a prototype ``data.js`` seed file."""
    return from_seed_dict(load_seed_dict(path))


def from_seed_dict(data: dict[str, Any]) -> SkillGraphContext:
    """Build a SkillGraphContext from the prototype's SKILL_DATA dict."""
    nodes = []
    for n in data.get("nodes", []):
        nodes.append({
            "key": n["id"],
            "label": n.get("label") or n["id"],
            "category": n.get("category"),
        })

    raw_links = data.get("rawLinks", [])
    overrides = data.get("linkLevelOverrides", {}) or {}
    links = []
    for raw in raw_links:
        source = raw[0]
        target = raw[1]
        opts = raw[2] if len(raw) > 2 and raw[2] else {}
        kind = opts.get("kind", "requires")
        if kind == "requires-or":
            kind = "related"
        level = opts.get("level")
        if level is None:
            level = overrides.get(f"{source}->{target}", 1)
        links.append({
            "source": source,
            "target": target,
            "kind": kind,
            "required_level": level,
        })

    return SkillGraphContext.from_records(nodes=nodes, links=links)

def from_database_rows(skills: Iterable[dict], links: Iterable[dict], aspects: Iterable[dict] | None = None) -> SkillGraphContext:
    """Build from rows already fetched from `skills` and `skill_links`."""
    nodes = [
        {
            "key": r["skill_key"],
            "label": r.get("label") or r["skill_key"],
            "category": r.get("category", r.get("category_name")),
        }
        for r in skills
    ]
    links_list = [
        {
            "source": r["source_skill_key"],
            "target": r["target_skill_key"],
            "kind": r.get("kind", "requires"),
            "required_level": r.get("required_level", 1),
        }
        for r in links
    ]
    aspects_list = [
        {
            "parent": r.get("parent") or r.get("parent_skill_key"),
            "aspect": r.get("aspect") or r.get("aspect_skill_key"),
            "weight": r.get("weight", 1.0),
        }
        for r in (aspects or [])
    ]
    return SkillGraphContext.from_records(nodes=nodes, links=links_list, aspects=aspects_list)
