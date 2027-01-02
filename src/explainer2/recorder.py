# VENDORED_FROM: nemock/video-explainer-system @ d593aa41dc32d04e3b714b4731b1763f6e31843e (src/explainer/recorder.py) — copied 2026-06-10; diverges freely (v1 is frozen).
"""Integrated voiceover recorder (PRD §18.2). `explainer record <dir>` launches a local
browser teleprompter that records the mic per segment (MediaRecorder), saves each clip
straight into the project's voiceover/ folder, and supports re-recording — no external app.

Booth 2.0 (docs/booth-upgrade-plan.md):
  Batch 1 — Focus Mode teleprompter; HOT RELOAD (/segments re-reads the script from disk);
            INLINE EDIT (/edit writes back to script.json / shorts/plan.json with a
            one-time .pre-booth.bak per file per session).
  Batch 2 — instant take QC (/save analyzes the wav: peak, mean level, duration vs the
            ~150wpm estimate → green/amber/red badge); room-tone check (/roomtone);
            session wrap report (work/booth_session.json on Finish).
  Batch 4 — per-take DRIFT check (serialized mlx_whisper worker; defers while a render
            holds the machine render lock); take manager (/takes, /takefile, /promote);
            continuity playback is client-side.
  Batch 5 — /deckslide serves per-card slide JSON from deck.json for the in-booth
            mini-preview (rendered client-side; the true frames are Remotion's, so the
            booth shows an honest stylized cue, not a fake "exact" render).

Text stamping (2026-08-10): every saved take gets a `voiceover/<stem>.meta.json`
recording the card text it was recorded against, and Finish records a digest of the
whole script's spoken content. `explainer2 media` uses both to refuse to render a
script that changed after the audio — see media/scriptguard.py for the near-miss that
prompted it. Stamps move with their audio through archive_take/promote_take, so a
promoted take is never described by a different take's stamp.

Flub (2026-12-10, docs/video-booth-flub.md): /pauses lists the cut points in a card's take,
and /save with cut= and len= joins a pickup onto that take at the cut instead of replacing
it. The take before the cut and the raw pickup both go to the takes archive.

Sentence fix and yellow words (2026-12-30, same doc): /segments lists the card words the
transcript heard differently (wordcheck.py), /locate finds a sentence in the take, and /save
with cut=, end=, lead= and tail= puts a new reading of it in place of the old one.

Run it in the background; it returns when the operator clicks "Finish" in the browser."""
import fcntl
import atexit, json, os, queue, re, shutil, signal, subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

from .media import scriptguard
from . import audiofeedback, boothinfo, flub, qamarks, wordcheck

ASSETS = Path(__file__).parent / "assets"
WPM = 150                    # matches the client + script-playbook read-rate math
RENDER_LOCKFILE = "/tmp/explainer-render.lock"   # renderlock.LOCKFILE (shared, fixed)
DRIFT_TIMEOUT_S = 150            # hard cap on a drift transcription; a hung mlx_whisper must never hold this server's GIL
WHISPER_RECYCLE = 40             # takes per whisper process before a fresh one (GPU state must not pile up)
WHISPER_IDLE_S = 900             # an idle booth hands whisper's memory back after this long
WHISPER_SLOTFILE = "/tmp/explainer-whisper.lock"   # one loaded model on this Mac: see _Whisper
WHISPER_YIELD_IDLE_S = 2         # another booth wants the model: give it up after this long idle...
WHISPER_YIELD_HELD_S = 60        # ...or, working through a backlog, after holding it this long


def _resolve_tool(name):
    """Resolve an external binary by PATH, falling back to common install dirs.

    The booth is often launched detached from a scheduled/recovery context whose PATH
    lacks /opt/homebrew/bin, so a bare "ffmpeg" lookup fails inside /save and a take is
    captured but never finalized — the browser only sees a late "Save FAILED". Resolve
    once, at import, against PATH and the usual Homebrew/local dirs. The serve() preflight
    turns a still-unresolved tool into a loud startup failure. See routine_changes
    2026-07-16-recording-booth-ffmpeg-path-failure.
    """
    found = shutil.which(name)
    if found:
        return found
    for d in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"):
        cand = Path(d) / name
        if cand.exists():
            return str(cand)
    return name  # last resort; preflight fails loudly if it is genuinely absent


FFMPEG = _resolve_tool("ffmpeg")
FFPROBE = _resolve_tool("ffprobe")


class Transcript(str):
    """A take's transcript text, with whisper's word times on `.words` ([[word, start, end],
    ...]). A str, so every caller that wants only the text keeps working."""
    words = ()


class _Whisper:
    """One whisper CHILD process (whisper_worker.py), kept loaded between takes.

    mlx_whisper runs on the Metal GPU and holds the Python GIL, so a single hung
    transcription froze the entire booth (0% CPU, every /save and /clip wedged behind the
    stuck GIL). It therefore runs in a child process: a take that outlasts its timeout gets
    the child killed, and the next take starts a fresh one. Until 2026-12-11 every take got a
    new child, and loading the model was most of the cost (44 s against 4.8 s warm, for a
    34 s take on a busy machine). Flub needs a take's word times in seconds, so the child now
    stays up. It is replaced every WHISPER_RECYCLE takes so GPU state cannot pile up, and
    stop() hands its memory back (the booth calls it while a render runs and when idle).

    Only one child runs at a time on this Mac, whichever booth or test owns it: a loaded
    model is 1.7-2.5 GB, and six booths opened together took the 16 GB iMac down
    (2026-12-30). The owner holds a flock on WHISPER_SLOTFILE, which the OS drops if it
    dies. A take waits for the slot, and marks WHISPER_SLOTFILE.want so the owner gives
    it up between takes; a warm-up never waits, it is skipped."""

    def __init__(self):
        self.p, self.n, self.lock = None, 0, threading.Lock()
        self.slot, self.since, self.last, self.stopping = None, 0.0, 0.0, False
        self.cmd = [sys.executable, str(Path(__file__).with_name("whisper_worker.py"))]

    def _start(self):
        import tempfile
        self.err = tempfile.TemporaryFile()
        self.p = subprocess.Popen(self.cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.err, text=True)
        self.n = 0

    def _stop(self):
        if self.p is not None:
            try:
                self.p.kill()
                self.p.wait(5)
            except Exception:
                pass
            self.p = None
        if self.slot is not None:            # only once the child, and its memory, are gone
            self.slot.close()
            self.slot = None

    def stop(self):
        self.stopping = True                 # a take waiting for the slot holds the lock: let it go
        try:
            with self.lock:
                self._stop()
        finally:
            self.stopping = False

    def _take_slot(self, wait):
        """Own the Mac's one model slot. False if it is taken and we do not wait, or stop() ran."""
        slot, want = open(WHISPER_SLOTFILE, "a"), None
        try:
            while True:
                try:
                    fcntl.flock(slot, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    if want is None or not _render_active():
                        break
                    fcntl.flock(slot, fcntl.LOCK_UN)     # a render began while we waited: it goes first
                except BlockingIOError:
                    pass
                if not wait or self.stopping:
                    slot.close()
                    return False
                if want is None:
                    want = open(WHISPER_SLOTFILE + ".want", "a")
                    fcntl.flock(want, fcntl.LOCK_SH)
                time.sleep(0.25)
        finally:
            if want is not None:
                want.close()
        self.slot, self.since, self.last = slot, time.time(), time.time()
        threading.Thread(target=self._yield_slot, args=(slot,), daemon=True).start()
        return True

    def _yield_slot(self, slot):
        """While we own the slot: hand it over when idle, even if no take comes along."""
        while True:
            time.sleep(0.5)
            with self.lock:                  # never in the middle of a take
                if self.slot is not slot:
                    return
                self._yield_if_wanted()

    def _yield_if_wanted(self):
        """Give the slot up if another booth is waiting and we have had our turn. Lock held."""
        now = time.time()
        if self.slot is None or (now - self.last < WHISPER_YIELD_IDLE_S
                                 and now - self.since < WHISPER_YIELD_HELD_S):
            return
        with open(WHISPER_SLOTFILE + ".want", "a") as want:
            try:
                fcntl.flock(want, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return
            except BlockingIOError:
                self._stop()
        time.sleep(1)                        # let the waiter (it looks every 0.25 s) in before our next take

    @property
    def up(self):
        return self.p is not None and self.p.poll() is None

    def ask(self, req, timeout):
        import select
        with self.lock:
            self._yield_if_wanted()
            if not self.up or self.n >= WHISPER_RECYCLE:
                self._stop()
                # before the timeout starts: waiting for another booth is not a hang
                if not self._take_slot(wait="warm" not in req):
                    if "warm" in req:
                        return {}
                    raise RuntimeError("whisper was stopped while waiting for another booth")
                try:
                    self._start()
                except BaseException:
                    self._stop()
                    raise
            self.n += 1
            self.p.stdin.write(json.dumps(req) + "\n")
            self.p.stdin.flush()
            ready, _, _ = select.select([self.p.stdout], [], [], timeout)
            line = self.p.stdout.readline() if ready else None
            if line is None:
                self._stop()
                raise subprocess.TimeoutExpired("whisper", timeout)
            if not line:
                self.err.seek(0)
                tail = self.err.read().decode(errors="replace").strip()[-200:]
                self._stop()
                raise RuntimeError(tail or "whisper exited")
            self.last = time.time()
        out = json.loads(line)
        if "error" in out:
            raise RuntimeError(out["error"])
        return out


WHISPER = _Whisper()
atexit.register(WHISPER.stop)


def _transcribe_isolated(wav_path, model, timeout):
    """Transcribe one take in the whisper child (see _Whisper) with a hard timeout. Raises
    subprocess.TimeoutExpired on a hang (the caller marks the take errored and moves on).
    Word times cost nothing measurable on top (2026-12-11) and let Flub show which words a
    cut keeps."""
    out = WHISPER.ask({"wav": str(wav_path), "model": model}, timeout)
    t = Transcript(out["text"].strip())
    t.words = out.get("words") or []
    return t


def _warm_whisper(model, timeout):
    """Load the model before the first take needs it."""
    WHISPER.ask({"warm": model}, timeout)


_REAL_TRANSCRIBE = _transcribe_isolated      # tests swap the module's copy; then there is nothing to warm


def _split_say(note):
    """Pull the `SAY: Name = pho-NET-ic · Name2 = ...` first line out of a card note.

    Returns ([[name, phonetic], ...], remaining note). The booth draws each phonetic inline
    right after its name on the card (operator directive 2026-10-05: glancing at a note under
    the card broke his read). Display only: script.json `text`, the captions and the
    scriptguard hash are untouched. Parenthetical caveats ("(best rendering)") stay in the
    note line, not inline."""
    if not note or not note.startswith("SAY:"):
        return [], note
    first, _, rest = note.partition("\n")
    # A SAY line run straight into the note ("SAY: Keough = KEE-oh. Keough at ...", PM Guide
    # M5 card 36, 2026-10-30) drew the whole note inline on the card. The guide ends at its
    # first sentence; anything after it is note.
    m = re.match(r"(SAY:.*?\.)\s+(\S.*)", first)
    if m:
        first, rest = m.group(1).rstrip("."), "\n".join(x for x in (m.group(2), rest) if x)
    pairs = []
    for entry in first[len("SAY:"):].split(" · "):
        name, sep, ph = entry.partition("=")
        if not sep:
            continue
        ph = re.sub(r"\s*\(.*?\)", "", ph).strip()
        if name.strip() and ph:
            pairs.append([name.strip(), ph])
    caveats = [e.strip() for e in first[len("SAY:"):].split(" · ") if "(" in e]
    tail = ("Pronunciation: " + " · ".join(caveats)) if caveats else ""
    return pairs, "\n".join(x for x in (tail, rest) if x) or None


def _load_segments(proj):
    """Build the card list fresh from disk (script.json + shorts/plan.json).

    Called on every /segments request so mid-session edits — inline or external —
    show up on a page refresh instead of requiring a server restart. Returns
    (seg_list, stem) where stem maps card id -> clip filename stem."""
    from .media.common import effective_segments
    script = json.loads(proj.script_json.read_text())
    seg_list = []
    for s in effective_segments(proj, script):
        say, note = _split_say(s.get("note"))
        seg_list.append({"id": s["id"], "slide": s["slide"], "text": s["text"],
                         # optional v2 script fields — teleprompter context cues
                         "beat": s.get("beat"), "device": s.get("device"), "note": note,
                         # inline pronunciations, drawn beside the name on the card (display only)
                         "say": say,
                         # text conformed to the take by `adlib --apply`: the render's script
                         # guard exempts it, so the booth's stale marker must too (needs())
                         "adlib_applied": bool(s.get("adlib_applied"))})
    # Append the per-Short hook/outro lines from shorts/plan.json so the operator records
    # them in the SAME booth session (short-form best practices: a native 3–8s hook + a
    # short outro, recorded separately — NEVER lifted from the long-form). These save to
    # their own clip files (short_<slug>_{hook,outro}.wav), not seg_NNN.wav, so the shorts
    # cutter can find them. Additive: a cut with no hook/outro adds no cards.
    _next = (max(s["id"] for s in seg_list) + 1) if seg_list else 0
    _plan_path = proj.dir / "shorts" / "plan.json"
    if _plan_path.exists():
        try:
            _plan = json.loads(_plan_path.read_text())
        except Exception:
            _plan = []
        for _i, _cut in enumerate(_plan, 1):
            _slug = _cut.get("slug", f"cut{_i}")
            for _role in ("hook", "outro"):
                _line = _cut.get(_role)
                if not _line:
                    continue
                seg_list.append({
                    "id": _next, "slide": f"SHORT {_i} · {_role.upper()}", "text": _line,
                    "beat": None,
                    "device": f"⏩ SHORT {_i}/{len(_plan)} · {_role.upper()} — {_slug}",
                    "note": ("Punchy 3–8s. The very first words ARE the hook; no runway. "
                             "This is short-form only — do NOT reuse it in the long-form."
                             if _role == "hook" else
                             "Short outro (loops back into this Short's hook). Keep it tight; no sign-off."),
                    "clip": f"short_{_slug}_{_role}",
                    # where an inline edit of this card writes back to:
                    "plan_slug": _slug, "plan_role": _role,
                })
                _next += 1
    # A pronunciation authored once reaches every card that says the name, Shorts hook and
    # outro cards included (operator 2026-12-04, #22: the guide sat on one card, later cards
    # and the Shorts cards had none, and he dropped "Ankit Maheshwari" from a hook rather
    # than stumble). Shorts cards have no note of their own, so this is their only route.
    # Whole-word match, the same rule sayHtml applies when it draws the guide.
    _say_map = {}
    for s in seg_list:
        for _name, _ph in s.get("say") or []:
            _say_map.setdefault(_name, _ph)
            # a full name's surname carries its own part of the guide, so a later card that
            # says just "Rota" still gets "ROH-tah" (only when the words line up one to one)
            _nw, _pw = _name.split(), _ph.split()
            if len(_nw) > 1 and len(_nw) == len(_pw):
                _say_map.setdefault(_nw[-1], _pw[-1])
    for s in seg_list:
        _have = {n for n, _ in (s.get("say") or [])}
        _add = [[n, ph] for n, ph in _say_map.items() if n not in _have
                and re.search(rf"(?<![A-Za-z]){re.escape(n)}(?![A-Za-z])", s["text"])]
        # a surname whose full name is already guided on this card would draw its guide twice
        _full = _have | {n for n, _ in _add}
        _add = [[n, ph] for n, ph in _add if not any(n != f and n in f.split() for f in _full)]
        if _add:
            s["say"] = (s.get("say") or []) + _add
    stem = {s["id"]: (s.get("clip") or f"seg_{s['id']:03d}") for s in seg_list}
    return seg_list, stem


# ---------------------------------------------------------------- audio analysis

def _probe_wav(path: Path):
    """Duration + level stats via ffprobe/ffmpeg volumedetect. Cheap (<300ms)."""
    try:
        dur = float(subprocess.run(
            [FFPROBE, "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", str(path)], capture_output=True, text=True).stdout.strip())
    except (ValueError, TypeError):
        return None
    vd = subprocess.run([FFMPEG, "-hide_banner", "-i", str(path),
                         "-af", "volumedetect", "-f", "null", "-"],
                        capture_output=True, text=True).stderr
    mean = peak = None
    m = re.search(r"mean_volume:\s*(-?[\d.]+)\s*dB", vd)
    if m: mean = float(m.group(1))
    m = re.search(r"max_volume:\s*(-?[\d.]+)\s*dB", vd)
    if m: peak = float(m.group(1))
    return {"dur_s": round(dur, 2), "mean_db": mean, "peak_db": peak}


def _expected_s(text):
    w = len(re.findall(r"\S+", text or ""))
    return max(1, round(w / WPM * 60))


def _qc(text, path, room_db=None):
    """Turn a take into a verdict the operator can act on while still in the chair.
    Level, clipping and room noise come from audiofeedback (hum-filtered, voiced-frame
    level, room judged after the real narration cleanup); length is checked here.
    Amber is 'glance at it', red is 'retake'."""
    probe = _probe_wav(path)
    if not probe:
        return None
    try:
        a = audiofeedback.analyze(path, room_db)
    except Exception as e:                     # never let analysis break the booth
        a = {"level": "good", "notes": [], "analysis_error": str(e)[:200]}
    notes, level = list(a.get("notes", [])), a.get("level", "good")
    exp = _expected_s(text)
    dur = probe.get("dur_s", 0)
    if dur and exp and dur > exp * 1.6:
        notes.append(f"long: {dur:g}s vs ~{exp}s expected")
        level = "warn" if level == "good" else level
    elif dur and exp and dur < exp * 0.5:
        notes.append(f"short: {dur:g}s vs ~{exp}s expected (false start?)")
        level = "warn" if level == "good" else level
    return {**probe, **{k: v for k, v in a.items() if k not in ("level", "notes")},
            "expected_s": exp, "level": level, "notes": notes}


def _render_active():
    """True while a render holds the machine-global render lock — the drift worker
    backs off so whisper never competes with an encode for the 16 GB budget."""
    try:
        fd = open(RENDER_LOCKFILE, "a+")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(fd, fcntl.LOCK_UN)
            return False
        except BlockingIOError:
            return True
        finally:
            fd.close()
    except OSError:
        return False


def _announce_finish(proj, work_dir, result):
    """Tell the operator, and their Claude session, that recording is done (2026-09-13).

    Zero tokens, runs in the booth process, which is alive exactly until Finish. Two
    best-effort OS handoffs: a macOS notification, and — only when the launcher recorded
    an INTERACTIVE desktop session in work/booth_origin.json — an `open` of the app's
    `claude://code/continue?session=<id>` deep link so the operator lands back in the
    session that opened the booth. Nothing here can fail the Finish: the sentinel is
    already on disk before this runs, and every step swallows its own errors.

    Why not a waiter in the session: see docs/booth-finish-local-plan.md. A harness
    background task is a child of the session's CLI process, and the session reaper
    (45 min of quiet transcript + no CPU = a session at the mic) killed it silently."""
    title = str(proj.data.get("title", proj.dir.name))[:80]
    rec, miss = len(result.get("recorded", [])), len(result.get("missing", []))
    flagged = []
    try:
        flagged = json.loads((work_dir / "adlib_report.json").read_text()).get("rerecord", [])
    except Exception:
        pass
    origin = {}
    try:
        origin = json.loads((work_dir / "booth_origin.json").read_text())
    except Exception:
        pass
    text = f"{title}: {rec} card(s) recorded"
    if miss:
        text += f", {miss} missing"
    if flagged:
        text += f", {len(flagged)} flagged for re-record"
    name = origin.get("name")
    text += f". Resume session {name}." if name else ". Resume your session."
    safe = lambda v: str(v).replace("\\", " ").replace('"', "'")
    try:
        subprocess.run(["/usr/bin/osascript", "-e",
                        f'display notification "{safe(text)}" with title "Recording finished"'],
                       capture_output=True, timeout=15)
    except Exception:
        pass
    sid = origin.get("session_id")
    if sid and origin.get("kind") == "interactive" and origin.get("entrypoint") == "claude-desktop":
        try:
            subprocess.run(["/usr/bin/open", f"claude://code/continue?session={sid}"],
                           capture_output=True, timeout=15)
            print(f"FINISH: reopened session {name or sid}", flush=True)
        except Exception:
            pass


def run(proj, open_browser=True):
    vdir = proj.voiceover_dir
    # Finish signal (2026-06-23, reshaped 2026-09-13): the booth runs DETACHED so it survives
    # the operator going AFK, which hides the old "process returns on Finish" signal from the
    # harness. So drop a durable sentinel file when the green button is clicked. Until
    # 2026-09-13 a harness background task (launch_booth.py --wait) watched for it; that task
    # died with the session process (session reaper, app restarts), so now THIS process does
    # the telling: _announce_finish() posts a notification and deep-links the originating
    # session forward. Clear any stale sentinel now so --status can't see a previous run's.
    work_dir = proj.dir / "work"; work_dir.mkdir(exist_ok=True)
    done_marker = work_dir / "record_done.json"
    done_marker.unlink(missing_ok=True)
    # Same reasoning for the exit stamp written by the trap below: a stale one from
    # the PREVIOUS booth would let the watcher report an old cause of death against a
    # new booth that was SIGKILLed and stamped nothing.
    (work_dir / "booth_exit.json").unlink(missing_ok=True)
    html = (ASSETS / "recorder.html").read_text() \
        .replace("{{BOOTH_MIC_JS}}", (ASSETS / "booth_mic.js").read_text()) \
        .replace("{{TITLE}}", str(proj.data.get("title", "Voiceover"))) \
        .replace("{{IDENT}}", json.dumps(boothinfo.describe(proj.dir, proj.data)).replace("<", "\\u003c"))
    state = {"done": False, "t0": time.time()}
    lock = threading.Lock()          # serialize disk load/edit against each other
    cur = {}                         # latest {"segs": [...], "stem": {...}}
    edited = set()                   # card ids edited this session (chip in the UI)
    edit_log = []                    # per-edit {old,new} records; also streamed to work/booth_edits.jsonl
    backed_up = set()                # files already snapshotted to .pre-booth.bak this session
    qc_cache = {}                    # stem -> (mtime, qc dict)
    drift_state = {}                 # stem -> {"status": ..., "drift": float, "asr_text": str}
    heard = {}                       # stem -> (take_sig, transcript): the last one of that take, whatever drift_state says
    words_state = {}                 # stem -> {"sig": take_sig, "words": [[w, start, end]]} (flub highlight)
    words_tried = set()              # (stem, sig) whisper has already been asked about this session
    drift_q = queue.Queue()
    drift_enabled = os.environ.get("EXPLAINER_BOOTH_NO_DRIFT", "") != "1"
    roomtone = {}                    # analysis of voiceover/roomtone.wav

    def refresh():
        with lock:
            cur["segs"], cur["stem"] = _load_segments(proj)
        return cur["segs"]

    refresh()

    def wav(sid): return vdir / f"{cur['stem'][sid]}.wav"
    def recorded(sid): return wav(sid).exists()

    def takes(sid):
        return len(list(vdir.glob(f"{cur['stem'][sid]}.take*.wav"))) + (1 if recorded(sid) else 0)

    def _take_nums(sid):
        out = []
        for f in vdir.glob(f"{cur['stem'][sid]}.take*.wav"):
            m = re.search(r"\.take(\d+)\.wav$", f.name)
            if m:
                out.append(int(m.group(1)))
        return sorted(out)

    def archive_take(sid):
        """Keep the previous take before overwriting (retake history, PRD §5.3).
        Numbered max+1, NOT count+1 — /promote consumes an archive slot, and a
        count-based number would collide with (and silently overwrite) a
        surviving archive on the next save."""
        if recorded(sid):
            nums = _take_nums(sid)
            n = (nums[-1] + 1) if nums else 1
            st = cur["stem"][sid]
            wav(sid).rename(vdir / f"{st}.take{n}.wav")
            # the take's text record moves with its audio (scriptguard), so a
            # promoted archive is never described by a different take's stamp
            scriptguard.move_meta(vdir, st, f"{st}.take{n}")
            return n
        return 0

    def save_pickup(sid, pickup, join):
        """Flub or sentence fix: `join(base, pickup, out)` makes the pickup and the card's take
        into one new current take. Returns (what join returned, the archived take's number).

        The raw pickup is archived first, so a join that fails loses nothing and leaves the
        card's take as it was. Then the uncut take is archived like any replaced take."""
        st = cur["stem"][sid]
        text, slide = (card(sid) or {}).get("text", ""), (card(sid) or {}).get("slide")
        nums = _take_nums(sid)
        raw = f"{st}.take{(nums[-1] + 1) if nums else 1}"
        pickup = pickup.rename(vdir / f"{raw}.wav")
        scriptguard.stamp(vdir, raw, text, seg_id=sid, slide=slide, source="booth-pickup")
        joined = vdir / f"{st}.joined.tmp"
        try:
            made = join(wav(sid), pickup, joined)
            before = scriptguard.read_meta(vdir, st)
            prev = archive_take(sid)
            joined.replace(wav(sid))
        finally:
            joined.unlink(missing_ok=True)
        # The words before the cut were read from the text on the OLD stamp. If the card has
        # changed since, the joined take keeps that stamp, so it shows as "recorded against
        # older card text" until the operator approves it. No old stamp: none is invented.
        if before and before.get("text_sha256") == scriptguard.text_hash(text):
            scriptguard.stamp(vdir, st, text, seg_id=sid, slide=slide, source="booth")
        elif before:
            scriptguard.stamp(vdir, st, before.get("text", ""), seg_id=sid, slide=slide,
                              source="booth")
        return made, prev

    def card(sid):
        return next((s for s in cur["segs"] if s["id"] == sid), None)

    def qc_for(sid, force=False):
        """Cached QC keyed on (stem, mtime) so re-takes re-analyze automatically."""
        f = wav(sid)
        if not f.exists():
            return None
        st = cur["stem"][sid]
        mt = f.stat().st_mtime
        hit = qc_cache.get(st)
        if hit and hit[0] == mt and not force:
            return hit[1]
        c = card(sid)
        q = _qc(c["text"] if c else "", f, roomtone.get("floor_db"))
        qc_cache[st] = (mt, q)
        return q

    # ---------------- re-record markers + operator approval (2026-11-25) ----------------
    # Operator: when the booth is reopened for a re-record, mark each card that needs it,
    # and let him approve a take a transcript misheard. Three sources mark a card, each
    # only while the take on disk is the one it was about, and so does a QA mark on exact
    # words (qamarks.py, 2027-01-02), which then speaks for the request:
    #   request  work/rerecord_request.json, written by the recording watcher when it
    #            reopens the booth for a publish block; a take saved after it clears it
    #   stale    the take's text stamp no longer matches the card (scriptguard)
    #   missing  this booth's own drift check found the card's words missing (classify)
    # An approved take (work/take_approvals.json) shows as approved instead of marked.
    def _request():
        try:
            d = json.loads((work_dir / "rerecord_request.json").read_text())
            return float(d.get("at", 0)), {int(k): str(v) for k, v in (d.get("cards") or {}).items()}
        except (OSError, ValueError, TypeError, AttributeError):
            return 0.0, {}

    def needs(sid, req=None, marks=None):
        from .media.adlib import classify, take_sig
        if not recorded(sid):
            return []
        at, cards = req if req is not None else _request()
        marks, sig = qamarks.load(work_dir) if marks is None else marks, take_sig(wav(sid))
        out = [m["why"] for m in qamarks.open_marks(marks, sid, sig)]
        if (not out and sid in cards and wav(sid).stat().st_mtime <= at
                and not qamarks.cleared_since(marks, sid, sig, at)):
            out.append(cards[sid] or "flagged after the last render")
        c = card(sid) or {}
        meta = scriptguard.read_meta(vdir, cur["stem"][sid])
        # A card conformed to its take (`adlib_applied`) is exempt, exactly as in the render's
        # script guard: its text was rewritten FROM the audio, so an older stamp is not a stale
        # take. Without this the booth asked for re-records the render never blocks on (2026-11-27).
        if (meta and meta.get("text_sha256") and not c.get("adlib_applied")
                and meta["text_sha256"] != scriptguard.text_hash(c.get("text", ""))):
            out.append("recorded against older card text")
        dr = drift_state.get(cur["stem"][sid]) or {}
        if (dr.get("status") == "done"
                and classify(dr.get("drift", 0.0), c.get("text", ""), dr.get("asr_text", "")) == "rerecord"):
            out.append("words from the card are missing from the take")
        return out

    def approve(sid, on):
        from .media.adlib import set_approval
        if not recorded(sid) or not set_approval(work_dir, wav(sid), on):
            return False
        if on:
            # His approval is a ruling that this take says the card as written now, so it
            # carries the text stamp the render's script guard checks (scriptguard.py).
            c = card(sid) or {}
            scriptguard.stamp(vdir, cur["stem"][sid], c.get("text", ""), seg_id=sid,
                              slide=c.get("slide"), source="booth-approved")
        return True

    # ---------------- drift worker (Batch 4) ----------------
    def drift_enqueue(sid, front=False):
        """Queue a card's drift check. front=True puts it first (Flub is waiting on its word
        times), moving it up if it is already queued."""
        if not drift_enabled or not recorded(sid):
            return
        st = cur["stem"][sid]
        cs = drift_state.get(st, {})
        with drift_q.not_empty:                  # the queue's own lock
            if cs.get("status") in ("queued", "running"):
                if front and sid in drift_q.queue:
                    drift_q.queue.remove(sid)
                    drift_q.queue.appendleft(sid)
                return
            drift_state[st] = {"status": "queued"}
            if front:
                drift_q.queue.appendleft(sid)
            else:
                drift_q.queue.append(sid)
            drift_q.unfinished_tasks += 1
            drift_q.not_empty.notify()

    def restore_drift():
        """Results from earlier booth sessions, for the takes that have not changed since.
        Runs before the server opens, so a Finish can never beat it. The verdict comes from
        the stored transcript against the card's text NOW; a re-recorded card has a new
        wav, matches nothing here, and backfill queues it."""
        from .media.adlib import _drift, load_transcripts, saved_transcript, take_sig
        saved = load_transcripts(work_dir)
        for s in cur["segs"]:
            asr = saved_transcript(saved, wav(s["id"]))
            if asr is not None:
                sig = take_sig(wav(s["id"]))
                heard[cur["stem"][s["id"]]] = (sig, asr)
                words = saved[wav(s["id"]).stem].get("words")
                if words:                    # a reopened booth can place a sentence at once
                    words_state[cur["stem"][s["id"]]] = {"sig": sig, "words": words}
                drift_state[cur["stem"][s["id"]]] = {"status": "done", "asr_text": asr,
                                                     "drift": _drift(s["text"], asr)}

    if drift_enabled:
        restore_drift()

    def drift_worker():
        from .media.adlib import MODEL, _drift, save_transcript, take_sig   # shared thresholds + normalizer
        # load whisper now, so the first F of the session does not wait for it (not when a
        # test has stubbed transcription out or turned the check off, and never during a render)
        if drift_enabled and _transcribe_isolated is _REAL_TRANSCRIBE and not _render_active():
            try:
                _warm_whisper(MODEL, DRIFT_TIMEOUT_S)
            except Exception as e:
                print(f"DRIFT: whisper warm-up failed: {e!r}", flush=True)
        idle = time.time()
        while True:
            try:
                sid = drift_q.get(timeout=10)
            except queue.Empty:
                # hand whisper's memory back during a render, and when the booth sits idle
                if WHISPER.up and (_render_active() or time.time() - idle > WHISPER_IDLE_S):
                    WHISPER.stop()
                continue
            idle = time.time()
            if sid is None:
                return
            st = cur["stem"].get(sid)
            if st is None:
                continue
            if not recorded(sid):
                # a /save is mid-flight (the old take is archived, the new wav not out yet).
                # Clear the state or its drift_enqueue would stand down behind a "queued"
                # that nothing is working on.
                drift_state.pop(st, None)
                continue
            if _render_active():
                # never run whisper against an active encode (16 GB budget) — requeue
                drift_state[st] = {"status": "deferred"}
                WHISPER.stop()
                time.sleep(20)
                drift_q.put(sid)
                continue
            drift_state[st] = {"status": "running"}
            try:
                f = wav(sid)
                sig = take_sig(f)
                # transcribe in a child process (see _transcribe_isolated): a hung
                # mlx_whisper must never hold this server's GIL and freeze the booth.
                words_tried.add((st, tuple(sig or ())))
                asr = _transcribe_isolated(str(f), MODEL, DRIFT_TIMEOUT_S)
                c = card(sid)
                d = _drift(c["text"] if c else "", asr)
                # a re-take may have landed mid-transcription — only publish if still current
                if take_sig(f) == sig:
                    heard[st] = (sig, asr)
                    if getattr(asr, "words", None):
                        words_state[st] = {"sig": sig, "words": list(asr.words)}
                    drift_state[st] = {"status": "done", "drift": d, "asr_text": asr}
                    save_transcript(work_dir, f, sig, asr)   # survives a relaunch
                else:
                    # that re-take's drift_enqueue saw "running" and stood down, so its
                    # check is ours to queue or it would read "running" until Finish.
                    drift_state[st] = {"status": "queued"}
                    drift_q.put(sid)
            except subprocess.TimeoutExpired:
                drift_state[st] = {"status": "error",
                                   "error": f"drift transcription exceeded {DRIFT_TIMEOUT_S}s — skipped (booth unaffected)"}
            except Exception as e:
                drift_state[st] = {"status": "error", "error": str(e)[:200]}

    threading.Thread(target=drift_worker, daemon=True).start()

    def backfill():
        """Analyze takes that already exist (resumed session): QC sync, drift queued."""
        rt = vdir / "roomtone.wav"
        if rt.exists():                        # first, so take QC can use the room floor
            roomtone.update(_roomtone_verdict(rt))
        for s in list(cur["segs"]):
            if recorded(s["id"]):
                qc_for(s["id"])
                st = cur["stem"][s["id"]]
                if st not in drift_state:
                    drift_enqueue(s["id"])

    def _roomtone_verdict(path):
        return {**(_probe_wav(path) or {}), **audiofeedback.roomtone_verdict(path)}

    threading.Thread(target=backfill, daemon=True).start()

    def backup_once(path: Path):
        """One pre-edit snapshot per file per booth session — cheap undo, no clutter."""
        if str(path) not in backed_up and path.exists():
            shutil.copy2(path, path.with_name(path.name + ".pre-booth.bak"))
            backed_up.add(str(path))

    def _edit_kind(old, new):
        """Coarse label for what the operator did at the mic."""
        if new in old:
            return "cut"
        if old in new:
            return "addition"
        return "reword" if abs(len(old.split()) - len(new.split())) <= 2 else "rewrite"

    def log_edit(sid, slide, source, old, new):
        """Record an inline edit with both texts. Written at edit time rather than at
        wrap-up on purpose: a booth that exits without POSTing /done still leaves the
        evidence behind, and booth_session.json is not guaranteed to exist.

        This is the highest-signal writing feedback the pipeline produces — the operator
        rejecting a line at the moment he has to say it out loud. It used to evaporate
        into an overwritten script.json."""
        if old == new:
            return None
        rec = {"ts": round(time.time(), 3), "id": sid, "slide": slide, "source": source,
               "kind": _edit_kind(old, new), "old": old, "new": new}
        edit_log.append(rec)
        try:
            with (work_dir / "booth_edits.jsonl").open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except OSError:
            pass  # bookkeeping never breaks a recording session
        return rec

    def apply_edit(sid, new_text):
        """Write an inline edit back to its source of truth. Main cards -> script.json
        segments[].text; short hook/outro cards -> shorts/plan.json cut[role]."""
        c = card(sid)
        if c is None or not new_text.strip():
            return False
        new_text = new_text.strip()
        with lock:
            if c.get("plan_slug"):
                plan_path = proj.dir / "shorts" / "plan.json"
                plan = json.loads(plan_path.read_text())
                hit = False
                for cut in plan:
                    if cut.get("slug") == c["plan_slug"] and cut.get(c["plan_role"]):
                        backup_once(plan_path)
                        old_text = cut[c["plan_role"]]
                        cut[c["plan_role"]] = new_text
                        hit = True
                        break
                if not hit:
                    return False
                plan_path.write_text(json.dumps(plan, indent=2, ensure_ascii=False) + "\n")
                log_edit(sid, c.get("slide"), "shorts/plan.json", old_text, new_text)
            else:
                sp = proj.script_json
                script = json.loads(sp.read_text())
                hit = False
                for seg in script.get("segments", []):
                    if seg.get("id") == sid:
                        backup_once(sp)
                        old_text = seg["text"]
                        seg["text"] = new_text
                        hit = True
                        break
                if not hit:
                    return False
                sp.write_text(json.dumps(script, indent=2, ensure_ascii=False) + "\n")
                log_edit(sid, c.get("slide"), "script.json", old_text, new_text)
        edited.add(sid)
        refresh()
        # text changed → the old drift verdict no longer applies to this card
        st = cur["stem"].get(sid)
        if st and drift_state.get(st, {}).get("status") == "done":
            drift_enqueue(sid)
        return True

    def word_times(sid):
        """(whisper's word times for the take on disk, or None, and why not: "pending",
        "deferred" while a render holds whisper off, "none" if none are coming). Asking moves
        the card to the front of the drift queue, and queues it once more if its take was
        never transcribed with word times (a take restored from an earlier session)."""
        from .media.adlib import take_sig
        st = cur["stem"][sid]
        sig = take_sig(wav(sid))
        ws = words_state.get(st)
        if ws and ws["sig"] == sig:
            return ws["words"], "transcript"
        status = drift_state.get(st, {}).get("status")
        if status == "queued" or (status not in ("running", "deferred") and (st, tuple(sig or ())) not in words_tried):
            drift_enqueue(sid, front=True)
        status = drift_state.get(st, {}).get("status")
        return None, {"queued": "pending", "running": "pending", "deferred": "deferred"}.get(status, "none")

    def locate(sid, w0, w1, mark):
        """/locate: where card words w0..w1 are in the take, and the cuts to replace them."""
        words, status = word_times(sid)
        if words is None:
            return {"status": status}
        loc = flub.locate(wav(sid), (card(sid) or {}).get("text", ""), words, w0, w1, mark)
        return {"status": "ok", **loc} if loc else {"status": "notfound"}

    def questioned(sid, checks, approvals=None, marks=()):
        """The card's yellow words: what the transcript of this take heard differently, minus
        what the operator cleared, plus the words a QA run marked (these need no transcript).
        An approved take has none: that ruling outranks both.
        A take waiting to be transcribed again (for its word times) keeps the words it has."""
        from .media.adlib import is_approved, take_sig
        sig, asr = heard.get(cur["stem"][sid]) or (None, "")
        if not recorded(sid) or is_approved(work_dir, wav(sid), approvals):
            return []
        now, text = take_sig(wav(sid)), (card(sid) or {}).get("text", "")
        out = (wordcheck.open_words(text, asr, wordcheck.cleared(checks, cur["stem"][sid], sig))
               if sig and now == sig else [])
        return qamarks.merge(out, qamarks.open_marks(marks, sid, now), text)

    def reread_from(sid, sig, cut):
        """The first card word a flub pickup at `cut` reads again, or None without word times."""
        ws = words_state.get(cur["stem"][sid])
        if not ws or ws["sig"] != sig:
            return None
        text = (card(sid) or {}).get("text", "")
        try:
            char = flub.transcript_chars(text, ws["words"], [{"t": cut}])[0]["char"]
        except Exception as e:                       # a bad match must not cost the pickup
            print(f"FLUB: word match failed for card {sid + 1}: {e!r}", flush=True)
            return None
        return len(re.findall(r"\S+", text[:char]))

    def cut_points(sid):
        """/pauses: the cut points of this card's take. Once whisper's word times for this
        take are in, each cut has `char`, the offset in the card text where the words still
        to read begin, and `words` is "transcript". Before that there is no `char` (a guess
        would point him at the wrong words) and `words` says why (see word_times)."""
        cands = flub.pauses(wav(sid))
        text = (card(sid) or {}).get("text", "")
        words, status = word_times(sid)
        if words is not None:
            try:
                return {"candidates": flub.transcript_chars(text, words, cands), "words": status}
            except Exception as e:                   # a bad match must not cost the cut
                print(f"FLUB: word match failed for card {sid + 1}: {e!r}", flush=True)
                return {"candidates": cands, "words": "none"}
        return {"candidates": cands, "words": status}

    def take_list(sid):
        st = cur["stem"][sid]
        out = []
        if recorded(sid):
            out.append({"take": 0, "label": "current", "mtime": wav(sid).stat().st_mtime})
        for f in sorted(vdir.glob(f"{st}.take*.wav")):
            m = re.search(r"\.take(\d+)\.wav$", f.name)
            if m:
                # a raw pickup is only part of the card: listen, never promote
                pick = (scriptguard.read_meta(vdir, f.stem) or {}).get("source") == "booth-pickup"
                out.append({"take": int(m.group(1)), "pickup": pick,
                            "label": f"{'pickup' if pick else 'take'} {m.group(1)}",
                            "mtime": f.stat().st_mtime})
        return out

    def promote_take(sid, n):
        """Make an archived take the primary clip (current becomes a new archive)."""
        st = cur["stem"][sid]
        src = vdir / f"{st}.take{n}.wav"
        if not src.exists():
            return False
        with lock:
            archive_take(sid)               # current -> next take number
            src.rename(wav(sid))
            # restore that take's own text stamp; if it has none (recorded before
            # stamping existed) drop the stamp rather than inherit a wrong one —
            # the guard then falls back to its other evidence for this segment.
            if not scriptguard.move_meta(vdir, f"{st}.take{n}", st):
                scriptguard.drop_meta(vdir, st)
        qc_cache.pop(st, None)
        drift_state.pop(st, None)
        qc_for(sid)
        drift_enqueue(sid)
        return True

    def wrap_report():
        from .media.adlib import is_approved
        segs = refresh()
        cards = []
        total_audio = total_takes = 0
        qc_warn = drift_flag = 0
        for s in segs:
            sid = s["id"]; st = cur["stem"][sid]
            q = qc_for(sid) if recorded(sid) else None
            dr = drift_state.get(st)
            t = takes(sid)
            total_takes += t
            if q:
                total_audio += q.get("dur_s") or 0
                if q["level"] != "good":
                    qc_warn += 1
            if dr and dr.get("status") == "done" and dr.get("drift", 0) >= 0.15:
                drift_flag += 1
            # Backfill a text stamp for takes this session inherited (resumed booth,
            # or recorded before stamping existed) whose ASR drift says the audio
            # DOES say the current card text. Evidence-based, so it can only ever
            # confirm — a drifted or unchecked take stays unstamped and the render
            # guard falls back to its other sources (scriptguard.py).
            if (recorded(sid) and not scriptguard.read_meta(vdir, st)
                    and dr and dr.get("status") == "done" and dr.get("drift", 1.0) < 0.15):
                scriptguard.stamp(vdir, st, s["text"], seg_id=sid, slide=s["slide"],
                                  source="booth-drift-backfill")
            cards.append({"id": sid, "slide": s["slide"], "recorded": recorded(sid),
                          "takes": t, "edited": sid in edited,
                          "edits": [e for e in edit_log if e["id"] == sid],
                          "qc": q, "drift": (dr or {}).get("drift"),
                          "drift_status": (dr or {}).get("status"),
                          "needs": needs(sid),
                          "approved": recorded(sid) and is_approved(work_dir, wav(sid))})
        rec_n = sum(1 for c in cards if c["recorded"])
        rep = {"cards": cards, "recorded": rec_n, "total_cards": len(cards),
               "total_takes": total_takes, "retakes": max(0, total_takes - rec_n),
               "audio_s": round(total_audio, 1), "qc_flags": qc_warn,
               "drift_flags": drift_flag, "edited_cards": len(edited),
               "session_s": round(time.time() - state["t0"], 1),
               "roomtone": roomtone or None}
        (work_dir / "booth_session.json").write_text(json.dumps(rep, indent=2))
        # Adlib-stage retirement (2026-07-03): emit the same artifact media/adlib.run
        # produces, straight from the in-session drift results — no second whisper
        # pass needed after recording. Results survive a relaunch (restore_drift), so a
        # quick Finish keeps every untouched card's verdict. Cards whose drift check didn't
        # complete are "unchecked"; the studio render checks those first, through the queue
        # (phase1_render, `explainer2 adlib --unchecked`).
        if drift_enabled:
            from .media.adlib import MODEL, classify, is_approved, load_approvals
            apv = load_approvals(work_dir)
            rows, worst = [], 0.0
            for s in segs:
                sid = s["id"]; st = cur["stem"][sid]
                if not recorded(sid):
                    rows.append({"id": sid, "status": "not_recorded"}); continue
                dr = drift_state.get(st) or {}
                if dr.get("status") != "done":
                    rows.append({"id": sid, "status": "unchecked"}); continue
                d = dr.get("drift", 0.0); worst = max(worst, d)
                status = ("approved" if is_approved(work_dir, wav(sid), apv)
                          else classify(d, s["text"], dr.get("asr_text", "")))
                rows.append({"id": sid, "status": status, "drift": d,
                             "script_text": s["text"], "asr_text": dr.get("asr_text", "")})
            (work_dir / "adlib_report.json").write_text(json.dumps(
                {"model": MODEL, "segments": rows, "worst_drift": worst,
                 "rerecord": [r["id"] for r in rows if r.get("status") == "rerecord"],
                 "unchecked": [r["id"] for r in rows if r.get("status") == "unchecked"],
                 "applied": [], "source": "booth"}, indent=2))
        return rep

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def _send(self, code, body, ctype="application/json"):
            data = body if isinstance(body, (bytes, bytearray)) else str(body).encode()
            try:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except (ConnectionResetError, BrokenPipeError):
                pass  # browser aborted a clip playback request — routine, not an error

        def _q(self, key, default="-1"):
            return parse_qs(urlparse(self.path).query).get(key, [default])[0]

        def do_GET(self):
            p = urlparse(self.path)
            if p.path == "/":
                self._send(200, html, "text/html; charset=utf-8")
            elif p.path == "/segments":
                segs = refresh()   # HOT RELOAD: always reflect what's on disk right now
                from .media.adlib import is_approved, load_approvals
                req, apv, checks = _request(), load_approvals(work_dir), wordcheck.load(work_dir)
                marks = qamarks.load(work_dir)
                out = []
                for s in segs:
                    st = cur["stem"][s["id"]]
                    out.append({**s, "recorded": recorded(s["id"]), "takes": takes(s["id"]),
                                "edited": s["id"] in edited,
                                "qc": qc_cache.get(st, (None, None))[1] if recorded(s["id"]) else None,
                                "drift": drift_state.get(st),
                                "needs": needs(s["id"], req, marks),
                                "flags": questioned(s["id"], checks, apv, marks),
                                "approved": recorded(s["id"]) and is_approved(work_dir, wav(s["id"]), apv)})
                self._send(200, json.dumps(out))
            elif p.path == "/mic":
                self._send(200, json.dumps({"label": boothinfo.load_mic("video")}))
            elif p.path == "/session":
                self._send(200, json.dumps({
                    "roomtone": roomtone or None,
                    "drift_enabled": drift_enabled,
                    "render_active": _render_active()}))
            elif p.path == "/clip":
                sid = int(self._q("seg"))
                f = wav(sid) if sid in cur["stem"] else None
                self._send(200, f.read_bytes(), "audio/wav") if (f and f.exists()) else self._send(404, b"")
            elif p.path == "/pauses":          # flub: where this card's take can be cut
                sid = int(self._q("seg"))
                if sid not in cur["stem"] or not recorded(sid):
                    return self._send(404, b"{}")
                try:
                    self._send(200, json.dumps(cut_points(sid)))
                except Exception as e:
                    print(f"FLUB: no pauses for card {sid + 1}: {e!r}", flush=True)
                    self._send(500, b"{}")
            elif p.path == "/locate":          # sentence fix: where these card words are in the take
                sid = int(self._q("seg"))
                if sid not in cur["stem"] or not recorded(sid):
                    return self._send(404, b"{}")
                try:
                    mark = (int(self._q("m0")), int(self._q("m1"))) if self._q("m0", "") else None
                    self._send(200, json.dumps(locate(sid, int(self._q("w0")), int(self._q("w1")), mark)))
                except Exception as e:
                    print(f"SENTENCE: card {sid + 1} not located: {e!r}", flush=True)
                    self._send(500, b"{}")
            elif p.path == "/takes":
                sid = int(self._q("seg"))
                self._send(200, json.dumps(take_list(sid) if sid in cur["stem"] else []))
            elif p.path == "/takefile":
                sid = int(self._q("seg")); n = int(self._q("n", "0"))
                if sid not in cur["stem"]:
                    return self._send(404, b"")
                f = wav(sid) if n == 0 else vdir / f"{cur['stem'][sid]}.take{n}.wav"
                self._send(200, f.read_bytes(), "audio/wav") if f.exists() else self._send(404, b"")
            elif p.path == "/deckslide":
                slide_id = self._q("slide", "")
                dj = proj.dir / "deck.json"
                if not dj.exists():
                    return self._send(404, b"{}")
                try:
                    slides = json.loads(dj.read_text()).get("slides", [])
                    hit = next((s for s in slides if s.get("id") == slide_id), None)
                    self._send(200, json.dumps(hit)) if hit else self._send(404, b"{}")
                except Exception:
                    self._send(404, b"{}")
            else:
                self._send(404, b"{}")

        def _save_pickup(self, sid, webm):
            tmp = webm.with_suffix(".pickup.tmp")
            err = made = prev = None
            q = lambda k: float(self._q(k, "0"))
            fix = bool(self._q("end", ""))      # a sentence in the middle, not the rest of the card
            try:
                r = subprocess.run([FFMPEG, "-hide_banner", "-y", "-i", str(webm), "-ar", "48000",
                                    "-ac", "1", "-f", "wav", str(tmp)], capture_output=True)
                if r.returncode:
                    raise RuntimeError("ffmpeg could not read the pickup")
                from .media.adlib import take_sig
                old = take_sig(wav(sid))
                again = (int(self._q("w0")), int(self._q("w1"))) if fix else (reread_from(sid, old, q("cut")), None)
                made, prev = save_pickup(sid, tmp, lambda base, pickup, out: (
                    flub.splice(base, pickup, q("cut"), q("end"), q("lead"), q("tail"), out) if fix
                    else flub.join(base, pickup, q("cut"), q("len"), out)))
                if fix:
                    wordcheck.carry(work_dir, cur["stem"][sid], old, take_sig(wav(sid)),
                                    *again)
                qamarks.carry(work_dir, sid, old, take_sig(wav(sid)), (card(sid) or {}).get("text", ""), *again)
            except Exception as e:
                err = str(e)[:200]
                print(f"FLUB: card {sid + 1} pickup not joined: {e!r}", flush=True)
            webm.unlink(missing_ok=True)
            tmp.unlink(missing_ok=True)
            qc = None
            if err is None:
                qc = qc_for(sid, force=True)
                drift_enqueue(sid)
            self._send(200 if err is None else 500, json.dumps(
                {"ok": err is None, "seg": sid, "takes": takes(sid), "qc": qc, "error": err,
                 "take": made, "prev": prev}))

        def do_POST(self):
            p = urlparse(self.path)
            if p.path == "/save":
                sid = int(self._q("seg"))
                if sid not in cur["stem"]:
                    return self._send(404, json.dumps({"ok": False}))
                blob = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                webm = vdir / f"{cur['stem'][sid]}.webm"
                webm.write_bytes(blob)
                if self._q("cut", ""):         # flub pickup: join it, don't replace the take
                    return self._save_pickup(sid, webm)
                archive_take(sid)
                r = subprocess.run([FFMPEG, "-hide_banner", "-y", "-i", str(webm),
                                    "-ar", "48000", "-ac", "1", str(wav(sid))], capture_output=True)
                webm.unlink(missing_ok=True)
                ok = r.returncode == 0 and wav(sid).exists()
                q = qc_for(sid, force=True) if ok else None
                if ok:
                    # Stamp the text this take was recorded against, beside the wav.
                    # This is what lets `explainer2 media` prove, at render time, that
                    # the audio still matches script.json (scriptguard.py, 2026-08-10).
                    c = card(sid)
                    scriptguard.stamp(vdir, cur["stem"][sid], (c or {}).get("text", ""),
                                      seg_id=sid, slide=(c or {}).get("slide"),
                                      source="booth")
                    drift_enqueue(sid)
                self._send(200 if ok else 500,
                           json.dumps({"ok": ok, "seg": sid, "takes": takes(sid), "qc": q}))
            elif p.path == "/roomtone":
                blob = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                tmp = vdir / "roomtone.webm"
                tmp.write_bytes(blob)
                out = vdir / "roomtone.wav"
                r = subprocess.run([FFMPEG, "-hide_banner", "-y", "-i", str(tmp),
                                    "-ar", "48000", "-ac", "1", str(out)], capture_output=True)
                tmp.unlink(missing_ok=True)
                if r.returncode == 0 and out.exists():
                    roomtone.clear()
                    roomtone.update(_roomtone_verdict(out))
                    qc_cache.clear()           # takes are judged against the room
                    self._send(200, json.dumps(roomtone))
                else:
                    self._send(500, json.dumps({"level": "unknown"}))
            elif p.path == "/promote":
                try:
                    body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                    ok = promote_take(int(body["seg"]), int(body["take"]))
                except Exception:
                    ok = False
                self._send(200 if ok else 400, json.dumps({"ok": ok}))
            elif p.path == "/approve":
                try:
                    body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                    sid = int(body["seg"])
                    ok = sid in cur["stem"] and approve(sid, bool(body.get("on", True)))
                except Exception:
                    ok = False
                self._send(200 if ok else 400, json.dumps({"ok": ok}))
            elif p.path == "/wordok":          # "Sounds fine" on a yellow word
                try:
                    from .media.adlib import take_sig
                    b = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                    sid = int(b["seg"])
                    wordcheck.clear(work_dir, cur["stem"][sid], take_sig(wav(sid)),
                                    int(b["w0"]), int(b["w1"]), str(b["text"]))
                    qamarks.clear(work_dir, sid, take_sig(wav(sid)), (card(sid) or {}).get("text", ""),
                                  int(b["w0"]), int(b["w1"]))
                    self._send(200, json.dumps({"ok": True}))
                except Exception:
                    self._send(400, json.dumps({"ok": False}))
            elif p.path == "/mic":             # the operator picked a mic: every booth uses it
                try:
                    body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                    boothinfo.save_mic("video", body["label"])
                    self._send(200, json.dumps({"ok": True}))
                except Exception:
                    self._send(400, json.dumps({"ok": False}))
            elif p.path == "/edit":
                try:
                    body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                    ok = apply_edit(int(body["seg"]), str(body.get("text", "")))
                except Exception:
                    ok = False
                self._send(200 if ok else 400, json.dumps({"ok": ok}))
            elif p.path == "/done":
                # Report first, THEN signal done (2026-09-23). This handler runs on a
                # daemon thread and the main thread exits within one poll of
                # state["done"], so a report still being built when done was set died
                # with the process: no booth_session.json, no adlib_report.json, no
                # traceback, and a failed fetch in the page. The 8-15 card daily booths
                # won that race by about a second; every 100-card Product Leadership
                # module lost it, and RESUME.md read the missing report as "none".
                try:
                    rep = wrap_report()
                except Exception as e:     # a broken report must never block Finish
                    rep = None
                    print(f"BOOTH WRAP REPORT FAILED: {e!r}", flush=True)
                self._send(200, json.dumps({"ok": True, "report": rep}))
                state["done"] = True
            else:
                self._send(404, b"{}")

    # Preflight: /save and /roomtone transcode with ffmpeg and /probe uses ffprobe. If either
    # is missing, a take is captured but can never be finalized and the browser only sees a late
    # "Save FAILED". Fail loudly HERE, before the port binds and the mic is ever armed, so a bad
    # environment can never cost a recorded take. See routine_changes 2026-07-16.
    missing = [n for n, p in (("ffmpeg", FFMPEG), ("ffprobe", FFPROBE)) if shutil.which(p) is None]
    if missing:
        raise RuntimeError(
            f"recorder cannot start: required tool(s) not found: {', '.join(missing)}. "
            f"Install with 'brew install ffmpeg', or ensure /opt/homebrew/bin is on the booth's "
            f"PATH. Refusing to open the booth so a take is never lost to a failed save.")

    # FIXED port so the origin (host:port) is stable across segments — Chrome scopes the mic
    # permission to the exact origin, so a random port re-prompts every tab. Override with
    # EXPLAINER_RECORDER_PORT, but keep it fixed so the grant persists.
    port = int(os.environ.get("EXPLAINER_RECORDER_PORT", "8765"))
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", port), H)   # threaded: /clip, /segments don't queue behind a /save's ffmpeg call
    except OSError as e:
        raise RuntimeError(f"recorder port {port} is unavailable ({e}). A previous recorder may "
                           f"still be open — close that tab/process, or set EXPLAINER_RECORDER_PORT "
                           f"to another FIXED free port (keep it fixed so the mic grant persists).") from e
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(f"RECORDER READY → {url}\nRecord each segment in the browser, then click 'Finish & render'.", flush=True)

    # --- exit trap (2026-09-02) ------------------------------------------------
    # A booth that died used to leave NO trace anywhere: the watcher logged the
    # relaunch, nothing logged the death. Diagnosing one on 2026-09-02 (FWF daily,
    # booth gone between two 5-minute polls) meant reading four log sources and
    # still ended unexplained, because the process wrote nothing on its way out —
    # no traceback, despite stdout and stderr both landing in the booth log. So
    # stamp the exit here instead of inferring it later.
    #
    # SIGKILL cannot be trapped and never will be. The watcher's per-poll
    # heartbeat covers that case by recording when the booth was last seen alive,
    # which bounds the death to one poll instead of five minutes of guessing.
    _exit_state = {"logged": False}

    def _stamp_exit(reason, code=None):
        if _exit_state["logged"]:
            return
        _exit_state["logged"] = True
        when = time.strftime("%Y-%m-%d %H:%M:%S")
        try:
            print(f"BOOTH EXIT {when} reason={reason} code={code} pid={os.getpid()} "
                  f"port={port} project={proj.dir}", flush=True)
        except Exception:
            pass
        try:    # durable per-project copy: the booth log is shared and rotates
            (work_dir / "booth_exit.json").write_text(json.dumps(
                {"reason": reason, "code": code, "at": when, "pid": os.getpid(),
                 "port": port, "project": str(proj.dir)}))
        except Exception:
            pass

    def _on_signal(signum, _frame):
        _stamp_exit(f"signal:{signal.Signals(signum).name}", 128 + signum)
        signal.signal(signum, signal.SIG_DFL)
        os.kill(os.getpid(), signum)      # die of the signal we were actually sent

    # SIGINT is deliberately NOT trapped. The wait loop below already catches
    # KeyboardInterrupt and finishes the session normally (writing record_done.json
    # with whatever was recorded); a handler here would silently change that.
    for _sig in (signal.SIGTERM, signal.SIGHUP):
        try:
            signal.signal(_sig, _on_signal)
        except (ValueError, OSError):
            pass                          # not the main thread, or unsupported
    atexit.register(lambda: _stamp_exit("exit"))

    if open_browser:
        from .boothwindow import open_booth_tab   # the booth's own Chrome window
        open_booth_tab(url)
    try:
        while not state["done"]:
            time.sleep(0.3)
    except KeyboardInterrupt:
        pass
    srv.shutdown()
    srv.server_close()   # release the fixed port promptly so the next segment can rebind it
    drift_q.put(None)    # stop the drift worker
    seg_list = refresh()
    rec = [s["id"] for s in seg_list if recorded(s["id"])]
    miss = [s["id"] for s in seg_list if not recorded(s["id"])]
    result = {"recorded": rec, "missing": miss, "segments": len(seg_list)}
    # script_digest: a hash of every card's spoken text as it read at Finish. The
    # render guard compares it to the script on disk, so an edit landing between
    # Finish and the watcher's render is caught even for cards it has no per-take
    # stamp for — and a no-op touch of script.json is provably a no-op (scriptguard.py).
    # Main script cards only — the shorts hook/outro cards live in shorts/plan.json
    # and are not part of what `media` narrates, so they must not enter the digest.
    done_marker.write_text(json.dumps(
        {**result, "done": True,
         "script_digest": scriptguard.script_digest(
             [s for s in seg_list if not s.get("plan_slug")])}))
    print("RECORD DONE:", json.dumps(result))
    _announce_finish(proj, work_dir, result)   # notification + deep link; never fails Finish
    _stamp_exit("finished")   # distinguishes a clean Finish from a death in the log
    return result
