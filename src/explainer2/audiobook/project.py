"""Audiobook project on disk: the script, per-section raw segments, and the edit list.

Layout (one project = one book):
  book.json                  title/author/narrator + "script": "script.json"
  script.json                sections[] -> passages[] with stable ids (CH03-014)
  chapters/<SECTION>/
    seg_0001.wav ...         raw 16-bit mono PCM, one per recording run, NEVER edited
    edl.json                 [{"seg","in","out"}] -> which spans make the section
    edl_history.jsonl        every previous edl, for undo
    state.json               state, current passage, pending punch, text stamp
  roomtone.wav               latest room-tone check

Crash safety: a segment's WAV header is rewritten after every appended chunk, so the
file on disk is always a valid WAV of everything received so far. The segment enters
edl.json the moment it starts, so a browser or server death mid-read keeps the audio.
"""
import hashlib
import json
import os
import shutil
import struct
import time
from pathlib import Path

import numpy as np
import soundfile as sf

SR = 48000
LEAD_S = 0.4              # kept before the first word of a take that is not a punch-in
TAIL_S = 0.5              # kept after the last word of every take
HEADER = 44
MAX_JOIN_PAUSE = 1.5       # longest pause a punch-in keeps; longer is hunting for your place
FADE_S = 0.008            # fade at each join; joins sit inside pauses, so this is inaudible
REPLACE_TTL = 120.0       # a sentence replacement must start recording this soon after it is set up
STATES = ("not_started", "recording", "recorded", "reviewed", "approved", "mastered")


# ---------------------------------------------------------------- wav helpers

def _wav_header(sr, nbytes):
    return (b"RIFF" + struct.pack("<I", 36 + nbytes) + b"WAVE"
            + b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, sr, sr * 2, 2, 16)
            + b"data" + struct.pack("<I", nbytes))


def fix_header(path):
    """Make the RIFF and data sizes match the bytes actually on disk."""
    size = os.path.getsize(path)
    nbytes = max(0, size - HEADER)
    nbytes -= nbytes % 2
    with open(path, "r+b") as f:
        f.seek(4); f.write(struct.pack("<I", 36 + nbytes))
        f.seek(40); f.write(struct.pack("<I", nbytes))


def wav_bytes(samples, sr=SR):
    """float32 [-1,1] -> 16-bit WAV bytes (for playback over HTTP)."""
    pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()
    return _wav_header(sr, len(pcm)) + pcm


def seg_seconds(path):
    return max(0, os.path.getsize(path) - HEADER) / 2 / SR


def _db(x):
    rms = float(np.sqrt(np.mean(np.square(x, dtype=np.float64)))) if len(x) else 0.0
    return 20 * np.log10(rms) if rms > 1e-9 else -120.0


def frame_db(x, frame_s=0.02):
    n = int(SR * frame_s)
    k = len(x) // n
    if k == 0:
        return np.array([])
    f = x[:k * n].reshape(k, n).astype(np.float64)
    rms = np.sqrt(np.mean(f * f, axis=1))
    return 20 * np.log10(np.maximum(rms, 1e-9))


def hum_filter(x):
    """What mastering will do to the low end anyway: 90 Hz high-pass plus notches at
    60/120/180 Hz. Levels are judged after it, so mains hum and HVAC rumble (most of this
    room's raw noise, measured 2026-12-03) don't count against a take."""
    from scipy.signal import butter, iirnotch, sosfilt, tf2sos
    if len(x) < 64:
        return x
    y = sosfilt(butter(4, 90, "highpass", fs=SR, output="sos"), x)
    for f0 in (60, 120, 180):
        b, a = iirnotch(f0, 30, SR)
        y = sosfilt(tf2sos(b, a), y)
    return y.astype(np.float32)


def text_hash(text):
    return hashlib.sha256(" ".join(text.split()).encode()).hexdigest()


# ---------------------------------------------------------------- project

class Book:
    def __init__(self, root):
        self.root = Path(root).resolve()
        bj = self.root / "book.json"
        if not bj.exists():
            raise FileNotFoundError(f"{bj} not found; run `explainer2 book init` first")
        self.meta = json.loads(bj.read_text())
        self.script = json.loads((self.root / self.meta.get("script", "script.json")).read_text())

    @classmethod
    def init(cls, root, script_src):
        root = Path(root).resolve()
        root.mkdir(parents=True, exist_ok=True)
        (root / "chapters").mkdir(exist_ok=True)
        dst = root / "script.json"
        if dst.exists():
            shutil.copy2(dst, root / f"script.{time.strftime('%Y%m%d-%H%M%S')}.bak.json")
        shutil.copy2(script_src, dst)
        s = json.loads(dst.read_text())
        bj = root / "book.json"
        meta = json.loads(bj.read_text()) if bj.exists() else {}
        meta.update({k: s.get(k) for k in ("title", "subtitle", "author", "narrator")})
        meta.setdefault("script", "script.json")
        meta["script_source"] = str(Path(script_src).resolve())
        bj.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n")
        return cls(root)

    def reload(self):
        self.script = json.loads((self.root / self.meta.get("script", "script.json")).read_text())

    # -- sections
    def sections(self):
        return self.script.get("sections", [])

    def section(self, sid):
        return next((s for s in self.sections() if s["id"] == sid), None)

    def sdir(self, sid):
        if not self.section(sid):
            raise KeyError(sid)
        d = self.root / "chapters" / sid
        d.mkdir(parents=True, exist_ok=True)
        return d

    def section_text(self, sid):
        return "\n\n".join(p["text"] for p in self.section(sid)["passages"])

    # -- state
    def state(self, sid):
        f = self.root / "chapters" / sid / "state.json"
        try:
            return json.loads(f.read_text())
        except (OSError, ValueError):
            return {"state": "not_started"}

    def set_state(self, sid, **kw):
        st = self.state(sid)
        st.update(kw)
        st["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
        _atomic(self.sdir(sid) / "state.json", st)
        return st

    # -- edit list
    def edl(self, sid):
        f = self.root / "chapters" / sid / "edl.json"
        try:
            return json.loads(f.read_text())
        except (OSError, ValueError):
            return []

    def save_edl(self, sid, edl, why, keep_redo=False):
        d = self.sdir(sid)
        prev = self.edl(sid)
        with (d / "edl_history.jsonl").open("a") as fh:
            fh.write(json.dumps({"at": time.time(), "why": why, "edl": prev}) + "\n")
        _atomic(d / "edl.json", edl)
        if not keep_redo:                      # a new edit ends the redo chain
            (d / "edl_redo.jsonl").unlink(missing_ok=True)

    def _pop(self, sid, name):
        h = self.root / "chapters" / sid / name
        lines = h.read_text().splitlines() if h.exists() else []
        if not lines:
            return None
        h.write_text("".join(l + "\n" for l in lines[:-1]))
        return json.loads(lines[-1])

    def start_over(self, sid):
        """Read the section again from the top. The old takes stay on disk and one Undo
        brings them all back."""
        if self.edl(sid):
            self.save_edl(sid, [], "start over from the top")
        first = self.section(sid)["passages"][0]["id"]
        self.set_state(sid, passage=first, qc=None)
        return first

    def redo(self, sid):
        """Put back what the last undo took away."""
        last = self._pop(sid, "edl_redo.jsonl")
        if last is None:
            return False
        self.save_edl(sid, last["edl"], last["why"], keep_redo=True)
        return last["why"]

    def resume_passage(self, sid):
        """The passage the recording now ends in: the one that was current when the last
        kept take stopped (None for an empty section)."""
        edl = self.edl(sid)
        return edl[-1].get("passage") if edl else None

    def undo(self, sid):
        """Restore the edl as it was before the last change. Segments are never deleted,
        so undo can always bring a punched-out span back."""
        h = self.root / "chapters" / sid / "edl_history.jsonl"
        if not h.exists():
            return False
        lines = h.read_text().splitlines()
        if not lines:
            return False
        last = json.loads(lines[-1])
        with (self.sdir(sid) / "edl_redo.jsonl").open("a") as fh:      # undo is redoable
            fh.write(json.dumps({"at": time.time(), "why": last["why"], "edl": self.edl(sid)}) + "\n")
        _atomic(self.sdir(sid) / "edl.json", last["edl"])
        h.write_text("".join(l + "\n" for l in lines[:-1]))
        return last["why"]

    def undo_preview(self, sid):
        """What undo would do, without doing it: (why, seconds of reading it removes)."""
        h = self.root / "chapters" / sid / "edl_history.jsonl"
        lines = h.read_text().splitlines() if h.exists() else []
        if not lines:
            return None, 0.0
        last = json.loads(lines[-1])
        d = self.root / "chapters" / sid
        after = 0.0
        for e in last["edl"]:
            p = d / f"{e['seg']}.wav"
            if p.exists():
                end = seg_seconds(p) if e.get("out") is None else min(e["out"], seg_seconds(p))
                after += max(0.0, end - e.get("in", 0.0))
        return last["why"], max(0.0, self.duration(sid) - after)

    def entries(self, sid):
        """edl entries with their resolved length and timeline start."""
        d = self.root / "chapters" / sid
        out, t = [], 0.0
        for e in self.edl(sid):
            p = d / f"{e['seg']}.wav"
            if not p.exists():
                continue
            end = seg_seconds(p) if e.get("out") is None else min(e["out"], seg_seconds(p))
            ln = max(0.0, end - e.get("in", 0.0))
            out.append({**e, "path": p, "start": t, "len": ln, "end_in_seg": end})
            t += ln
        return out

    def duration(self, sid):
        return round(sum(e["len"] for e in self.entries(sid)), 3)

    # -- recording
    def new_segment(self, sid, sr=SR):
        if sr != SR:
            raise ValueError(f"capture is {sr} Hz; the booth records at {SR} Hz")
        d = self.sdir(sid)
        nums = [int(p.stem.split("_")[1]) for p in d.glob("seg_*.wav")]
        name = f"seg_{(max(nums) + 1 if nums else 1):04d}"
        (d / f"{name}.wav").write_bytes(_wav_header(SR, 0))
        st = self.state(sid)
        rep = st.get("pending_replace") or {}
        if rep and time.time() - rep.get("at", 0) < REPLACE_TTL:
            new = {"seg": name, "in": 0.0, "out": None, "lead": rep["lead"], "tail": rep["tail"],
                   "replaces": [rep["a"], rep["b"]], "recorded": time.strftime("%Y-%m-%d %H:%M:%S")}
            self.save_edl(sid, self._splice(sid, rep["a"], rep["b"], new),
                          f"replace {rep['a']:.2f}-{rep['b']:.2f}s")
            # a fix inside a finished section leaves it finished
            self.set_state(sid, pending_replace=None, pending_punch=None,
                           replacing={"seg": name, "passage": rep.get("passage")},
                           **({} if st.get("state") not in (None, "not_started") else {"state": "recording"}))
            return name
        pend = st.get("pending_punch") or {}
        edl = self.edl(sid)
        edl.append({"seg": name, "in": 0.0, "out": None,
                    **({"lead": pend["lead"]} if pend.get("lead") is not None else {}),
                    "recorded": time.strftime("%Y-%m-%d %H:%M:%S")})
        self.save_edl(sid, edl, f"start {name}")
        self.set_state(sid, state="recording", pending_punch=None, pending_replace=None, replacing=None)
        return name

    # -- replacing a sentence in the middle of a section
    def replace_cuts(self, sid, t0, t1, prev_end=None, next_start=None):
        """Cut points for re-recording the words heard from t0 to t1: a in the pause before
        them, b in the pause after, and how much of each pause the new take keeps (lead and
        tail), so both joins keep the pauses of the original read."""
        dur = self.duration(sid)
        if t0 < 0.4:
            a, gap = max(0.0, t0 - 0.3), 2 * min(t0, 0.3)
        else:
            c = self.cut_before(sid, t0, prev_end)
            a, gap = (c["t"], c["len"]) if c else (max(0.0, t0 - 0.2), 0.3)
        if next_start is None or t1 >= dur - 0.3:
            b, tail = dur, TAIL_S
        else:
            c = self.cut_after(sid, t1, next_start)
            b, gap2 = (c["t"], c["len"]) if c else ((t1 + next_start) / 2, max(0.1, next_start - t1))
            tail = max(0.15, gap2 / 2)
        return {"a": round(a, 3), "b": round(b, 3), "lead": round(max(0.15, gap / 2), 3), "tail": round(tail, 3)}

    # Whisper's word times are rough: a take's first word often reads 0.0 when the voice
    # starts half a second later, and word ends land before a word's tail. So a cut is never
    # taken from word times alone: it goes in the measured pause that touches the gap
    # between the two words. The pauses are asked for from well past the word, because a
    # pause still going at the time asked about is left out of pauses() (that is where a
    # flub happened); asking from just past a word that whisper timed early dropped the
    # right pause and took the one a sentence earlier (CH02-012, 2027-01-01).
    def cut_before(self, sid, t, prev_end=None):
        """A cut in the pause just before the word heard at t: {"t", "len", "kind"} or None.
        prev_end is where the word before it ended, when known; the pause must reach past it."""
        lo = (prev_end - 0.2) if prev_end is not None else t - 1.2
        ok = [c for c in self.pauses(sid, t + 2.5, window=40) if c["start"] <= t + 0.35 and c["end"] >= lo]
        if ok:
            # the pause nearest the word among those starting before whisper's time for it. A
            # pause starting after it is inside the passage: whisper timed the word late and
            # the reader paused after it ("Lucent ... acted", CH02-006), or read on without a
            # pause ("Great guy, smart, ...", CH02-010). Then the gap between the words is used.
            before = [c for c in ok if c["start"] <= t]
            if before:
                c = max(before, key=lambda c: c["start"])
                return {"t": c["t"], "len": c["len"], "kind": c["kind"]}
        if prev_end is not None:
            return self._quietest(sid, min(prev_end, t) - 0.2, max(prev_end, t) + 0.15)
        return None

    def _quietest(self, sid, lo, hi):
        """No pause long enough between two words (the reader ran the sentences together):
        cut at the quietest 60 ms between lo and hi, as measured, not where whisper put the gap."""
        lo = max(0.0, lo)
        x = self.read_range(sid, lo, hi)
        f = frame_db(hum_filter(x))
        if len(f) < 3:
            return {"t": round((lo + hi) / 2, 3), "len": 0.1, "kind": "word gap"}
        sm = np.convolve(f, np.ones(3) / 3, mode="same")
        k = int(np.argmin(sm[1:-1])) + 1
        a = z = k
        while a > 0 and f[a - 1] <= sm[k] + 6:
            a -= 1
        while z < len(f) - 1 and f[z + 1] <= sm[k] + 6:
            z += 1
        return {"t": round(lo + (k + 0.5) * 0.02, 3), "len": round(max(0.1, (z - a + 1) * 0.02), 3), "kind": "word gap"}

    def cut_after(self, sid, t, next_start=None):
        """A cut in the pause just after the word that ends at t (see cut_before)."""
        hi = (next_start + 0.2) if next_start is not None else t + 1.2
        ok = [c for c in self.pauses(sid, (next_start or t) + 2.5, window=40) if c["end"] >= t - 0.35 and c["start"] <= hi]
        if ok:
            after = [c for c in ok if c["end"] >= t]       # mirror of cut_before
            if after:
                c = min(after, key=lambda c: c["start"])
                return {"t": c["t"], "len": c["len"], "kind": c["kind"]}
        if next_start is not None:
            return self._quietest(sid, min(t, next_start) - 0.15, max(t, next_start) + 0.2)
        return None

    def voice_span(self, sid, t0, t1, below=30.0, reach=0.5):
        """Widen t0..t1 (transcript word times) to the sound of the words: out while frames
        stay within `below` dB of the loud speech nearby, up to `reach` s each side. Whisper's
        word end often comes before a word's tail ("frustrated" at INTRO 2:23, 2026-12-30)."""
        w0 = max(0.0, t0 - 3.0)
        a, z = widen(frame_db(hum_filter(self.read_range(sid, w0, t1 + 3.0))), t0 - w0, t1 - w0, below, reach)
        return round(w0 + a, 3), round(w0 + z, 3)

    def begin_replace(self, sid, a, b, lead, tail):
        """The next take replaces the timeline from a to b and keeps everything after b.
        Nothing changes until that take starts, and the take is one Undo."""
        if not (0 <= a < b <= self.duration(sid) + 0.01):
            raise ValueError(f"bad span {a}-{b}")
        self.set_state(sid, pending_replace={"a": a, "b": b, "lead": lead, "tail": tail, "at": time.time(),
                                             "passage": self.state(sid).get("passage")})

    def cancel_replace(self, sid):
        self.set_state(sid, pending_replace=None)

    def _splice(self, sid, a, b, new):
        """The edl with timeline a..b swapped for `new`; segments stay on disk."""
        before, after = [], []
        for e in self.entries(sid):
            s, en, i0 = e["start"], e["start"] + e["len"], e.get("in", 0.0)
            rec = {k: v for k, v in e.items() if k not in ("path", "start", "len", "end_in_seg")}
            if s < a - 1e-6:
                r = dict(rec)
                if en > a:
                    r["out"] = round(i0 + (a - s), 3)
                before.append(r)
            if en > b + 1e-6:
                r = dict(rec)
                if s < b:
                    r["in"] = round(i0 + (b - s), 3)
                after.append(r)
        return before + [new] + after

    def append(self, sid, seg, data):
        p = self.sdir(sid) / f"{seg}.wav"
        if not p.exists():
            raise FileNotFoundError(seg)
        if len(data) % 2:
            data = data[:-1]
        with p.open("ab") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        fix_header(p)
        return seg_seconds(p)

    def stop(self, sid, seg):
        """Close a segment and trim it to the voice, which also drops the thunk of the key
        that started or stopped it (a click is too short to count as voice). After a
        punch the lead-in is sized so the join keeps the original read's pause; otherwise
        the take keeps LEAD_S before the first word and TAIL_S after the last."""
        p = self.sdir(sid) / f"{seg}.wav"
        fix_header(p)
        edl = self.edl(sid)
        e = next((x for x in edl if x["seg"] == seg), None)
        if e is not None:
            x, _ = sf.read(str(p), dtype="float32")
            y = hum_filter(x)
            fl = self.floor_db()
            on, off = speech_onset(y, fl), speech_end(y, fl)
            lead, tail = e.pop("lead", None), e.pop("tail", None)
            st = self.state(sid)
            rep = st.get("replacing") if (st.get("replacing") or {}).get("seg") == seg else None
            if rep and on is None:            # nothing said: the old sentence goes back
                _atomic(self.sdir(sid) / "edl.json", edl)
                self.undo(sid)
                self._pop(sid, "edl_redo.jsonl")
                self.set_state(sid, replacing=None, passage=rep.get("passage") or st.get("passage"))
                return self.duration(sid)
            if not rep:
                e["passage"] = st.get("passage")    # where the reader was at stop
            if on is not None:
                e["in"] = round(max(0.0, on - (lead if lead is not None else LEAD_S)), 3)
            if off is not None and off > (on or 0):
                e["out"] = round(min(len(x) / SR, off + (tail if tail is not None else TAIL_S)), 3)
            _atomic(self.sdir(sid) / "edl.json", edl)
            if rep:          # back to where the reading had got to
                self.set_state(sid, replacing=None, passage=rep.get("passage") or st.get("passage"))
        return self.duration(sid)

    # -- reading the timeline
    def read_range(self, sid, t0, t1):
        t0 = max(0.0, t0)
        parts = []
        ents = self.entries(sid)
        for i, e in enumerate(ents):
            a, b = max(t0, e["start"]), min(t1, e["start"] + e["len"])
            if b <= a:
                continue
            s0 = int(round((e.get("in", 0.0) + a - e["start"]) * SR))
            s1 = int(round((e.get("in", 0.0) + b - e["start"]) * SR))
            x, _ = sf.read(str(e["path"]), start=s0, stop=s1, dtype="float32")
            x = x.copy()
            nf = int(FADE_S * SR)
            if i > 0 and a == e["start"] and len(x) > nf:          # join at its head
                x[:nf] *= np.linspace(0, 1, nf, dtype=np.float32)
            if i < len(ents) - 1 and b == e["start"] + e["len"] and len(x) > nf:   # join at its tail
                x[-nf:] *= np.linspace(1, 0, nf, dtype=np.float32)
            parts.append(x)
        return np.concatenate(parts) if parts else np.zeros(0, np.float32)

    def peaks(self, sid, t0, t1, n=600):
        x = self.read_range(sid, t0, t1)
        if not len(x):
            return []
        k = max(1, len(x) // n)
        m = len(x) // k
        return np.abs(x[:m * k]).reshape(m, k).max(axis=1).round(4).tolist()

    def qc(self, sid, seg=None):
        """Quality of the last take (the last span in the edit list, or the span of `seg`)
        and of the section."""
        ents = self.entries(sid)
        if not ents:
            return {"take": None, "section": None}
        last = next((e for e in ents if e["seg"] == seg), ents[-1])
        fl = self.floor_db()
        rp = self.root / "roomtone.wav"
        room = sf.read(str(rp), dtype="float32")[0][int(0.5 * SR):] if rp.exists() else None
        take = audio_qc(self.read_range(sid, last["start"], last["start"] + last["len"]), fl, room)
        dur = ents[-1]["start"] + ents[-1]["len"]
        sec = audio_qc(self.read_range(sid, 0, dur), fl, room) if len(ents) > 1 else take
        return {"take": take, "section": sec}

    # -- room tone / pauses
    def floor_db(self):
        rt = self.root / "roomtone.json"
        try:
            return json.loads(rt.read_text())["floor_db"]
        except (OSError, ValueError, KeyError):
            return None

    def save_roomtone(self, data):
        p = self.root / "roomtone.wav"
        p.write_bytes(_wav_header(SR, len(data) - len(data) % 2) + data[:len(data) - len(data) % 2])
        x, _ = sf.read(str(p), dtype="float32")
        x = hum_filter(x[int(0.5 * SR):])     # skip the click of arming the mic; judge after hum removal
        fdb = frame_db(x, 0.5)
        floor = float(np.median(fdb)) if len(fdb) else _db(x)
        peak = float(20 * np.log10(max(np.abs(x).max(), 1e-9))) if len(x) else -120.0
        # The room alone can't fail ACX: what counts is how far the voice sits above it,
        # which each take's report judges. Only a genuinely loud room is flagged here.
        if floor < -50:
            level, note = "good", f"Room noted ({floor:.1f} dB). Each take's report says if it passes ACX."
        elif floor < -40:
            level, note = "warn", (f"Loud room ({floor:.1f} dB). Takes may still pass; the take report "
                                   f"will say. If they don't, look for a fan or HVAC.")
        else:
            level, note = "bad", f"Very loud room ({floor:.1f} dB). Find the noise before recording."
        v = {"floor_db": round(floor, 1), "peak_db": round(peak, 1), "level": level, "note": note,
             "at": time.strftime("%Y-%m-%d %H:%M:%S")}
        _atomic(self.root / "roomtone.json", v)
        return v

    def pauses(self, sid, t, window=90.0, min_len=0.25):
        """Pause candidates before timeline time t, nearest first. Each is a cut point inside
        the pause, plus the pause length the join keeps (up to MAX_JOIN_PAUSE). Unlike the
        video booth (0.8 s), a book keeps its paragraph breaks: they are pacing.

        A pause is measured down from the voice, as the video booth's flub does (flub.py):
        frames 18 dB under the loud speech, with clicks under 80 ms not splitting a pause.
        Measuring up from the room-tone check missed most sentence pauses: the room is about
        -69 dB here but the gaps between sentences sit near -50 (breath, reverb). On ACK it
        found 2 pauses in 54 s; voice-relative finds 15 (2026-12-13)."""
        from ..flub import BELOW_VOICE, BLIP, _runs
        t0 = max(0.0, t - window)
        x = self.read_range(sid, t0, t)
        fdb = frame_db(hum_filter(x))
        if not len(fdb):
            return []
        fs = 0.02
        thr = float(np.percentile(fdb, 95)) - BELOW_VOICE
        quiet = fdb < thr
        for a, b in _runs(~quiet):
            if (b - a) * fs <= BLIP:
                quiet[a:b] = True
        out = []
        for a, b in _runs(quiet):
            ln, start = (b - a) * fs, t0 + a * fs
            if ln < min_len or b == len(quiet) or start <= 0.05:
                continue          # too short, still going at t (the flub itself), or the head
            keep = min(ln, MAX_JOIN_PAUSE)
            out.append({"t": round(start + keep / 2, 3), "len": round(keep, 3),
                        "kind": "paragraph" if ln >= 0.7 else "sentence",
                        "start": round(start, 3), "end": round(start + ln, 3)})
        # drop pauses in the last 0.3 s: that is where the flub happened
        out = [c for c in out if c["t"] < t - 0.3]
        return sorted(out, key=lambda c: -c["t"])

    def punch(self, sid, cut, pause_len):
        """Cut the timeline at `cut` (s); everything after it leaves the edl (the
        segments stay on disk). The next segment's lead-in is trimmed so the join keeps
        the original pause length."""
        ents = self.entries(sid)
        edl = []
        for e in ents:
            rec = {k: e[k] for k in ("seg", "in", "out", "recorded") if k in e}
            if e["start"] + e["len"] <= cut:
                edl.append(rec)
            elif e["start"] < cut:
                rec["out"] = round(e.get("in", 0.0) + (cut - e["start"]), 3)
                edl.append(rec)
                break
            else:
                break
        self.save_edl(sid, edl, f"punch at {cut:.2f}s")
        lead = max(0.15, pause_len / 2)       # the half of the pause after the cut
        self.set_state(sid, pending_punch={"cut": cut, "lead": round(lead, 3)})
        return self.duration(sid)


ACX_RMS = -20.0          # middle of ACX's -23..-18 dB RMS window, where mastering will put the voice
ACX_FLOOR = -60.0
PREVIEW_S = 180.0  # seconds of a section the ACX preview masters
NR_DB = 10.0      # room reduction mastering applies (its denoiser allows up to 12 dB)


def acx_preview(x, room=None):
    """What ACX would measure on this take after mastering: hum filter, gentle denoise
    (up to 12 dB, noise profile from the take's own quietest moments, so a stale room-tone
    check can't skew it), gain to -20 dB RMS. Returns the quietest-0.5 s floor in dB.
    A preview of the real mastering chain, used only to judge the take."""
    from scipy.signal import stft, istft
    from scipy.ndimage import uniform_filter1d
    x = x[-int(PREVIEW_S * SR):]                  # long sections: the recent part is enough
    if room is not None and len(room) >= SR:
        # the finished chapter file starts with room tone, and that is where ACX finds the floor
        x = np.concatenate([room[:int(0.75 * SR)], x])
    y = hum_filter(x)
    if len(y) < SR:
        return None
    _, _, X = stft(y, SR, nperseg=2048)
    p = np.abs(X) ** 2
    if room is not None and len(room) >= SR:
        _, _, N = stft(hum_filter(room), SR, nperseg=2048)
        prof = np.mean(np.abs(N) ** 2, axis=1, keepdims=True)
    else:
        e = p.sum(axis=0)
        quiet = p[:, e <= np.percentile(e, 10)]
        prof = quiet.mean(axis=1, keepdims=True) if quiet.shape[1] else p.min(axis=1, keepdims=True)
    g = np.maximum(1 - 1.5 * prof / np.maximum(p, 1e-20), 10 ** (-12 / 20))
    g = uniform_filter1d(g, 5, axis=1)
    _, z = istft(X * g, SR, nperseg=2048)
    z = z[:len(y)]
    rms = float(np.sqrt(np.mean(z ** 2)))
    if rms <= 0:
        return None
    z = z * (10 ** (ACX_RMS / 20) / rms)
    w = SR // 2
    win = [float(np.sqrt(np.mean(z[i:i + w] ** 2))) for i in range(0, len(z) - w, w // 4)]
    return float(20 * np.log10(max(min(win), 1e-9))) if win else None


def audio_qc(x, floor=None, room=None):
    """Take quality in the operator's terms. Speech level is the RMS of the voiced frames;
    'above room' is speech level minus the room floor. Mastering lifts the voice to about
    -20 dB, and the room comes up by the same amount, so the mastered floor estimate is
    floor + (-20 - speech). ACX rejects a floor above -60 dB."""
    if not len(x):
        return None
    x_raw = x
    raw_peak = float(20 * np.log10(max(np.abs(x).max(), 1e-9)))
    clips = int(np.sum(np.abs(x) >= 0.995))
    x = hum_filter(x)
    fdb = frame_db(x, 0.05)
    own_floor = float(np.percentile(fdb, 5)) if len(fdb) else -90.0
    stale = floor is not None and own_floor > floor + 10
    if floor is None:
        floor = float(np.percentile(fdb, 5)) if len(fdb) else -90.0
    voiced = fdb[fdb > max(floor + 15, -55)]
    peak = raw_peak
    out = {"dur": round(len(x) / SR, 2), "peak_db": round(peak, 1), "clips": clips,
           "floor_db": round(floor, 1)}
    if not len(voiced):
        return {**out, "level": "bad", "verdict": "No voice detected", "notes": ["Nothing above the room noise."]}
    speech = float(10 * np.log10(np.mean(10 ** (voiced / 10))))
    snr = speech - floor
    mastered_floor = floor + (ACX_RMS - speech)
    notes, level = [], "good"
    if clips or peak > -1.0:
        level = "bad"; notes.append(f"Clipping ({clips} samples at full scale). Turn the gain down a little.")
    elif peak > -3.0:
        level = "warn"; notes.append(f"Peaks are hot ({peak:.1f} dB). A touch less gain is safer.")
    # Judge against ACX after mastering, not raw numbers: mastering lifts the voice to -20 dB
    # and its noise reduction takes about NR_DB off the room, so the take fails only if
    # the room would still land above -60 dB.
    # The room as heard in this take's own pauses (frames well below the voice); with too
    # little pause to judge (a short, dense take), trust the room-tone check instead.
    pv = acx_preview(x_raw, room)
    if pv is not None:
        after = pv
    else:   # no room tone on file: estimate from the take's own pauses
        gaps = fdb[fdb < speech - 20]
        rf = float(np.median(gaps)) if len(gaps) >= 10 else floor
        after = rf + (ACX_RMS - speech) - NR_DB
    if after > ACX_FLOOR:
        level = "bad"; notes.append(f"After mastering, the room noise would sit at {after:.1f} dB; ACX allows up to "
                                    f"{ACX_FLOOR:.0f}. Check for new noise, or get closer.")
    if stale and after > ACX_FLOOR - 6:
        notes.append("The room sounds louder than at the room-tone check. If you changed the gain, run the check again.")
    if speech < -50:
        level = "warn" if level == "good" else level
        notes.append(f"Voice is very quiet ({speech:.0f} dB). Is the right mic selected?")
    mastered_floor = after
    verdict = {"good": "Solid take", "warn": "Usable, see notes", "bad": "Fix before going on"}[level]
    return {**out, "speech_db": round(speech, 1), "snr_db": round(snr, 1),
            "mastered_floor_db": round(mastered_floor, 1),
            "acx_floor_ok": bool(mastered_floor <= ACX_FLOOR),
            "level": level, "verdict": verdict,
            "notes": notes or [f"Passes ACX after mastering: room at {mastered_floor:.1f} dB (limit {ACX_FLOOR:.0f}), "
                               f"no clipping."]}


def _threshold(fdb, floor):
    """Silence threshold in dBFS: above the measured room floor, below speech."""
    base = floor if floor is not None else float(np.percentile(fdb, 10))
    return min(base + 12, -38.0)


def widen(f, t0, t1, below=30.0, reach=0.5):
    """Book.voice_span on frame levels `f` (20 ms each); times are from the start of `f`."""
    if not len(f):
        return t0, t1
    thr = float(np.percentile(f, 95)) - below
    i0, i1 = min(len(f) - 1, int(t0 / 0.02)), min(len(f) - 1, int(t1 / 0.02))
    n = int(reach / 0.02)
    a = i0
    while a > max(0, i0 - n) and f[a - 1] > thr:
        a -= 1
    z = i1
    while z < min(len(f) - 1, i1 + n) and f[z + 1] > thr:
        z += 1
    return a * 0.02, (z + 1) * 0.02


def speech_end(x, floor=None, hold_s=0.15):
    """End (s) of the last sound lasting at least hold_s; key clicks are shorter."""
    fdb = frame_db(x)
    if not len(fdb):
        return None
    loud = fdb >= _threshold(fdb, floor) + 10
    need = max(1, int(hold_s / 0.02))
    run = 0
    for i in range(len(loud) - 1, -1, -1):
        run = run + 1 if loud[i] else 0
        if run >= need:
            return (i + need) * 0.02
    return None


def speech_onset(x, floor=None, hold_s=0.15):
    fdb = frame_db(x)
    if not len(fdb):
        return None
    loud = fdb >= _threshold(fdb, floor) + 10
    need = max(1, int(hold_s / 0.02))
    run = 0
    for i, v in enumerate(loud):
        run = run + 1 if v else 0
        if run >= need:
            return (i - need + 1) * 0.02
    return None


def _atomic(path, obj):
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False))
    os.replace(tmp, path)
