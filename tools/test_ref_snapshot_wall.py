#!/usr/bin/env python3
"""A bot-check or block page is never recorded as a citation snapshot (2026-12-02).

Run:  python3 tools/test_ref_snapshot_wall.py     (offline: no browser, no network)

The failure it guards: 2026-12-01, PM Guide module 9. ref_snapshot.py exited 3 on SEC's
"Your Request Originates from an Undeclared Automated Tool" page yet still wrote a
snapshots.json row (walled: false) plus a JPG of the block page, and `validate` would have
accepted it as the source.
"""
import importlib.util
import io
import json
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from explainer2 import snapshotwall as W      # noqa: E402
from explainer2 import validate as V          # noqa: E402

spec = importlib.util.spec_from_file_location("ref_snapshot", ROOT / "tools" / "ref_snapshot.py")
rs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rs)

FAILS = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        FAILS.append(what)


SEC = "SEC.gov | Your Request Originates from an Undeclared Automated Tool"
SEC_BODY = ("Your Request Originates from an Undeclared Automated Tool\n"
            "To allow for equitable access to all users, SEC reserves the right to limit "
            "requests originating from undeclared automated tools.")

# --- detection ---
check(W.looks_walled(SEC, SEC_BODY, 200), "SEC 'Undeclared Automated Tool' page is a wall (title)")
check(W.looks_walled("SEC.gov", SEC_BODY, 200), "...and by its short body text alone")
check(W.looks_walled("Just a moment...", "", 200), "Cloudflare 'Just a moment' still a wall")
check(W.looks_walled("Real Article", "x" * 2000, 403), "a 403 is a wall whatever the page says")
check(not W.looks_walled("Snowflake 10-K", "revenue " * 500 + " captcha", 200),
      "a long real page that mentions 'captcha' in passing is not a wall")
check(not W.looks_walled("Automated Tools for Testing", "word " * 200, 200),
      "an ordinary title with 'Automated Tools' is not a wall")

# --- ledger rows ---
check(W.row_is_walled({"url": "u", "method": "chromium", "walled": False, "title": SEC}),
      "the exact bad 2026-12-01 row (walled:false, SEC title) is refused")
check(W.row_is_walled({"url": "u", "needs_browser": True, "title": "x"}),
      "an old needs_browser row is refused")
check(not W.row_is_walled({"url": "u", "method": "import", "title": None}),
      "a hand-captured --import row is accepted")
check(not W.row_is_walled({"url": "u", "method": "chromium", "status": 200, "title": "10-K"}),
      "a normal capture row is accepted")

# --- validate ---
tmp = Path(tempfile.mkdtemp(prefix="ref-snap-wall-"))
proj = tmp / "2026-12-01_test"
(proj / "sources").mkdir(parents=True)
(proj / "project.json").write_text("{}")
URL = "https://www.sec.gov/Archives/edgar/data/1/x.htm"
GOOD = "https://example.com/real"
text = f"See [10-K]({URL}) and [real]({GOOD})."
P = SimpleNamespace(dir=proj)
ledger = proj / "sources" / "snapshots.json"
ledger.write_text(json.dumps([
    {"url": URL, "method": "chromium", "walled": False, "title": SEC, "status": 200},
    {"url": GOOD, "method": "chromium", "walled": False, "title": "Real", "status": 200}]))
iss = V._snapshot_issues(P, text)
check(len(iss) == 1 and "block page" in iss[0] and URL in iss[0] and GOOD not in iss[0],
      "validate flags the block-page row and only that one")
ledger.write_text(json.dumps([
    {"url": URL, "method": "import", "title": None},
    {"url": GOOD, "method": "chromium", "walled": False, "title": "Real", "status": 200}]))
check(V._snapshot_issues(P, text) == [], "validate passes once the page is --imported")
ledger.unlink()
check(len(V._snapshot_issues(P, text)) == 1, "no ledger: still flagged missing")

# --- the tool: exit 3 records nothing and leaves no file ---
rs._head = lambda url: (200, url, "text/html", b"<html></html>")


def fake_capture(url, out):
    Path(out).write_bytes(b"\xff\xd8fake-jpeg")
    return {"status": 200, "final_url": url, "title": SEC, "height_px": 900,
            "truncated": False, "walled": W.looks_walled(SEC, SEC_BODY, 200)}


rs.capture_html = fake_capture
sys.argv = ["ref_snapshot.py", str(proj), URL, "--claim", "c"]
buf = io.StringIO()
with redirect_stdout(buf):
    code = rs.main()
check(code == 3, "a block page exits 3")
check(not ledger.exists(), "...and writes no snapshots.json row")
snaps = proj / "sources" / "snapshots"
check(not list(snaps.glob("*")), "...and leaves no image file")
check(json.loads(buf.getvalue()).get("recorded") is False, "...and says nothing was recorded")

# a good capture still records; a stale walled row doesn't count as 'already'
ledger.write_text(json.dumps([{"url": URL, "method": "chromium", "walled": False,
                               "title": SEC, "status": 200, "file": "x.jpg",
                               "captured_at": "2026-12-01T00:00:00+00:00"}]))
rs.capture_html = lambda url, out: (Path(out).write_bytes(b"\xff\xd8ok"),
                                    {"status": 200, "final_url": url, "title": "10-K",
                                     "height_px": 900, "truncated": False, "walled": False})[1]
with redirect_stdout(io.StringIO()):
    code = rs.main()
rows = json.loads(ledger.read_text())
check(code == 0 and len(rows) == 2 and rows[-1]["title"] == "10-K",
      "a good capture records even where a stale block-page row exists")

print()
if FAILS:
    print(f"{len(FAILS)} FAILED")
    sys.exit(1)
print("all passed")
