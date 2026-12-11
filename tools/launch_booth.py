#!/usr/bin/env python3
"""Launch the recording booth DETACHED so it survives the operator going AFK.

The problem this fixes (operator directive, 2026-06-23, said more than once):
launching `explainer2 record` as a harness-tracked background task means the
server dies when the machine/app suspends while the operator is away — which
freezes the booth UI mid-record (the Stop button stops responding because its
backend is gone). There is no reason for the operator's own server to stop.

The fix: start the booth under `caffeinate -ims` (block idle/display/system
sleep for the life of the server) AND in a brand-new session
(`start_new_session=True`, the setsid equivalent) so it is fully detached from
the launching shell and the Claude Code harness process group. It keeps running
until explicitly killed (see --stop), no matter who walks away.

Booth 2.0 Batch 3 (docs/booth-upgrade-plan.md): this launcher is now the SHARED
entry point for every voiced channel — the explainer2 deep dives AND the v1-based
daily skills (Founder Tip Tuesday, Monday MedTech, daily founder tip). It takes
any project dir with a project.json + script.json + voiceover/ (v1 script/1 and
v2 script/2 both render; optional fields degrade gracefully). v1's code is
frozen and untouched — routines simply call THIS script instead of v1's
`record-open`/`record-status`.

Usage:
  python3 tools/launch_booth.py <project_dir>            # start detached, wait for READY, pop the tab
  python3 tools/launch_booth.py --no-open <project_dir>  # same, but don't open a browser tab
  python3 tools/launch_booth.py --no-shorts <project_dir> # deepdive/masterclass with NO Shorts this run
  python3 tools/launch_booth.py --rerecord 15,22 [--why "<reason>"] <project_dir>
                                                        # reopen for re-takes: marks booth cards 15 and 22
                                                        # "needs re-record" (card = segment id + 1), via
                                                        # work/rerecord_request.json, until a newer take lands
                                                          # (without it, a missing shorts/plan.json REFUSES to launch)
  python3 tools/launch_booth.py --wait <project_dir>     # block until the green Finish button
                                                        # (plain terminal only; REFUSES inside
                                                        # a Claude session — see The Finish signal)
  python3 tools/launch_booth.py --status <project_dir>   # DONE / PENDING / NOT_OPEN (instant)
                                                        # PENDING only for a booth that
                                                        # identifies as THIS project
  python3 tools/launch_booth.py --claim <project_dir>    # CLAIMED / LOCKED — atomically claim completion so concurrent/resumed fires can't double-post
  python3 tools/launch_booth.py --stop <project_dir>    # stop ONLY that project's booth
  python3 tools/launch_booth.py --stop                   # stop EVERY booth in the pool

Tab opening (operator directive, 2026-07-04): a booth the operator can't see
isn't open. On a successful start — including the idempotent "already open for
this project" path — the launcher pops the booth URL as a Chrome tab. If a
Chrome window is named "Voice Booth" (Chrome's Window > Name Window…), the tab
opens there and that window comes forward (one AppleScript call, operator
request 2026-12-11). With no such window, the tab goes to the window the
launcher opened for the last booth, or to a new window whose id is saved in
~/Library/Application Support/explainer2/booth_window_id (Chrome can't name a
window from a script; the operator can name it by hand). If Chrome isn't running
or AppleScript is refused, it falls back to macOS `open`
(`open -a "Google Chrome" <url>`, then plain `open`), which lands the tab in
whichever window was last in front. No other browser automation, no control
over the tab after it appears. Best-effort — a failed open never fails the
launch (the URL is still printed). `--status` and `--wait` never open
anything; pass --no-open for headless/testing launches.

Port: each routine family gets its own stable "home" port (see FAMILY_HOME),
so a booth tab always serves its own routine's script and Chrome remembers the
mic grant per origin. Chrome scopes the mic grant to the exact origin, so a
stable per-routine port also means at most one mic re-grant, ever. If a family's
home port is already held (a same-family project, or an overflow), the launcher
falls back to the next free port in the 8765..8794 pool rather than failing an
unattended fire. The chosen URL is printed and recorded in <project>/work/booth_port.

The Finish signal (rewritten 2026-09-13, docs/booth-finish-local-plan.md): the booth
writes <project>/work/record_done.json when the operator clicks "Finish & render", posts a
macOS notification, and brings the originating desktop session forward with a
`claude://code/continue?session=<id>` deep link. The launcher records that session in
<project>/work/booth_origin.json at launch (from CLAUDE_CODE_SESSION_ID + the
~/.claude/sessions/<pid>.json record, so it knows the session is interactive and what it
is called). The SESSION DOES NOT WAIT: it ends its turn after READY and, when resumed,
runs `--status` (instant, durable).

Why the in-session waiter was retired: from 2026-06-23 to 2026-09-13 the SKILL armed
`--wait` as a harness background task. That task is a child of the session's CLI process,
and two things kill that process without telling anyone — the session reaper
(~/.claude/reaper/session_reaper.py, which TERMs any desktop session whose transcript is
45 min quiet and whose subtree burns no CPU, i.e. exactly a session waiting on the mic)
and desktop-app restarts. Of 60 waiters armed since June, about a third never reported
back. The sentinel was never lost; the session just had to be told by hand. `--wait`
therefore refuses to run when CLAUDE_CODE_SESSION_ID is set. From a plain terminal it
still blocks until Finish, scoped to THIS project's booth, with no 6-hour cap.
"""
import hashlib
import json
import re
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
WORKSPACE = Path("/Volumes/Casima/claudeCode")
BASE_PORT = 8765
NUM_PORTS = 30                                    # booth port pool: 8765..8794
ALL_PORTS = range(BASE_PORT, BASE_PORT + NUM_PORTS)
LOG = Path("/tmp/explainer-booth.log")

# Per-routine "home" port so each routine's booth keeps its own origin. Two goals:
# (1) a stray booth tab from a DIFFERENT routine can never end up serving this
# routine's script (the :8765 collision of 2026-07-22, where a Who-Signs-the-Check
# tab served an ISO 14971 masterclass deck), and (2) Chrome scopes the mic grant to
# the origin, so a stable per-routine port means Chrome re-asks for the mic at most
# once, ever, instead of every time the shared :8765 bounced to a fallback.
# Key = the path segment directly under the workspace root (the routine family).
# Residual (accepted): routines that SHARE a family dir (the two ig_carousel dailies)
# or run two projects in one day (explainer deep dives) still contend within their
# one home port and fall through to the free-port scan in start().
FAMILY_HOME = {
    "Monday MedTech":         8765,
    "Founder_Tip_Tuesday":    8766,
    "Who Signs The Check":    8767,
    "The Teardown":           8768,
    "Failure Modes Friday":   8769,
    "ig_carousel":            8770,   # daily founder tip AND daily beats both write here
    "explainer-content":      8771,   # explainer2 deep dives / studio
    "ISO_14971_Masterclass":  8772,
    "waveform-studio":        8773,
}
_HASH_BASE = 8780                                 # unlisted families hash into 8780..8794


def _family(project):
    """The routine family: the first path segment under the workspace root
    (e.g. 'Who Signs The Check', 'ig_carousel', 'ISO_14971_Masterclass')."""
    try:
        return Path(project).resolve().relative_to(WORKSPACE).parts[0]
    except (ValueError, IndexError):
        return Path(project).resolve().parent.name


def _preferred_port(project):
    """Stable home port for this project's routine family. Known families get an
    explicit port; anything else hashes deterministically into 8780..8794 so it
    still keeps a consistent origin without stepping on the explicit assignments."""
    fam = _family(project)
    if fam in FAMILY_HOME:
        return FAMILY_HOME[fam]
    span = BASE_PORT + NUM_PORTS - _HASH_BASE      # width of the hash band
    h = int(hashlib.sha1(fam.encode()).hexdigest(), 16)
    return _HASH_BASE + (h % span)


def _pids_on_port(port):
    out = subprocess.run(["/usr/sbin/lsof", "-ti", f"tcp:{port}"],
                         capture_output=True, text=True).stdout.split()
    return [int(p) for p in out if p.strip()]


def _booth_ports_in_use():
    return [p for p in ALL_PORTS if _pids_on_port(p)]


def _cmdline(pid):
    """Full command line of `pid`, or '' if it has gone away."""
    return subprocess.run(["/bin/ps", "-o", "command=", "-p", str(pid)],
                          capture_output=True, text=True).stdout.strip()


def _proc_label(cmd):
    """A short human label for a command line, e.g. 'daily_beats/server.py'."""
    parts = cmd.split()
    if not parts:
        return "unknown process"
    tok = next((t for t in parts[1:] if not t.startswith("-")), parts[0])
    p = Path(tok)
    return "/".join(p.parts[-2:]) if len(p.parts) > 1 else (p.name or "unknown process")


def _port_occupant(port):
    """Identify what is listening on `port`: None if free, else (is_booth, label).

    A LISTENER IS NOT A BOOTH (same lesson as status(), re-learned 2026-08-22). The
    launcher used to call any occupant of a pool port "another booth", so the daily
    beats server — holding :8770 under launchd since Aug 12 — made the launcher report
    a booth that did not exist, and sent the operator hunting for a stale recording tab.
    The booth's real signature is `python -m explainer2.cli record <project>`."""
    pids = _pids_on_port(port)
    if not pids:
        return None
    other = None
    for pid in pids:
        cmd = _cmdline(pid)
        if not cmd:
            continue
        parts = cmd.split()
        if "explainer2.cli" in parts and "record" in parts:
            i = parts.index("record")
            name = Path(parts[i + 1]).name if i + 1 < len(parts) else ""
            return (True, f"another booth ({name})" if name else "another booth")
        if other is None:
            other = _proc_label(cmd)
    return (False, other) if other else None


def _booth_project(port):
    """The project a booth on `port` is recording, resolved, or None if it is not a booth.

    Read off the LIVE process (`python -m explainer2.cli record <project>`), never from
    <project>/work/booth_port. That file records where a booth was last launched, which
    is not the same as what is running there now: ports are reused across projects, so a
    stale file points at whatever took the port next. Matching on the running command is
    the only way to be sure whose booth you are about to kill."""
    for pid in _pids_on_port(port):
        parts = _cmdline(pid).split()
        if "explainer2.cli" in parts and "record" in parts:
            i = parts.index("record")
            if i + 1 < len(parts):
                try:
                    return Path(parts[i + 1]).resolve()
                except OSError:
                    return None
    return None


def _project_port(project):
    """The port this project's booth was last launched on (work/booth_port)."""
    f = Path(project) / "work" / "booth_port"
    try:
        return int(f.read_text().strip())
    except (OSError, ValueError):
        return None


def stop(project=None):
    """Stop booths. With `project`, stop ONLY that project's booth.

    The unscoped form kills every booth in the pool, which is right for "clear the decks"
    and wrong for "I have finished recording". On 2026-09-02 a bare --stop, run to close
    one deep dive's booth on :8771, also killed an unrelated ig_carousel booth on :8765
    that had been open since 07:23. Nothing was lost only because that session had not yet
    recorded a take. Every other command in this pipeline takes a project directory; this
    one now does too."""
    ports = _booth_ports_in_use()
    if not ports:
        print(f"no booth running on {BASE_PORT}-{max(ALL_PORTS)}")
        return
    if project is not None:
        want = Path(project).resolve()
        mine = [pt for pt in ports if _booth_project(pt) == want]
        if not mine:
            # Say nothing died, and say what IS running, so the next move is obvious.
            others = [(pt, _booth_project(pt)) for pt in ports]
            running = ", ".join(f":{pt} {pr.name if pr else '(not a booth)'}" for pt, pr in others)
            print(f"no booth running for {want.name} — nothing stopped")
            if running:
                print(f"still up: {running}")
            return
        ports = mine
    stopped = 0
    for port in ports:
        occ = _port_occupant(port)
        if occ and not occ[0]:                # same rule as the note: identify, then act
            print(f"skipped :{port} — held by {occ[1]}, not a booth")
            continue
        for pid in _pids_on_port(port):
            subprocess.run(["/bin/kill", "-TERM", str(pid)])
        print(f"stopped booth on :{port}")
        stopped += 1
    if not stopped:
        print(f"no booth running on {BASE_PORT}-{max(ALL_PORTS)}")


def _clear_originating(proj):
    """Retire the scaffold's originating sentinel (2026-08-25).

    `explainer2 scaffold` drops work/originating.json to tell the launchd recording
    watcher that a live run is still AUTHORING this project, so the watcher's
    NOT_OPEN safety net must not open a booth for it yet. Reaching this launcher IS
    the routine saying it has finished authoring, so clear it on every path that
    opens or finds a booth. Never fails a launch: a missing file is the normal case
    for hand-made projects that never had a sentinel."""
    try:
        (proj / "work" / "originating.json").unlink(missing_ok=True)
    except OSError:
        pass


def _origin_info():
    """The Claude session this launcher is running inside, or None from a plain shell
    or a launchd relaunch. CLAUDE_CODE_SESSION_ID names the session; the matching
    ~/.claude/sessions/<pid>.json record says whether it is an interactive desktop
    session (the only kind worth deep-linking back to at Finish) and what the app
    calls it. A missing or unreadable record degrades to id-only, never to an error."""
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "").strip()
    if not sid:
        return None
    info = {"session_id": sid, "kind": None, "entrypoint": None, "name": None,
            "cwd": None, "launched_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    for f in Path.home().joinpath(".claude", "sessions").glob("*.json"):
        try:
            meta = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if meta.get("sessionId") != sid:
            continue
        for k in ("kind", "entrypoint", "name", "cwd"):
            info[k] = meta.get(k)
        break
    return info


def _write_origin(proj):
    """Record the originating session in work/booth_origin.json (2026-09-13). Written on
    every launch path, including "already open": the newest launcher is the session
    that wants the Finish deep link. Removed when there is no session, so a launchd
    relaunch cannot leave a stale record pointing at a session that has moved on."""
    f = Path(proj) / "work" / "booth_origin.json"
    info = _origin_info()
    try:
        if info is None:
            f.unlink(missing_ok=True)
        else:
            f.parent.mkdir(exist_ok=True)
            f.write_text(json.dumps(info, indent=2))
    except OSError:
        pass


BOOTH_WINDOW = "Voice Booth"   # the operator's named Chrome window (2026-12-11)
# Chrome's AppleScript can't name a window (its name is read-only), so when there is
# no "Voice Booth" window the launcher opens a new one and remembers its id here.
# Ids last until Chrome quits; after a restart the next booth opens a fresh window.
BOOTH_WINDOW_ID_FILE = (Path.home() / "Library" / "Application Support" / "explainer2"
                        / "booth_window_id")

# argv: url, remembered window id ("" if none). Neither is spliced into the text.
# Order: the window named BOOTH_WINDOW, then the remembered window, then a new one.
# The window is addressed as `window id N` throughout: `set index` on the loop
# variable is silently ignored by Chrome (measured 2026-12-11), by id it raises.
_BOOTH_WINDOW_SCRIPT = f'''on run argv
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


def _tab_in_booth_window(url):
    """Open `url` as a new tab in the booth's own Chrome window and bring it forward:
    the window named BOOTH_WINDOW, else the window this launcher opened last time,
    else a new window (whose id is saved for next time). Returns a short description
    of where the tab went, or None to fall back to `open`. Only runs while Chrome is
    already up (launching it from AppleScript races session restore, which may bring
    back the named window). Any failure (Automation permission denied from a
    background launch, timeout) returns None."""
    try:
        up = subprocess.run(["/usr/bin/pgrep", "-x", "Google Chrome"],
                            capture_output=True, timeout=5)
        if up.returncode != 0:
            return None
        try:
            rid = BOOTH_WINDOW_ID_FILE.read_text().strip()
        except OSError:
            rid = ""
        r = subprocess.run(["/usr/bin/osascript", "-e", _BOOTH_WINDOW_SCRIPT, url, rid],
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


def _pop_tab(url):
    """Open the booth URL as a tab in the operator's Chrome, in the booth's own window
    (see _tab_in_booth_window); otherwise macOS `open`, which picks the last-front
    window. Fire-and-forget: no tab control after it appears. Never fails the launch."""
    where = _tab_in_booth_window(url)
    if where:
        print(f"booth tab opened in {where} -> {url}")
        return
    try:
        r = subprocess.run(["/usr/bin/open", "-a", "Google Chrome", url],
                           capture_output=True, timeout=15)
        if r.returncode != 0:  # Chrome missing/renamed — default browser instead
            subprocess.run(["/usr/bin/open", url], capture_output=True, timeout=15)
        print(f"booth tab opened -> {url}")
    except Exception as e:
        print(f"could not open a browser tab ({e}); open it yourself: {url}")


def _project_title(proj):
    """The project's title, or '' if it has none. Used to tell 'this booth is not ours'
    apart from 'we have no way to tell', which matter differently in status()."""
    try:
        return str(json.loads((proj / "project.json").read_text()).get("title", ""))
    except Exception:
        return ""


def _booth_serves_project(port, proj):
    """Does the booth on `port` belong to THIS project? Checked by title match on
    the served page (cheap, no new endpoint). Best-effort: False on any error."""
    try:
        title = _project_title(proj)
        page = urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2).read().decode()
        return bool(title) and title in page
    except Exception:
        return False


def start(project, open_tab=True, allow_no_shorts=False):
    proj = Path(project).resolve()
    if not (proj / "project.json").exists() or not (proj / "script.json").exists():
        print(f"not a bookable project (need project.json + script.json): {proj}")
        return 1
    # Shorts-plan preflight (added 2026-07-28 after #52 opened the booth with no
    # shorts/plan.json, so the operator recorded the main script and none of the
    # native Short hooks/outros, and had to come back for a second session).
    # The recorder builds its card list from script.json + shorts/plan.json, so a
    # missing plan silently yields a main-script-only booth. Deep dives are supposed
    # to record their Shorts in the SAME sitting (shorts-playbook: every cut gets a
    # separately-recorded native hook + outro). Warn loudly; never block — a
    # deliberate no-Shorts run is legitimate.
    try:
        _ctype = json.loads((proj / "project.json").read_text()).get("content_type", "")
    except Exception:
        _ctype = ""
    # masterclass added 2026-08-24. The guard was scoped to deepdive only, so it stayed
    # silent for BOTH plg-guide episodes and the operator recorded the main script twice
    # without the Short hooks, needing a second sitting each time — the exact failure the
    # preflight was built for in the first place. A series episode ships Shorts like any
    # deep dive; the content type was never the thing that mattered.
    #
    # 2026-09-13: WARNING promoted to a REFUSAL (operator directive, #67). The warning
    # above has now failed three times in the same way — #52 (2026-07-28, the reason it
    # was built), both plg-guide modules (2026-08-24), and #67. In every case the session
    # read the warning, judged it, and launched anyway; on #67 it even surfaced the
    # warning to the operator as a question and opened the booth while waiting for the
    # answer. A warning a caller may reason past is not a control — it is a note. The
    # deliberate no-Shorts run stays possible, but it now has to be SAID (--no-shorts)
    # rather than assumed by silence.
    #
    # SCOPE, deliberately narrow: this reads content_type EXPLICITLY and fires only when
    # the field literally says deepdive/masterclass. The six unattended booth shows
    # (Founder_Tip_Tuesday, Monday MedTech, The Teardown, Who Signs The Check, Failure
    # Modes Friday, cvg-explainer) omit content_type entirely — 113 projects surveyed on
    # 2026-09-13, not one sets it — so they are structurally exempt and CANNOT be blocked
    # by this gate. Do not "improve" this by inferring the type from aspect ratio: 16:9
    # infers to deepdive, which would hand a blocking prompt to every unattended weekday
    # run and stall it until a human noticed.
    _missing_plan = (
        _ctype in ("deepdive", "masterclass")
        and not (proj / "shorts" / "plan.json").exists()
    )
    if _missing_plan and not allow_no_shorts:
        print(f"REFUSING to launch: no shorts/plan.json for a {_ctype}.")
        print()
        print("  The booth builds its cards from script.json + shorts/plan.json. With no")
        print("  plan, the native Short hooks and outros are not recordable — and they can")
        print("  only ever be recorded in the operator's voice, in this sitting. Launching")
        print("  now buys a second booth pass later, which is the failure this exists to stop.")
        print()
        print("  Fix:      author shorts/plan.json (references/shorts-playbook.md, SKILL.md §5c),")
        print("            then re-run this command.")
        print("  Genuine   pass --no-shorts to launch without them. Say it on purpose;")
        print("  no-Shorts don't let silence decide.")
        return 1
    if _missing_plan:
        print(f"NOTE: no shorts/plan.json for this {_ctype} — launching anyway (--no-shorts).")

    # A series episode owes its continuity-ledger entry BEFORE the booth, not after. The
    # ledger's own rule says so ("append when the script goes final — before the booth,
    # not after") and the reason is not tidiness: the ledger is the only record of what an
    # episode actually said that survives context compaction, so a later module checking a
    # backward reference against it finds nothing and either invents one or drops it.
    #
    # Written afterwards on modules 2 AND 3 of the Operator's Guide. Both times the entry
    # was correct and both times it was late, which is the signature of a rule that depends
    # on remembering. Operator, 2026-08-28: add the guard.
    #
    # The heading may say Module or Episode (2026-10-26). The Operator's Guide series write
    # "## Module NN"; the MedTech cybersecurity PM Guide writes "## Episode NN", and its first
    # booth warned that a ledger entry was missing when it was there.
    try:
        _series = json.loads((proj / "project.json").read_text()).get("series") or {}
    except Exception:
        _series = {}
    _ep = _series.get("episode")
    if _ep:
        _ledger = proj.parent / "continuity" / "ledger.md"
        if not _ledger.exists():
            print(f"WARNING: series episode {_ep} but no continuity ledger at {_ledger}.")
            print("         Later modules check backward references against it; without one they")
            print("         have nothing to cite.")
        elif not re.search(rf"^##\s+(?:Module|Episode)\s+0*{_ep}\b", _ledger.read_text(), re.M):
            print(f"WARNING: no continuity-ledger entry for Module/Episode {_ep:02d} in {_ledger.name}.")
            print("         The rule is to append it when the script goes final, BEFORE the booth.")
            print("         Write it now: concepts introduced (in the wording the video uses),")
            print("         running-example state, claims -> KB node, callbacks, forward hook.")
    # idempotency (v1 record-open parity): if a live booth already serves THIS
    # project, report it instead of opening a duplicate on a fallback port —
    # but still pop the tab: re-running the launcher means "get me the booth".
    for cand in _booth_ports_in_use():
        if _booth_serves_project(cand, proj):
            _clear_originating(proj)
            _write_origin(proj)
            print(f"booth already open for this project -> http://127.0.0.1:{cand}/")
            if open_tab:
                _pop_tab(f"http://127.0.0.1:{cand}/")
            return 0
    # marker semantics: --status says DONE iff work/record_done.json exists, so a
    # fresh launch must clear a stale one BEFORE the checker can ever see it. The
    # recorder clears it too, but do it here to close the launch->ready window.
    (proj / "work").mkdir(exist_ok=True)
    (proj / "work" / "record_done.json").unlink(missing_ok=True)
    _clear_originating(proj)
    _write_origin(proj)

    pref = _preferred_port(proj)
    ordered = [pref] + [p for p in ALL_PORTS if p != pref]
    port = next((cand for cand in ordered if not _pids_on_port(cand)), None)
    if port is None:
        print(f"no free booth port in {BASE_PORT}-{max(ALL_PORTS)}; run --stop first")
        return 1
    if port != pref:
        occ = _port_occupant(pref)
        if occ is None:                       # freed between the scan and now
            who = "was busy"
        elif occ[0]:
            who = f"held by {occ[1]}"
        else:
            who = f"held by {occ[1]} (not a booth)"
        print(f"note: home port :{pref} {who} — using :{port}; "
              f"Chrome will re-ask for the mic once on the new origin")

    env = dict(os.environ, EXPLAINER_RECORDER_PORT=str(port))
    url = f"http://127.0.0.1:{port}/"
    cmd = ["/usr/bin/caffeinate", "-ims",
           str(REPO / "bin" / "explainer2"), "record", str(proj), "--no-open"]
    with open(LOG, "ab") as lf:
        lf.write(f"\n=== booth launch {time.strftime('%Y-%m-%d %H:%M:%S')} :{port} {proj}\n".encode())
        p = subprocess.Popen(
            cmd, cwd=str(REPO), stdout=lf, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, start_new_session=True, env=env,
        )
    # wait for the server to answer before returning
    for _ in range(40):
        time.sleep(0.5)
        try:
            urllib.request.urlopen(url, timeout=1)
            (proj / "work" / "booth_port").write_text(str(port))
            print(f"booth READY (detached, caffeinated) pid={p.pid} -> {url}")
            print(f"log: {LOG}")
            if open_tab:
                _pop_tab(url)
            return 0
        except Exception:
            if p.poll() is not None:
                print(f"booth exited early (code {p.returncode}); see {LOG}")
                return 1
    print(f"booth started pid={p.pid} but did not answer in 20s; check {LOG}")
    return 1


def status(project):
    """Instant, script-friendly state for the routine checker tasks.
    Prints one of: DONE <json> | PENDING <url> | NOT_OPEN. Mirrors v1
    record-status semantics: DONE is durable (survives booth exit)."""
    proj = Path(project).resolve()
    marker = proj / "work" / "record_done.json"
    if marker.exists():
        print("DONE", marker.read_text().strip())
        return 0
    # A LISTENER IS NOT A BOOTH (fixed 2026-08-13). This used to report PENDING for any
    # process holding a pool port. With no work/booth_port yet it scanned the whole
    # 8765..8794 pool, so an unrelated server on a pool port answered for us — a Daily
    # Beats archive on 8770 made a project that had never been recorded report PENDING.
    # Unattended checkers read that as "booth already open" and wait instead of launching.
    # start() has always confirmed identity before reusing a port; status() now does too.
    port = _project_port(proj)
    if port and _pids_on_port(port):
        # We wrote work/booth_port ourselves, so a listener there is already good evidence.
        # The title check upgrades it; accept when the project has no title to check with,
        # rather than regressing an untitled project to NOT_OPEN.
        if _booth_serves_project(port, proj) or not _project_title(proj):
            print(f"PENDING http://127.0.0.1:{port}/")
            return 0
    # No recorded port, or it is no longer ours: scan the pool, but accept ONLY a port
    # that positively identifies as this project's booth.
    for cand in ALL_PORTS:
        if cand != port and _pids_on_port(cand) and _booth_serves_project(cand, proj):
            print(f"PENDING http://127.0.0.1:{cand}/")
            return 0
    print("NOT_OPEN")
    return 0


def claim(project):
    """Atomically claim the render+publish pipeline for a finished recording so
    that two checker fires (or one that suspended and resumed) can't BOTH run
    Steps 8-11 and double-post. Prints one of:

      CLAIMED           -> this fire won the race; proceed through completion.
      LOCKED done       -> a README already exists; the week is fully published.
                           (Nothing to do; STOP.)
      LOCKED <holder>   -> another fire is mid-completion right now; back off.

    The lock is work/publish_lock.json, created with O_CREAT|O_EXCL so exactly
    one caller can win even under concurrent fires. It self-heals: once the
    winner writes PROJ/README.md the week is done, and any later caller short-
    circuits on the README check before ever touching the lock. A stale lock
    (holder pid gone, no README) older than max_age_s is reclaimed so a fire
    that died mid-completion can't wedge the week forever."""
    proj = Path(project).resolve()
    if (proj / "README.md").exists():
        print("LOCKED done"); return 0
    lock = proj / "work" / "publish_lock.json"
    max_age_s = 45 * 60  # a completion run is minutes; 45m means the holder died
    payload = json.dumps({"pid": os.getpid(), "ts": time.time()})
    try:
        fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError:
        try:
            prev = json.loads(lock.read_text())
        except (OSError, ValueError):
            prev = {}
        pid, ts = prev.get("pid"), prev.get("ts", 0)
        alive = pid is not None and _pid_alive(pid)
        if alive or (time.time() - ts) < max_age_s:
            print("LOCKED", pid if pid is not None else "unknown"); return 0
        # stale: the previous holder is gone and it's been too long — reclaim it.
        lock.write_text(payload)
        print("CLAIMED"); return 0
    with os.fdopen(fd, "w") as fh:
        fh.write(payload)
    print("CLAIMED"); return 0


def _pid_alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def wait(project, max_seconds=24 * 3600, grace=60):
    """Block until the booth's Finish sentinel appears, then print it and return 0.

    Plain-terminal tool only. Inside a Claude session it refuses (exit 2): the session
    is not the waiter any more — the booth notifies and deep-links back at Finish, and
    the session runs --status when it is resumed. See the module docstring.

    Liveness is scoped to THIS project's booth. The old check ("any port in the pool
    listening?") returned 2 the moment a scoped --stop + relaunch opened a five-second
    gap (2026-07-03). Now a booth that is gone with no sentinel gets `grace` seconds to
    come back before this gives up. Returns 2 if it does not, 3 on max_seconds."""
    if os.environ.get("CLAUDE_CODE_SESSION_ID"):
        print("REFUSING to wait inside a Claude session.")
        print("  The session is not the booth's waiter (retired 2026-09-13): a background")
        print("  task here dies with the session process (session reaper, app restarts),")
        print("  and the Finish signal is durable anyway. End the turn. The booth notifies")
        print("  and reopens this session at Finish; on resume, run --status.")
        return 2
    proj = Path(project).resolve()
    marker = proj / "work" / "record_done.json"
    missing_since = None
    for _ in range(max_seconds):
        if marker.exists():
            print("RECORD FINISHED:", marker.read_text()); return 0
        alive = any(_booth_project(pt) == proj for pt in _booth_ports_in_use())
        if alive:
            missing_since = None
        elif missing_since is None:
            missing_since = time.time()
        elif time.time() - missing_since >= grace:
            if marker.exists():
                print("RECORD FINISHED:", marker.read_text()); return 0
            print(f"booth for {proj.name} gone for {grace}s with no finish marker "
                  f"(crashed or stopped early)"); return 2
        time.sleep(1)
    print(f"waiter timed out after {max_seconds}s with no Finish"); return 3


def take_rerecord(argv):
    """Pull `--rerecord N[,N...]` and `--why "..."` out of argv and, when cards are given,
    write work/rerecord_request.json in the project (the last positional argument) so the
    booth marks those cards "needs re-record" until a newer take replaces each one. Card
    numbers are BOOTH card numbers (card = segment id + 1). Returns argv without the flags;
    exits 2 on a malformed value.

    2026-11-27: a session reopening the booth for re-takes had no way to mark the card. A
    note on the card is not a marker, so the booth showed red only on cards whose text had
    changed, and never on the card the session actually wanted re-taken."""
    rerecord, why = [], "re-take requested"
    for flag in ("--rerecord", "--why"):
        if flag in argv:
            i = argv.index(flag)
            if i + 1 >= len(argv):
                print(f"{flag} needs a value"); sys.exit(2)
            val = argv[i + 1]
            argv = argv[:i] + argv[i + 2:]
            if flag == "--why":
                why = val
            else:
                try:
                    rerecord = sorted({int(x) for x in val.split(",") if x.strip()})
                except ValueError:
                    print(f"--rerecord takes booth card numbers like 15,22 (got {val!r})"); sys.exit(2)
                if not rerecord or min(rerecord) < 1:
                    print("--rerecord card numbers start at 1 (card = segment id + 1)"); sys.exit(2)
    if rerecord:
        if not (argv and not argv[-1].startswith("-") and Path(argv[-1]).is_dir()):
            print("--rerecord needs a project dir to launch"); sys.exit(2)
        req = Path(argv[-1]) / "work" / "rerecord_request.json"
        req.parent.mkdir(parents=True, exist_ok=True)
        req.write_text(json.dumps({"at": time.time(),
                                   "cards": {str(n - 1): why for n in rerecord}}, indent=2) + "\n")
        print(f"marked for re-record: booth card(s) {', '.join(map(str, rerecord))} -> {req}")
    return argv


if __name__ == "__main__":
    # --no-shorts is pulled out first so it composes with --no-open and with the bare
    # form, without disturbing the positional shapes below (argv is sys.argv[1:], so
    # every index here is the old one minus one).
    argv = sys.argv[1:]
    allow_no_shorts = "--no-shorts" in argv
    if allow_no_shorts:
        argv = [a for a in argv if a != "--no-shorts"]
    argv = take_rerecord(argv)

    if len(argv) >= 1 and argv[0] == "--stop":
        stop(argv[1] if len(argv) >= 2 else None)
    elif len(argv) == 2 and argv[0] == "--wait":
        sys.exit(wait(argv[1]))
    elif len(argv) == 2 and argv[0] == "--status":
        sys.exit(status(argv[1]))
    elif len(argv) == 2 and argv[0] == "--claim":
        sys.exit(claim(argv[1]))
    elif len(argv) == 2 and argv[0] == "--no-open":
        sys.exit(start(argv[1], open_tab=False, allow_no_shorts=allow_no_shorts))
    elif len(argv) == 1 and not argv[0].startswith("-"):
        sys.exit(start(argv[0], allow_no_shorts=allow_no_shorts))
    else:
        print(__doc__)
        sys.exit(2)
