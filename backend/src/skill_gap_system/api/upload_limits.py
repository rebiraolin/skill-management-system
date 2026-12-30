"""Shared HTTP-boundary guards: upload limits and safe error details.

Kept dependency-free of FastAPI-specific logic where possible so the checks
can be reused from routers, CLI scripts, and tests.
"""
from __future__ import annotations

import logging
import time

from fastapi import HTTPException, UploadFile

logger = logging.getLogger(__name__)

#: Fallback cap on uploaded document size, used when the platform setting is
#: unreadable. The frontend mirrors whatever this module enforces (see GET
#: /analysis/limits) so the copy on the upload cards can never drift from
#: what the server actually accepts. The backend check itself must not
#: trust the client: without it, a single request could stream an
#: arbitrarily large body into memory (a cheap memory-DoS, since uploads
#: are read fully into RAM before any parsing starts).
DEFAULT_MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB

#: Older name kept for call sites and tests.
MAX_UPLOAD_BYTES = DEFAULT_MAX_UPLOAD_BYTES

MAX_UPLOAD_SETTING_KEY = "max_upload_mb"
_MAX_UPLOAD_TTL_SECONDS = 60.0

_max_upload_bytes = DEFAULT_MAX_UPLOAD_BYTES
_max_upload_read_at = 0.0


def max_upload_bytes() -> int:
    """Effective upload cap in bytes: ``platform_settings.max_upload_mb``.

    The admin edits it in Admin -> AI Models & Settings; before this it was
    decorative - the server always enforced 10 MB and the upload cards
    hardcoded the same number, so lowering it changed nothing anywhere.
    Cached for a minute so the hot path never waits on a query, and a
    failing database keeps the last good value instead of hammering.
    """
    global _max_upload_bytes, _max_upload_read_at

    now = time.monotonic()
    if now - _max_upload_read_at < _MAX_UPLOAD_TTL_SECONDS:
        return _max_upload_bytes
    _max_upload_read_at = now
    try:
        from skill_gap_system.api.dependencies import get_supabase_client

        client = get_supabase_client()
        if client is None:
            return _max_upload_bytes
        rows = (
            client.table("platform_settings")
            .select("value")
            .eq("key", MAX_UPLOAD_SETTING_KEY)
            .limit(1)
            .execute()
            .data
            or []
        )
        if rows:
            megabytes = float(rows[0]["value"])
            if 1 <= megabytes <= 100:
                _max_upload_bytes = int(megabytes * 1024 * 1024)
    except Exception as exc:  # pragma: no cover - depends on DB availability
        logger.debug(
            "max_upload_mb unavailable (%s); keeping %d bytes",
            exc,
            _max_upload_bytes,
        )
    return _max_upload_bytes


def invalidate_max_upload() -> None:
    """Forget the cached cap; called when the admin saves/deletes it."""
    global _max_upload_read_at
    _max_upload_read_at = 0.0


ALLOWED_DOCUMENT_SUFFIXES = (".txt", ".md", ".pdf", ".docx")

#: Uploaded documents must be parsed as text only. Empty-ish uploads carry
#: no signal for the pipeline and usually indicate a broken client.
MIN_UPLOAD_BYTES = 16

#: Exception class name -> wording a user can act on. Anything else falls
#: back to the class name itself (still safe: never the raw message).
_TRANSIENT_LABELS = {
    "ConnectTimeout": "a network timeout",
    "ReadTimeout": "a network timeout",
    "TimeoutException": "a network timeout",
    "ConnectError": "a network problem",
    "NetworkError": "a network problem",
    "RemoteProtocolError": "a network problem",
}


async def read_upload_bounded(upload: UploadFile) -> bytes:
    """Read an uploaded file with a hard size cap.

    Raises 413 when the file exceeds the configured cap so oversized
    bodies are rejected before they can exhaust memory. Also raises 400
    for empty/too-small payloads that no downstream parser could use.
    """
    limit = max_upload_bytes()
    size = 0
    chunks: list[bytes] = []
    while True:
        chunk = await upload.read(1024 * 1024)
        if not chunk:
            break
        size += len(chunk)
        if size > limit:
            raise HTTPException(
                status_code=413,
                detail=f"File exceeds the {limit // (1024 * 1024)} MB upload limit.",
            )
        chunks.append(chunk)
    data = b"".join(chunks)
    if size < MIN_UPLOAD_BYTES:
        raise HTTPException(
            status_code=400,
            detail="The uploaded file is empty or too small to parse.",
        )
    return data


def validate_document_suffix(filename: str | None) -> str:
    """Return the lowercased suffix of ``filename`` if it is allowed, else 400."""
    from pathlib import Path

    suffix = Path(filename or "").suffix.lower()
    if suffix not in ALLOWED_DOCUMENT_SUFFIXES:
        allowed = ", ".join(ALLOWED_DOCUMENT_SUFFIXES)
        raise HTTPException(
            400, f"Unsupported file type '{suffix}'. Supported: {allowed}"
        )
    return suffix


def safe_error_detail(exc: Exception, prefix: str) -> str:
    """A user-safe message for 500 responses.

    Raw exception text can leak filesystem paths, internal host names, or
    provider API error bodies, so the client gets a generic message plus
    the exception class name for correlation; the full detail stays in the
    server log. Transient network failures get a friendlier label: a bare
    "(ConnectTimeout)" reads like a crash, "a network timeout" reads like
    what it is.
    """
    transient = _TRANSIENT_LABELS.get(exc.__class__.__name__)
    if transient:
        return f"{prefix} ({transient}). Please try again in a moment."
    label = exc.__class__.__name__
    return f"{prefix} ({label}). Please try again or contact an administrator."
