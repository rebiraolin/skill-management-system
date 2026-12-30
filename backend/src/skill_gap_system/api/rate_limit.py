"""Minimal per-user sliding-window rate limiting for LLM-costly endpoints.

No external dependency: a dependency factory returns a FastAPI dependency
that counts authenticated requests per user within a rolling window and
raises 429 when the limit is exceeded. State is in-process, which is correct
for the single-process deployments this service runs as; multi-worker
deployments share the LLM cache/rotation state via the database instead, so
this is a reasonable trade-off rather than a hard global guarantee.

The limits advertised in the admin UI (parse_rate_limit_per_hour,
quiz_rate_limit_per_min) are read from platform_settings with a short cache,
so saving them in Admin -> AI Models & Settings actually changes what the
server enforces - they used to be decorative: the limiters were built once
from hardcoded constants and the settings rows were never consulted.

The limiter fails open on internal errors (logging instead of 500-ing a
request that would otherwise succeed) - it's a cost guard, not an auth
control.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

logger = logging.getLogger(__name__)

_CLEANUP_INTERVAL_SECONDS = 300.0

#: platform_settings rows that tune the limiters, and their code defaults.
RATE_LIMIT_SETTING_KEYS = ("parse_rate_limit_per_hour", "quiz_rate_limit_per_min")

_LIMIT_TTL_SECONDS = 60.0
#: Bounds for admin-entered values: a limit of 0 would lock everyone out and
#: a limit of millions defeats the point of a cost guard.
_LIMIT_MIN, _LIMIT_MAX = 1, 10_000

_limits_cache: dict[str, tuple[float, int]] = {}
_limits_lock = threading.Lock()


def invalidate_rate_limits() -> None:
    """Forget cached admin-entered limits; called when a setting is saved."""
    with _limits_lock:
        _limits_cache.clear()


def _setting_limit(setting_key: str, default: int) -> int:
    """Current limit from platform_settings, cached for a minute.

    Missing, malformed or out-of-range values fall back to the code default
    (the same number the UI shows before anyone edits it), and a failing
    database keeps the last good value.
    """
    now = time.monotonic()
    with _limits_lock:
        cached = _limits_cache.get(setting_key)
        if cached and now - cached[0] < _LIMIT_TTL_SECONDS:
            return cached[1]
        previous = cached[1] if cached else None
    value = default
    try:
        from skill_gap_system.api.dependencies import get_supabase_client

        client = get_supabase_client()
        if client is not None:
            rows = (
                client.table("platform_settings")
                .select("value")
                .eq("key", setting_key)
                .limit(1)
                .execute()
                .data
                or []
            )
            if rows:
                parsed = int(float(str(rows[0]["value"]).strip()))
                if _LIMIT_MIN <= parsed <= _LIMIT_MAX:
                    value = parsed
    except Exception as exc:  # pragma: no cover - depends on DB availability
        logger.debug("%s unreadable (%s); using previous value", setting_key, exc)
        value = previous if previous is not None else default
    with _limits_lock:
        _limits_cache[setting_key] = (now, value)
    return value


class _SlidingWindow:
    """Thread-safe per-user request timestamps within a rolling window."""

    def __init__(self, max_requests: int, window_seconds: float):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()
        self._last_cleanup = time.monotonic()

    def hit(self, key: str) -> int:
        """Record a hit and return the current count in the window."""
        now = time.monotonic()
        with self._lock:
            bucket = self._hits[key]
            cutoff = now - self.window_seconds
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            bucket.append(now)
            count = len(bucket)

            # Periodically drop empty buckets so idle users don't leak memory.
            if now - self._last_cleanup > _CLEANUP_INTERVAL_SECONDS:
                self._last_cleanup = now
                empty = [k for k, q in self._hits.items() if not q]
                for k in empty:
                    self._hits.pop(k, None)
            return count


def make_rate_limiter(
    max_requests: int,
    window_seconds: float,
    *,
    scope: str = "",
    setting_key: str | None = None,
):
    """Build a FastAPI dependency enforcing max_requests per user per window.

    ``scope`` namespaces limits so the same user can have separate buckets
    for parsing vs. interactive endpoints. ``setting_key`` names the
    platform_settings row that overrides ``max_requests`` at runtime (the
    window itself stays fixed).
    """
    limiter = _SlidingWindow(max_requests, window_seconds)

    def dependency(request: Request) -> None:
        try:
            user = getattr(request.state, "user_id", None) or "anonymous"
        except Exception:  # pragma: no cover - defensive
            user = "anonymous"
        limit = (
            _setting_limit(setting_key, max_requests) if setting_key else max_requests
        )
        key = f"{scope}:{user}" if scope else user
        count = limiter.hit(key)
        if count > limit:
            logger.info(
                "Rate limit exceeded for %s (%d in %.0fs window, limit %d)",
                key, count, window_seconds, limit,
            )
            raise HTTPException(
                status_code=429,
                detail="Too many requests. Please wait a moment and try again.",
            )

    return dependency


#: Shared buckets: parsing is expensive, interactive QA is chatty but cheap.
#: Defaults here; platform_settings rows (parse_rate_limit_per_hour,
#: quiz_rate_limit_per_min) adjust the admin-facing knobs at runtime.
PARSE_RATE_LIMIT = make_rate_limiter(
    20, 3600.0, scope="parse", setting_key="parse_rate_limit_per_hour"
)
INTEND_RATE_LIMIT = make_rate_limiter(120, 60.0, scope="intend")
QUIZ_RATE_LIMIT = make_rate_limiter(
    30, 60.0, scope="quiz", setting_key="quiz_rate_limit_per_min"
)
TEST_PIPELINE_RATE_LIMIT = make_rate_limiter(10, 3600.0, scope="test-pipeline")
