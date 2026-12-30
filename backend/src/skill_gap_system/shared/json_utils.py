"""Robust-ish JSON extraction from LLM output.

Free models (especially smaller ones on aggregator/free tiers) don't always
honor "respond with strict JSON, no markdown fences." This helper strips
common wrapping (```json fences, leading/trailing prose) before parsing, and
raises a clear error if the result still isn't valid JSON so callers can
decide how to fall back.
"""
from __future__ import annotations

import json
import re
from collections.abc import Mapping

_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


#: Keys a model may hide a plain string behind when it answers with an
#: object instead of a scalar.
_TEXT_KEYS = (
    "text",
    "value",
    "content",
    "title",
    "name",
    "label",
    "description",
    "note",
    "summary",
)


def as_text(value, _depth: int = 0) -> str:
    """Plain text out of an LLM field.

    Models answer string fields with an object (``{"text": "..."}``) OR with
    that object JSON-encoded as a string. Both forms leaked the raw JSON
    into role names, labels and evidence notes; unwrap them instead.
    """
    if value is None:
        return ""
    if isinstance(value, str):
        return _text_from_string(value, _depth)
    if isinstance(value, Mapping):
        for key in _TEXT_KEYS:
            if key in value:
                text = as_text(value[key])
                if text.strip():
                    return text
        return ""
    if isinstance(value, (list, tuple, set)):
        return " ".join(
            part
            for part in (as_text(item, _depth + 1) for item in value)
            if part.strip()
        )
    return str(value)


#: A model's own wrapper around a string, possibly truncated mid-object.
_JSON_TEXT_RE = re.compile(r'"text"\s*:\s*"((?:[^"\\]|\\.)*)"')


def _text_from_string(value: str, depth: int = 0) -> str:
    """Unwrap a JSON blob the model put in a string field.

    Covers the shapes seen in production: the object as a real JSON string,
    the same object embedded after a prefix, a TRUNCATED object (no closing
    brace - json.loads fails), and a Python-repr dict with single quotes.
    """
    stripped = value.strip()
    if not stripped or depth >= 3:
        return value
    if stripped.startswith("{") or stripped.startswith("["):
        candidates = [stripped]
        brace_at = stripped.find("{")
        if brace_at > 0:
            candidates.append(stripped[brace_at:])
        for candidate in candidates:
            try:
                parsed = json.loads(candidate)
            except ValueError:
                continue
            if isinstance(parsed, (Mapping, list)):
                return as_text(parsed, depth + 1)
        # Truncated / embedded object: pull the "text" value straight out,
        # whether or not the model's string was ever closed.
        unescaped = _extract_json_text(stripped)
        if unescaped is not None:
            return as_text(unescaped, depth + 1)
        # Python repr: {'text': '...'}
        if "'" in stripped and '": ' not in stripped:
            try:
                import ast

                parsed = ast.literal_eval(stripped)
            except (ValueError, SyntaxError):
                parsed = None
            if isinstance(parsed, (Mapping, list)):
                return as_text(parsed, depth + 1)
    elif "{" in stripped:
        unescaped = _extract_json_text(stripped)
        if unescaped is not None:
            return as_text(unescaped, depth + 1)
    return value


def _extract_json_text(stripped: str) -> str | None:
    """The `text` value inside a JSON-ish blob, or None.

    Handles the terminated form and the truncated one (max_tokens cut the
    object off, so there is no closing quote or brace).
    """
    match = _JSON_TEXT_RE.search(stripped)
    if match:
        try:
            return json.loads(f'"{match.group(1)}"')
        except ValueError:
            return match.group(1)
    start = re.search(r'"text"\s*:\s*"', stripped)
    if start:
        raw = stripped[start.end():]
        try:
            return json.loads(f'"{raw}"')
        except ValueError:
            return raw.replace("\\n", "\n").replace("\\t", "\t").replace('\\"', '"')
    return None


def single_line_text(value, max_len: int = 160) -> str:
    """First non-empty line of ``value``, spaces collapsed and capped.

    Job/role titles are one line. A model that echoes the whole JD into the
    title field must not turn the role name into a document: take its first
    line (which is the real title in that echo), then cap the length.
    """
    text = as_text(value)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    first = lines[0] if lines else ""
    if not first:
        first = " ".join(text.split())
    first = " ".join(first.split())
    if first.lstrip().startswith('{"'):
        # Still a blob after every unwrap attempt: better no title than a
        # JSON fragment displayed as a role name.
        before_brace = first.split("{", 1)[0].strip(" :\t")
        first = before_brace
    if len(first) > max_len:
        cut = first[:max_len].rstrip()
        first = cut.rsplit(" ", 1)[0] if " " in cut else cut
    return first


def coerce_list(value):
    """Return *value* as a list without splitting strings into characters.

    LLMs frequently return scalars where a list was requested. Treat a
    scalar as a single-item list, preserve existing list/tuple/set values,
    and normalize None to an empty list.
    """
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, (tuple, set)):
        return list(value)
    if isinstance(value, Mapping):
        return [value]
    return [value]


class LLMJSONParseError(ValueError):
    def __init__(self, raw_text: str, cause: Exception):
        self.raw_text = raw_text
        self.cause = cause
        super().__init__(f"Could not parse JSON from LLM output: {cause}. Raw (truncated): {raw_text[:300]!r}")


def parse_llm_json(text: str) -> dict | list:
    """Parses either a JSON object or a JSON array - the caller knows
    which shape to expect and validates accordingly.

    Uses json.loads(..., strict=False), which allows raw control characters
    (literal newlines, tabs, etc.) inside string values instead of requiring
    them escaped as \\n/\\t. This matters a lot for the PII-verification
    prompt specifically: it asks the model to echo back several paragraphs
    of resume text nearly verbatim inside a single JSON string, and smaller/
    faster free-tier models routinely fail to escape the literal newlines in
    that echoed text - which is technically invalid per the strict JSON
    spec, but is an extremely common and easy-to-tolerate LLM output
    pattern. strict=False was verified against real Groq output that failed
    under the default strict=True parsing.
    """
    cleaned = _FENCE_RE.sub("", text.strip()).strip()

    try:
        return json.loads(cleaned, strict=False)
    except json.JSONDecodeError:
        pass

    # Fallback: grab the first {...} or [...] block, whichever starts
    # first, in case the model added prose before/after the JSON despite
    # instructions.
    obj_start, obj_end = cleaned.find("{"), cleaned.rfind("}")
    arr_start, arr_end = cleaned.find("["), cleaned.rfind("]")

    candidates: list[str] = []
    if obj_start != -1 and obj_end > obj_start:
        candidates.append(("object", obj_start, cleaned[obj_start : obj_end + 1]))
    if arr_start != -1 and arr_end > arr_start:
        candidates.append(("array", arr_start, cleaned[arr_start : arr_end + 1]))
    candidates.sort(key=lambda c: c[1])  # prefer whichever block starts first

    for _, _, block in candidates:
        try:
            return json.loads(block, strict=False)
        except json.JSONDecodeError:
            continue

    raise LLMJSONParseError(text, ValueError("no JSON object or array found"))
