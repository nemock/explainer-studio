"""Bot-check / block-page detection for reference snapshots (2026-12-02).

Shared by tools/ref_snapshot.py (refuses to record a blocked capture) and validate.py
(refuses a ledger row that is one anyway). Origin: 2026-12-01, PM Guide module 9 — SEC's
"Your Request Originates from an Undeclared Automated Tool" page was saved as a valid
snapshot because none of the old hints matched it.
"""
import re

WALL_HINTS = re.compile(
    r"just a moment|verify you are human|captcha|access denied|"
    r"sign in to continue|log in to continue|subscribe to continue|"
    r"undeclared automated tool|automated (?:access|traffic|requests?)|"
    r"unusual traffic|are you a robot|not a robot|"
    r"request (?:originates|blocked)|you have been blocked|attention required|"
    r"pardon our interruption|checking your browser", re.I)
BLOCK_STATUSES = (401, 403, 429)
SHORT_PAGE = 600        # chars; a long article may mention "captcha" in passing


def looks_walled(title, text, status=None):
    """True when a captured page is a bot check, block page or login wall, not the source.
    The title alone decides (block pages title themselves); body text only counts on a
    short page, so a long essay that quotes the word "captcha" is not refused."""
    if (status or 0) in BLOCK_STATUSES:
        return True
    if WALL_HINTS.search(title or ""):
        return True
    text = text or ""
    return len(text) < SHORT_PAGE and bool(WALL_HINTS.search(text))


def row_is_walled(row):
    """A snapshots.json row that must not count as a citation record."""
    if row.get("walled") or row.get("needs_browser"):
        return True
    if row.get("method") == "import":
        return False                       # operator captured it by hand in a real browser
    return looks_walled(row.get("title"), "", row.get("status"))
