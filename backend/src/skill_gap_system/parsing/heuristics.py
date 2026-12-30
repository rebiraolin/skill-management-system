"""Small heuristics shared by resume_parser.py and jd_parser.py's
no-LLM fallback paths. Deliberately crude (keyword matching) - these only
run when every configured LLM provider is unavailable, so "directionally
reasonable" is the bar, not "accurate"."""
from __future__ import annotations

import re

_SENIORITY_KEYWORDS = [
    ("intern", "intern"),
    ("junior", "junior"),
    ("jr", "junior"),
    ("staff", "staff"),
    ("principal", "principal"),
    ("lead", "lead"),
    ("senior", "senior"),
    ("sr", "senior"),
    ("manager", "manager"),
    ("director", "director"),
    ("vp", "executive"),
    ("chief", "executive"),
]


def guess_seniority_level(text: str, window_chars: int = 500) -> str | None:
    """Scans only the first `window_chars` of the text (headline/current
    title area for a resume, title/opening paragraph for a JD) rather than
    the whole document. This matters: a resume's PAST roles (e.g. an
    internship from years ago, listed further down under work history)
    would otherwise outrank the person's current, more senior title just
    because "intern" happens to appear somewhere in the document.

    Matches on whole words only (via regex word boundaries) - a plain
    substring check would (and did, before this was caught in testing)
    misfire on "intern" inside "internal", or "lead" inside "leadership".

    Among multiple matches, returns whichever keyword occurs EARLIEST in
    the text, not earliest in the keyword list above - the headline/title
    is almost always first, and secondary mentions like "mentors junior
    engineers" in a senior role's description would otherwise incorrectly
    win just because "junior" happens to be checked before "senior" in a
    fixed priority order."""
    lowered = text[:window_chars].lower()
    best_level: str | None = None
    best_position = len(lowered) + 1
    for keyword, level in _SENIORITY_KEYWORDS:
        match = re.search(rf"\b{re.escape(keyword)}\b", lowered)
        if match and match.start() < best_position:
            best_position = match.start()
            best_level = level
    return best_level
