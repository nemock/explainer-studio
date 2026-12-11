"""Open a recording booth's tab in the booth's own Chrome window (operator request,
2026-12-11: booth tabs were piling up in his main window among everything else).

Every booth opens its tab through open_booth_tab(): the video booth
(tools/launch_booth.py, which every routine uses), `explainer2 record` run directly,
and the audiobook booth. Standard library only: launch_booth.py runs under the system
python3, the booths under ~/myenv.

Window order: the Chrome window named BOOTH_WINDOW (Chrome's Window > Name Window…),
else the window this module opened for an earlier booth, else a new window. Chrome's
AppleScript can't name a window (its name is read-only), so a new window has no name;
its id goes in BOOTH_WINDOW_ID_FILE for reuse, and the operator can name it by hand.
Ids last until Chrome quits; after a restart the next booth opens a fresh window unless
session restore brought the named one back.

If Chrome isn't running, or AppleScript is refused (a background launch without
Automation permission), the tab opens the old way: `open -a "Google Chrome"`, which
lands it in whichever window was last in front, then plain `open`. Opening a tab never
raises, so it can never fail a booth launch."""
import subprocess
from pathlib import Path

BOOTH_WINDOW = "Voice Booth"
BOOTH_WINDOW_ID_FILE = (Path.home() / "Library" / "Application Support" / "explainer2"
                        / "booth_window_id")

# argv: url, remembered window id ("" if none). Neither is spliced into the text.
# The window is addressed as `window id N` throughout: `set index` on the loop
# variable is silently ignored by Chrome (measured 2026-12-11), by id it raises.
_SCRIPT = f'''on run argv
    set u to item 1 of argv
    set rid to item 2 of argv
    tell application "Google Chrome"
        set wid to missing value
        set how to ""
        repeat with w in windows
            if name of w is "{BOOTH_WINDOW}" then
                set wid to id of w
                set how to "named"
                exit repeat
            end if
        end repeat
        if wid is missing value and rid is not "" then
            repeat with w in windows
                if (id of w as text) is rid then
                    set wid to id of w
                    set how to "kept"
                    exit repeat
                end if
            end repeat
        end if
        if wid is missing value then
            set wid to id of (make new window)
            set URL of active tab of window id wid to u
            set how to "new"
        else
            tell window id wid to make new tab with properties {{URL:u}}
        end if
        set index of window id wid to 1
        activate
        return how & " " & (wid as text)
    end tell
end run'''


def tab_in_booth_window(url):
    """Open `url` as a new tab in the booth's own Chrome window and bring that window
    forward. Returns a short description of where the tab went, or None if it didn't
    (the caller falls back). Only runs while Chrome is already up: launching Chrome
    from AppleScript races session restore, which may bring back the named window."""
    try:
        up = subprocess.run(["/usr/bin/pgrep", "-x", "Google Chrome"],
                            capture_output=True, timeout=5)
        if up.returncode != 0:
            return None
        try:
            rid = BOOTH_WINDOW_ID_FILE.read_text().strip()
        except OSError:
            rid = ""
        r = subprocess.run(["/usr/bin/osascript", "-e", _SCRIPT, url, rid],
                           capture_output=True, text=True, timeout=15)
        out = r.stdout.strip()
        if r.returncode != 0:
            return None
        if out.startswith("named "):
            return f"the '{BOOTH_WINDOW}' window"
        if out.startswith("kept "):
            return "the booth window"
        if out.startswith("new "):
            try:
                BOOTH_WINDOW_ID_FILE.parent.mkdir(parents=True, exist_ok=True)
                BOOTH_WINDOW_ID_FILE.write_text(out[4:] + "\n")
            except OSError:
                pass
            return "a new booth window"
        return None
    except Exception:
        return None


def open_booth_tab(url):
    """Open the booth URL in the booth's own window, else the old way. Prints where it
    went. Never raises."""
    where = tab_in_booth_window(url)
    if where:
        print(f"booth tab opened in {where} -> {url}", flush=True)
        return
    try:
        r = subprocess.run(["/usr/bin/open", "-a", "Google Chrome", url],
                           capture_output=True, timeout=15)
        if r.returncode != 0:  # Chrome missing/renamed: default browser instead
            subprocess.run(["/usr/bin/open", url], capture_output=True, timeout=15)
        print(f"booth tab opened -> {url}", flush=True)
    except Exception as e:
        print(f"could not open a browser tab ({e}); open it yourself: {url}", flush=True)
