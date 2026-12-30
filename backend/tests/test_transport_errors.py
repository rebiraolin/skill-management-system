"""Transport failures answer with a retryable 503, not a crash-shaped 500.

Owner: the exception handlers registered in ``api/main.py``. Before they
existed, an httpx timeout raised by Supabase/storage in the middle of a
parse surfaced as "Resume parsing failed (ConnectTimeout)" - a message that
reads like a broken pipeline for what is just a blip.
"""
import asyncio
import json
import unittest

import httpx
from starlette.requests import Request

from skill_gap_system.api.main import app


def _post(path: str = "/analysis/jd-preview") -> Request:
    return Request(
        {
            "type": "http",
            "method": "POST",
            "scheme": "http",
            "server": ("testserver", 80),
            "path": path,
            "raw_path": path.encode(),
            "query_string": b"",
            "headers": [],
        }
    )


class TransportTimeoutTests(unittest.TestCase):
    def _handler(self):
        handler = app.exception_handlers.get(httpx.TimeoutException)
        self.assertIsNotNone(
            handler,
            "api.main must register a handler for httpx timeouts, otherwise "
            "a storage/Supabase blip escapes as an opaque 500",
        )
        return handler

    def test_timeout_is_a_retryable_503(self):
        response = asyncio.run(
            self._handler()(_post(), httpx.ConnectTimeout("timed out"))
        )
        self.assertEqual(response.status_code, 503)
        detail = json.loads(response.body)["detail"]
        self.assertIn("timed out", detail)
        self.assertIn("try again", detail)


if __name__ == "__main__":
    unittest.main()
