"""Parse every resume/JD in data/resumes/ and data/jds/ into structured JSON.

Stateless demo/smoke-test harness for the parsing pipeline: nothing is
persisted or indexed - each parsed object is printed and/or written as a
JSON file. Ids are derived from filenames (e.g. "jane_doe_resume.pdf" ->
"jane_doe_resume").

Drop your own files into data/resumes/ and data/jds/ (.txt/.md/.pdf/.docx)
and re-run; nothing else needs to change.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import re
from pathlib import Path

from skill_gap_system.api.dependencies import get_llm_client, get_settings
from skill_gap_system.parsing.jd_parser import parse_jd
from skill_gap_system.parsing.resume_parser import parse_resume

logger = logging.getLogger("parse_samples")
logging.basicConfig(level=logging.INFO)

_SLUG_RE = re.compile(r"[^a-z0-9_]+")
SUPPORTED_SUFFIXES = {".txt", ".md", ".pdf", ".docx"}


def slugify(stem: str) -> str:
    return _SLUG_RE.sub("_", stem.lower()).strip("_")


async def _parse_dir(
    dir_path: Path,
    kind: str,
    llm_client,
    output_dir: Path | None,
    print_parsed: bool,
) -> int:
    files = sorted(p for p in dir_path.glob("*") if p.suffix.lower() in SUPPORTED_SUFFIXES)
    if not files:
        logger.warning("no %s files found in %s", kind, dir_path)
        return 0
    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)

    count = 0
    for path in files:
        item_id = slugify(path.stem)
        logger.info("parsing %s: %s -> id=%s", kind, path.name, item_id)
        if kind == "resume":
            parsed = await parse_resume(path, item_id, llm_client)
        else:
            parsed = await parse_jd(path, item_id, llm_client)

        text = json.dumps(parsed.model_dump(mode="json"), indent=2)
        if print_parsed:
            print(text)
        if output_dir is not None:
            out_file = output_dir / f"{item_id}.json"
            out_file.write_text(text, encoding="utf-8")
        count += 1
    return count


async def parse_all(output_dir: Path | None = None, print_parsed: bool = False) -> None:
    settings = get_settings()
    llm_client = get_llm_client()
    if llm_client is None:
        logger.warning("No LLM providers configured - parsing will use heuristic fallbacks only.")

    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)

    resumes_done = await _parse_dir(settings.resumes_dir, "resume", llm_client, output_dir / "resumes" if output_dir else None, print_parsed)
    jds_done = await _parse_dir(settings.jds_dir, "job", llm_client, output_dir / "jds" if output_dir else None, print_parsed)
    logger.info("done. resumes parsed: %d, JDs parsed: %d", resumes_done, jds_done)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output-dir", type=Path, default=None, help="Write each parsed object as <id>.json under this directory")
    parser.add_argument("--print-parsed", action="store_true", help="Print each parsed object as JSON")
    args = parser.parse_args()
    asyncio.run(parse_all(output_dir=args.output_dir, print_parsed=args.print_parsed))


if __name__ == "__main__":
    main()
