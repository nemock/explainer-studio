"""What both recording booths need to know that is not in the script: which session this
is (the header line and the tab name), and which microphone the operator uses.

Session identity (operator request, 2026-12-17): several booths can be open at once, some
for days, and a project title alone ("Voyager 1 stopped sending data") does not say whether
it is the daily tip, Wednesday's show or deep dive #89. Nothing here reaches the video.

Microphone: one small JSON file shared by every booth on every port. See
assets/booth_mic.js for why the browser can't be the one to remember it."""
import datetime
import json
import os
import re
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parents[3]
MIC_FILE = Path.home() / "Library" / "Application Support" / "explainer2" / "booth_mic.json"

# project folder -> what the operator calls the recording
WEEKDAY_SHOWS = {
    "Monday MedTech": "Monday",
    "Under the Hood": "Tuesday",
    "Founder_Tip_Tuesday": "Tuesday",
    "Robot Roundup": "Wednesday",
    "Who Signs The Check": "Wednesday",
    "The Teardown": "Thursday",
    "Failure Modes Friday": "Friday",
}
CONTENT_TYPES = {"deepdive": "Deep dive", "short": "Short", "masterclass": "Masterclass", "promo": "Promo"}
_DATE = re.compile(r"^(\d{4}-\d{2}-\d{2})")


def _family(d):
    try:
        return d.relative_to(WORKSPACE).parts[0]
    except (ValueError, IndexError):
        return d.parent.name


def _deck_title(d):
    try:
        return str(json.loads((d / "deck.json").read_text()).get("title") or "")
    except (OSError, ValueError, AttributeError):
        return ""


def describe(proj_dir, data):
    """{"kind", "detail", "date", "dated", "title"} for a video project. `kind` is the part
    to read from across the room; `date` is the project folder's date (ISO) or "", and
    `dated` says the recording belongs to that day rather than just having started on it."""
    d = Path(proj_dir).resolve()
    fam = _family(d)
    title = str(data.get("title") or d.name)
    m = _DATE.match(d.name)
    date = m.group(1) if m else ""
    try:
        datetime.date.fromisoformat(date)
    except ValueError:
        date = ""
    ctype = CONTENT_TYPES.get(data.get("content_type"), "Video")
    series = data.get("series") if isinstance(data.get("series"), dict) else {}
    detail = ""
    if fam in WEEKDAY_SHOWS:
        show = fam.replace("_", " ")
        kind, detail = f"{WEEKDAY_SHOWS[fam]} show", show
        # these projects are titled "<show> <date>"; the deck title carries the story
        title = _deck_title(d) or title
        title = re.sub(rf"^{re.escape(show)}\s*[:,—-]\s*", "", title)
    elif fam == "ig_carousel":
        kind = "Daily tip"
    elif series.get("title"):
        n, total = series.get("episode"), series.get("episodes_total")
        kind = (f"Episode {n}" + (f" of {total}" if total else "")) if n else ctype
        detail = str(series["title"])
    elif fam == "explainer-content":
        kind = ctype + (f" #{data['number']}" if data.get("number") else "")
    else:
        kind = ctype
        detail = fam.replace("_", " ")
        mod = re.match(r"^module-0*(\d+)$", d.name)
        if mod:
            kind = f"Module {mod.group(1)}"
    return {"kind": kind, "detail": detail, "date": date, "title": title,
            "dated": fam in WEEKDAY_SHOWS or fam == "ig_carousel"}


def load_mic(booth):
    """The mic name the operator last picked in this kind of booth ("video" or
    "audiobook"), or "". Kept apart so a book keeps one mic while the videos change."""
    try:
        return str(json.loads(MIC_FILE.read_text()).get(booth) or "")
    except (OSError, ValueError, AttributeError):
        return ""


def save_mic(booth, label):
    try:
        cur = json.loads(MIC_FILE.read_text())
        cur = cur if isinstance(cur, dict) else {}
    except (OSError, ValueError):
        cur = {}
    cur[booth] = str(label)[:200]
    MIC_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = MIC_FILE.with_name(f"{MIC_FILE.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(cur, indent=2))
    tmp.replace(MIC_FILE)
