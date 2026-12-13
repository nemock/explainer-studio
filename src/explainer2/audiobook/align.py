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
    from ..flub import _norm
    toks = [[m for m in re.finditer(r"\S+", p["text"])] for p in passages]
    heard = [(x, (a + b) / 2) for w, a, b in words for x in _norm(w)]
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
    """{passage_id: timeline seconds or None}, matching each passage's opening words in order."""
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
        threading.Thread(target=self._run, daemon=True).start()

    def want(self, sid, segs, first=False):
        """Queue takes to transcribe. first=True puts them at the front: the take just
        stopped is the one a flub needs words for."""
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

    def readto(self, sid, ts):
        """Read positions for cut times ts, and whether they can be trusted yet."""
        r = self.result(sid)
        status = "deferred" if self.deferred and r["pending"] else "pending" if r["pending"] else "transcript"
        pos = read_positions(self.book.section(sid)["passages"], r["words"], r["starts"], ts) if status == "transcript" else []
        return {"words": status, "pos": pos}
