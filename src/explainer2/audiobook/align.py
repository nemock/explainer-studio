"""Where each passage starts in a section's recording, from an on-device transcript.

Every take (segment) is transcribed once, with word times, and cached next to it as
<seg>.words.json. A closed segment never changes on disk (edits only move its in/out
points in the edit list), so the cache stays valid; the words are mapped onto the
timeline through the current edit list each time they are asked for.

Passage starts are found by matching the first few words of each passage, in order,
against the timeline's words. A passage that was not read (or not recognised) gets None.

mlx_whisper runs in the video booth's kept-loaded child process (recorder._Whisper over
whisper_worker.py) with a hard timeout: on the Metal GPU it holds the GIL, and a hung
transcription must never freeze the booth. Kept loaded, a take's words arrive in seconds
instead of paying ~25-40 s to load the model each time, so a flub can show where to pick up.
It waits while a render holds the render lock and hands its memory back after 15 idle minutes.
"""
import atexit
import difflib
import json
import os
import re
import threading
import time
from pathlib import Path

ASR_TIMEOUT_S = 600
IDLE_S = 900                 # hand whisper's memory back after this long with nothing to do
_W = None


def _whisper():
    global _W
    if _W is None:
        from ..recorder import _Whisper
        _W = _Whisper()
        atexit.register(_W.stop)
    return _W


def _render_active():
    from ..recorder import _render_active as active
    return active()


def _model():
    from ..media.adlib import MODEL      # the model the video booth's drift check uses
    return MODEL


def transcribe_words(wav: Path, timeout=ASR_TIMEOUT_S):
    out = _whisper().ask({"wav": str(wav), "model": _model()}, timeout)
    return [[w.strip(), round(a, 3), round(b, 3)] for w, a, b in out.get("words") or []]


def read_positions(passages, words, starts, ts):
    """Where the reader is in the script at each cut time t: [{"t", "p", "w"}], p = passage
    index and w = how many of its words (whitespace tokens) were read before the cut.
    Same rule as the video booth (flub.transcript_chars): only the words heard before the
    cut are matched, words he added are ignored, and one-word matches don't count. To stay
    quick on a long section, it matches the last 150 words heard against the passages
    around the one the cut is in. p is None when nothing matches."""
    from ..flub import _norm, heard_words
    toks = [[m for m in re.finditer(r"\S+", p["text"])] for p in passages]
    heard = heard_words(words)
    out = []
    for t in ts:
        k = max([i for i, p in enumerate(passages) if (1e9 if starts.get(p["id"]) is None else starts[p["id"]]) <= t + 0.05] or [0])
        lo, hi = max(0, k - 3), min(len(passages), k + 2)
        script = [(x, pi, ti) for pi in range(lo, hi) for ti, m in enumerate(toks[pi]) for x in _norm(m.group())]
        said = [x for x, mid in heard if mid <= t][-150:]
        sm = difflib.SequenceMatcher(None, [s[0] for s in script], said, autojunk=False)
        hit = [blk.a + blk.size - 1 for blk in sm.get_matching_blocks() if blk.size >= 2]
        if hit:
            _, pi, ti = script[max(hit)]
            out.append({"t": t, "p": pi, "w": ti + 1})
        else:
            out.append({"t": t, "p": None, "w": 0})
    return out


def heard_timed(words):
    """whisper's [[word, start, end], ...] -> [(normalized piece, start, end), ...], joining
    pieces like ",000" to the word before, as flub.heard_words does."""
    from ..flub import _norm
    joined = []
    for w, a, b in words:
        if joined and w and not w[0].isspace() and not w[0].isalnum():
            joined[-1] = [joined[-1][0] + w, joined[-1][1], b]
        else:
            joined.append([w, a, b])
    return [(x, a, b) for w, a, b in joined for x in _norm(w)]


def script_tokens(passages, lo, hi):
    """[(normalized piece, passage index, token index)] for passages lo..hi-1. Token
    indices count whitespace tokens of the passage text, as the booth page numbers them."""
    from ..flub import _norm
    return [(x, pi, ti) for pi in range(lo, hi)
            for ti, m in enumerate(re.finditer(r"\S+", passages[pi]["text"])) for x in _norm(m.group())]


def locate_span(passages, words, starts, p, w0, w1, end=None):
    """Where script tokens w0..w1 of passage p are in the recording, from the transcript.
    Returns {"t0", "t1", "prev_end", "next_start"} in timeline seconds, or None.

    Words whisper heard wrongly (a flagged word usually is one) still locate: the span is
    held by the nearest matched words on either side, up to 4 words away. Matches of a
    single word don't count, so a common word can't pull the span somewhere else."""
    if not (0 <= p < len(passages)):
        return None
    lo, hi = max(0, p - 1), min(len(passages), p + 2)
    script = script_tokens(passages, lo, hi)
    ta = starts.get(passages[lo]["id"])
    tb = starts.get(passages[hi]["id"]) if hi < len(passages) else None
    heard = [h for h in heard_timed(words)
             if (ta is None or h[2] >= ta - 5) and (tb is None or h[1] <= tb + 5)]
    if not heard or not script:
        return None
    sm = difflib.SequenceMatcher(None, [s[0] for s in script], [h[0] for h in heard], autojunk=False)
    m = {}
    for blk in sm.get_matching_blocks():
        if blk.size >= 2:
            for k in range(blk.size):
                m[blk.a + k] = blk.b + k
    tgt = [i for i, s in enumerate(script) if s[1] == p and w0 <= s[2] <= w1]
    if not tgt:
        return None
    first, last = tgt[0], tgt[-1]
    if first in m:
        hs, t0 = m[first], heard[m[first]][1]
    else:
        k = next((k for k in range(first - 1, first - 5, -1) if k in m), None)
        if k is None:
            return None
        hs, t0 = m[k] + 1, heard[m[k]][2]           # just after the last word heard right
    if last in m:
        he, t1 = m[last], heard[m[last]][2]
    else:
        k = next((k for k in range(last + 1, last + 5) if k in m), None)
        if k is None:
            if last == len(script) - 1 or not any(k in m for k in range(last + 1, len(script))):
                he = len(heard) - 1 if hs <= len(heard) - 1 else hs
                t1 = heard[he][2] if he < len(heard) else (end or t0)
            else:
                return None
        else:
            he, t1 = m[k] - 1, heard[m[k]][1]       # just before the next word heard right
    if t1 <= t0:
        return None
    return {"t0": round(t0, 3), "t1": round(t1, 3),
            "prev_end": round(heard[hs - 1][2], 3) if hs - 1 >= 0 else None,
            "next_start": round(heard[he + 1][1], 3) if 0 <= he + 1 < len(heard) else None}


def norm(w):
    return re.sub(r"[^a-z0-9]", "", w.lower().replace("’", "'"))


def cache_path(book, sid, seg):
    return book.sdir(sid) / f"{seg}.words.json"


def timeline_words(book, sid):
    """[[word, t0, t1], ...] on the section timeline, from the cached takes.
    Returns (words, missing_segments)."""
    out, missing = [], []
    for e in book.entries(sid):
        cp = cache_path(book, sid, e["seg"])
        if not cp.exists():
            missing.append(e["seg"])
            continue
        a, b = e.get("in", 0.0), e["end_in_seg"]
        for w, t0, t1 in json.loads(cp.read_text()):
            mid = (t0 + t1) / 2
            if a <= mid <= b:
                out.append([w, round(e["start"] + max(0.0, t0 - a), 3), round(e["start"] + min(b, t1) - a, 3)])
    return out, missing


def passage_starts(passages, words, look=600):
    """{passage_id: timeline seconds or None}, matching each passage's opening words in order.
    A passage whose opening was not read word for word gets a second, looser look."""
    toks = [norm(w[0]) for w in words]
    starts, cur = {}, 0
    for p in passages:
        pw = [t for t in (norm(x) for x in p["text"].split()) if t][:5]
        if not pw:
            starts[p["id"]] = None
            continue
        need = min(3, len(pw))
        best, best_k = 0, None
        for k in range(cur, min(len(toks), cur + look)):
            sc = sum(1 for i, t in enumerate(pw[:4]) if k + i < len(toks)
                     and (toks[k + i] == t or (len(t) > 4 and toks[k + i][:4] == t[:4])))
            if sc > best:
                best, best_k = sc, k
                if sc == len(pw[:4]):
                    break
        if best_k is not None and best >= need:
            starts[p["id"]] = words[best_k][1]
            cur = best_k + 1
        else:
            starts[p["id"]] = None
    return _reworded_starts(passages, words, starts)


def _reworded_starts(passages, words, starts, opening=10, need=4):
    """Fill in passages that were read with a word added, dropped or changed near the start:
    "You don't need to build a real company" for "You don't build a real company"
    (2027-01-01, the booth said that passage was not recorded). At least `need` of the first
    `opening` words must be heard, in runs of two or more and close together, between the
    passages found on either side. Anything less stays None: not read yet."""
    if all(t is not None for t in starts.values()):
        return starts
    heard = heard_timed(words)
    for i, p in enumerate(passages):
        if starts[p["id"]] is not None:
            continue
        lo = max((starts[q["id"]] for q in passages[:i] if starts[q["id"]] is not None), default=-1)
        hi = min((starts[q["id"]] for q in passages[i + 1:] if starts[q["id"]] is not None), default=1e9)
        said = [h for h in heard if lo < h[1] < hi]
        # with the passage before it, so that one's words are not taken for this one's
        script = script_tokens(passages, max(0, i - 1), i + 1)
        first = next((k for k, x in enumerate(script) if x[1] == i), None)
        if first is None or not said:
            continue
        sm = difflib.SequenceMatcher(None, [x[0] for x in script], [h[0] for h in said], autojunk=False)
        at = {b.a + k: b.b + k for b in sm.get_matching_blocks() if b.size >= 2 for k in range(b.size)}
        hit = [k for k in range(first, min(len(script), first + opening)) if k in at]
        if len(hit) < min(need, len(script) - first) or at[hit[-1]] - at[hit[0]] > opening + 5:
            continue
        # the very first words misread: step back over them, not into the passage before
        j, used = at[hit[0]], set(at.values())
        for _ in range(hit[0] - first):
            if j == 0 or j - 1 in used:
                break
            j -= 1
        starts[p["id"]] = said[j][1]
    return starts


class Aligner:
    """One background worker that transcribes closed takes, one at a time."""

    def __init__(self, book):
        self.book = book
        self.open = set()            # (sid, seg) still being recorded
        self.queue = []
        self.failed = {}
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.deferred = False
        # the video booth's switch: no whisper in this booth (tests that need no words)
        self.off = os.environ.get("EXPLAINER_BOOTH_NO_DRIFT", "") == "1"
        if not self.off:
            threading.Thread(target=self._run, daemon=True).start()

    def want(self, sid, segs, first=False):
        """Queue takes to transcribe. first=True puts them at the front: the take just
        stopped is the one a flub needs words for."""
        if self.off:
            return
        with self.lock:
            for s in segs:
                job = (sid, s)
                if job in self.open or job in self.failed:
                    continue
                if first and job in self.queue:
                    self.queue.remove(job)
                if job not in self.queue:
                    self.queue.insert(0, job) if first else self.queue.append(job)
        self.wake.set()

    def pending(self, sid):
        with self.lock:
            return sum(1 for q in self.queue if q[0] == sid)

    def _run(self):
        warmed, idle = False, time.time()
        while True:
            self.wake.wait(5)
            self.wake.clear()
            if _render_active():
                self.deferred = True
                _whisper().stop()             # never compete with an encode for memory
                continue
            self.deferred = False
            if not warmed and not self.open:
                try:                          # load the model before the first take needs it
                    _whisper().ask({"warm": _model()}, ASR_TIMEOUT_S)
                except Exception as e:        # noqa: BLE001
                    print(f"[align] warm failed: {e}", flush=True)
                warmed = True
            if _whisper().up and not self.queue and time.time() - idle > IDLE_S:
                _whisper().stop()
                warmed = False                # the next take loads it again
            while True:
                with self.lock:
                    # never compete with a take being recorded: wait until the mic is idle
                    job = None if self.open else next((q for q in self.queue if q not in self.open), None)
                if job is None:
                    break
                idle = time.time()
                sid, seg = job
                wav = self.book.sdir(sid) / f"{seg}.wav"
                try:
                    if wav.exists() and not cache_path(self.book, sid, seg).exists():
                        words = transcribe_words(wav)
                        cache_path(self.book, sid, seg).write_text(json.dumps(words))
                except Exception as e:      # noqa: BLE001 - logged, never fatal to the booth
                    self.failed[job] = str(e)[:200]
                    print(f"[align] {sid}/{seg} failed: {e}", flush=True)
                with self.lock:
                    if job in self.queue:
                        self.queue.remove(job)
                time.sleep(0.2)

    def result(self, sid):
        words, missing = timeline_words(self.book, sid)
        if missing:
            self.want(sid, missing)
        starts = passage_starts(self.book.section(sid)["passages"], words)
        return {"starts": starts, "words": words, "pending": self.pending(sid), "deferred": self.deferred}

    def locate(self, sid, p, w0, w1):
        """Script words w0..w1 of passage p in the recording, plus the cuts that replace
        them: {"status": "ok"|"pending"|"notfound", t0, t1, a, b, lead, tail}."""
        r = self.result(sid)
        dur = self.book.duration(sid)
        loc = locate_span(self.book.section(sid)["passages"], r["words"], r["starts"], p, w0, w1, dur)
        if not loc or loc["t0"] >= dur:
            return {"status": "pending" if r["pending"] else "notfound"}
        return {"status": "ok", **loc, **self.book.replace_cuts(sid, loc["t0"], loc["t1"],
                                                              loc["prev_end"], loc["next_start"])}

    def readto(self, sid, ts):
        """Read positions for cut times ts, and whether they can be trusted yet."""
        r = self.result(sid)
        status = "deferred" if self.deferred and r["pending"] else "pending" if r["pending"] else "transcript"
        pos = read_positions(self.book.section(sid)["passages"], r["words"], r["starts"], ts) if status == "transcript" else []
        return {"words": status, "pos": pos}
