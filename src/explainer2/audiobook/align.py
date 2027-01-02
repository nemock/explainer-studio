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
STALE_S = 30                 # a take whose file stopped growing this long ago isn't recording
_W = None


def _mtime(p, default):
    try:
        return p.stat().st_mtime
    except OSError:
        return default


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


def locate_span(passages, words, starts, p, w0, w1, end=None, extras=False):
    """Where script tokens w0..w1 of passage p are in the recording, from the transcript.
    Returns {"t0", "t1", "prev_end", "next_start"} in timeline seconds, or None.

    Words whisper heard wrongly (a flagged word usually is one) still locate: the span is
    held by the nearest matched words on either side, up to 4 words away. Matches of a
    single word don't count, so a common word can't pull the span somewhere else.

    extras=True (the audiobook booth's sentence and passage cuts) also takes in words he
    said at either edge that aren't in the script: see _take_extra. The video booth and the
    review flags call it without, and are unchanged."""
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
    # words he said that aren't in the script, right at the sentence's edge: "Even if they
    # don't match" for "If they don't match" (APPX, 2027-01-02). Left out of the cut, the
    # stray word stayed in and the new take was read after it.
    used = set(m.values())
    extra = {}
    if extras and first in m:
        hs, t0, extra["before"] = _take_extra(heard, used, hs, -1, (first - 1) in m or first == 0)
    if extras and last in m:
        he, t1, extra["after"] = _take_extra(heard, used, he, +1, (last + 1) in m or last == len(script) - 1)
    out = {"t0": round(t0, 3), "t1": round(t1, 3),
           "prev_end": round(heard[hs - 1][2], 3) if hs - 1 >= 0 else None,
           "next_start": round(heard[he + 1][1], 3) if 0 <= he + 1 < len(heard) else None}
    for side, (took, left) in ((k, v) for k, v in extra.items() if v):
        if took:
            out[f"extra_{side}"] = took
        if left:
            out[f"left_{side}"] = left
    return out


EXTRA_WORDS, EXTRA_S = 4, 3.0


def _take_extra(heard, used, edge, step, neighbour_ok):
    """Heard words next to the span's edge (index `edge`, going `step`) that match no script
    word. They are taken into the cut when they sit closer to this sentence than to the
    one beside it, and stay when they clearly belong to that one. Returns (new edge index,
    new time, (taken text, left text)). Only when the neighbouring script word was heard
    (`neighbour_ok`), so a misheard script word is never mistaken for an extra one."""
    t = heard[edge][1] if step < 0 else heard[edge][2]
    j = edge + step       # after the loop: the nearest word of the sentence beside it
    run = []
    while 0 <= j < len(heard) and j not in used and len(run) <= EXTRA_WORDS:
        run.append(j)
        j += step
    if not run or not neighbour_ok or len(run) > EXTRA_WORDS:
        return edge, t, None
    far = run[-1]                        # the extra word farthest from this sentence
    span = abs(heard[far][1] - heard[edge][1]) if step < 0 else abs(heard[far][2] - heard[edge][2])
    text = " ".join(heard[k][0] for k in sorted(run))
    if span > EXTRA_S:
        return edge, t, (None, text)
    if step < 0:                         # gap to this sentence vs gap to the one before
        near_gap = heard[edge][1] - heard[run[0]][2]
        other_gap = heard[far][1] - heard[j][2] if j >= 0 else 9.0
    else:
        near_gap = heard[run[0]][1] - heard[edge][2]
        other_gap = heard[j][1] - heard[far][2] if j < len(heard) else 9.0
    # it goes with whichever sentence it is closer to, the same answer from either side;
    # a tie (whisper often runs word times together) goes to the sentence after, since an
    # extra "and" or "so" between sentences is usually how the next one was started
    if other_gap < near_gap or (step > 0 and other_gap == near_gap):
        return edge, t, (None, text)
    return far, (heard[far][1] if step < 0 else heard[far][2]), (text, None)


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
            self._drop_stale()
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

    def _drop_stale(self, quiet=STALE_S):
        """A take whose file hasn't grown for `quiet` seconds isn't being recorded: its page
        went away or lost track of it. Waiting on it blocked every transcript until a
        restart (APPX, 2027-01-01), so stop waiting and transcribe it like a closed take."""
        now = time.time()
        with self.lock:
            stale = [o for o in self.open
                     if now - _mtime(self.book.sdir(o[0]) / f"{o[1]}.wav", now) > quiet]
            for o in stale:
                self.open.discard(o)
        for sid, seg in stale:
            print(f"[align] {sid}/{seg} was never stopped; transcribing it anyway", flush=True)
            self.want(sid, [seg])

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
        loc = locate_span(self.book.section(sid)["passages"], r["words"], r["starts"], p, w0, w1, dur, extras=True)
        if not loc or loc["t0"] >= dur:
            return {"status": "pending" if r["pending"] else "notfound"}
        return {"status": "ok", **loc, **self.book.replace_cuts(sid, loc["t0"], loc["t1"],
                                                              loc["prev_end"], loc["next_start"])}

    def passage_cut(self, sid, p):
        """Where to cut to re-record from the start of passage p: in the pause before its
        first word, never inside the passage before it. {"t", "len", "kind"}, t None if the
        passage isn't in the recording."""
        r = self.result(sid)
        passages = self.book.section(sid)["passages"]
        loc = locate_span(passages, r["words"], r["starts"], p, 0, 2, self.book.duration(sid), extras=True)
        t0 = loc["t0"] if loc else r["starts"].get(passages[p]["id"])
        if t0 is None:
            return {"t": None}
        c = self.book.cut_before(sid, t0, loc["prev_end"] if loc else None) if t0 >= 0.4 else None
        return c or {"t": round(max(0.0, t0 - 0.2), 3), "len": 0.4, "kind": "start"}

    def missing(self, sid, p, w0=0, w1=None):
        """Where script words w0..w1 of passage p belong when they aren't in the recording,
        so a take of them never lands anywhere else. On 2027-01-01 the end of CH05-007 was
        missing; a press of R on it saved the new take after the chapter's last line.

        The span grows to the whole run of missing words around it, up to the nearest words
        heard on either side, because that is what has to be read to fill the hole.
        {"status": ...}:
          "end"     - the recording stops right where the run starts: R carries on.
          "gap"     - a, b, lead, tail are the cut that puts a take between the words on
                      either side; `replaces` is any stray fragment heard in the hole (a
                      false start), which the take replaces. t is where it goes.
          "present" - the words are in the recording; re-record them as a sentence.
          "pending" - the transcript isn't ready.
          "unsure"  - no safe place. `why` says what didn't check out; the booth won't record.
        "end" and "gap" carry the run: from [p, w] to [p, w] (inclusive, whitespace tokens),
        its text, and the words heard just before (`after`) and after it (`before`)."""
        r = self.result(sid)
        if r["pending"]:
            with self.lock:
                rec = any(o[0] == sid for o in self.open)
            return {"status": "pending", "takes": r["pending"], "recording": rec}
        passages = self.book.section(sid)["passages"]
        if not (0 <= p < len(passages)):
            return {"status": "unsure", "why": "there is no such passage"}
        ntok = lambda i: len(re.findall(r"\S+", passages[i]["text"]))
        w1 = ntok(p) - 1 if w1 is None or w1 < 0 else min(w1, ntok(p) - 1)
        dur = self.book.duration(sid)
        words, starts = r["words"], r["starts"]
        if dur < 0.3 or not words:
            if p == 0 and w0 == 0 and dur < 0.3:
                return {"status": "end", "from": [0, 0], "to": [0, w1], "text": "", "after": "", "before": ""}
            return {"status": "unsure", "why": "the transcript heard no words in this section"}
        # the window: from the nearest passage before it that has a start to the nearest after
        rec = [i for i, x in enumerate(passages) if starts.get(x["id"]) is not None and starts[x["id"]] < dur]
        q = max([i for i in rec if i < p], default=0)
        n = min([i for i in rec if i > p], default=len(passages) - 1)
        lo, hi = q, n + 1
        script = script_tokens(passages, lo, hi)
        ta = starts.get(passages[lo]["id"])
        tb = starts.get(passages[hi]["id"]) if hi < len(passages) else None
        heard = [h for h in heard_timed(words)
                 if (ta is None or h[2] >= ta - 5) and (tb is None or h[1] <= tb + 5)]
        if not heard:
            return {"status": "unsure", "why": "the transcript heard nothing near it"}
        sm = difflib.SequenceMatcher(None, [s[0] for s in script], [h[0] for h in heard], autojunk=False)
        m = {}
        for blk in sm.get_matching_blocks():
            if blk.size >= 2:
                for k in range(blk.size):
                    m[blk.a + k] = blk.b + k
        # a false start: two or three words heard, then the reading broke off ("If you're...",
        # CH05-007). A match that short, with the script unheard for 4 words on one side of it,
        # is the fragment, not the reading: it goes in with the hole, and the take replaces it.
        for blk in sm.get_matching_blocks():
            if 2 <= blk.size <= 3:
                right = all(k not in m for k in range(blk.a + blk.size, min(len(script), blk.a + blk.size + 4)))
                left = all(k not in m for k in range(max(0, blk.a - 4), blk.a))
                if (right and blk.a + blk.size + 4 <= len(script)) or (left and blk.a >= 4):
                    for k in range(blk.size):
                        m.pop(blk.a + k, None)
        # ...or it is matched with the sentence before it: the script then jumps 4 or more
        # words, or over the rest of that sentence. The words after the last full stop before the
        # jump, if there are 1 to 3 of them, are the fragment.
        raw = {(pi, ti): x.group() for pi in range(lo, hi) for ti, x in enumerate(re.finditer(r"\S+", passages[pi]["text"]))}
        ends = lambda k: bool(re.search(r"[.!?…][\"'”’)\]]*$", raw[script[k][1:]]))
        mk = sorted(m)
        for i, k in enumerate(mk[:-1]):
            skip = mk[i + 1] - k - 1        # script words not heard before the next match
            if skip >= 4 or (skip >= 2 and ends(mk[i + 1] - 1)):   # or: the rest of a sentence
                j = k
                while j in m and not ends(j) and k - j < 4:
                    j -= 1
                if j in m and ends(j) and 1 <= len({script[x][1:] for x in range(j + 1, k + 1)}) <= 3:
                    for x in range(j + 1, k + 1):
                        m.pop(x, None)
        tgt = [i for i, s in enumerate(script) if s[1] == p and w0 <= s[2] <= w1]
        if not tgt:
            return {"status": "unsure", "why": "I couldn't read those words in the script"}
        hit = [k for k in tgt if k in m]
        if hit:
            return ({"status": "present"} if len(hit) * 2 >= len(tgt)
                    else {"status": "unsure", "why": "some of those words seem to be in the recording and some not"})
        pk = max([k for k in m if k < tgt[0]], default=None)      # last word heard before it
        nk = min([k for k in m if k > tgt[-1]], default=None)     # first word heard after it
        i0, i1 = (pk + 1 if pk is not None else 0), (nk - 1 if nk is not None else len(script) - 1)
        # whisper drops a short word now and then ("I worked at..." heard as "worked at"). A run
        # that holds a full stop is trimmed to whole sentences, so a dropped word next to the hole
        # isn't read twice: up to 3 words before its first sentence and after its last.
        se = [k for k in range(i0, i1 + 1) if ends(k)]
        if se:
            if i0 > 0 and not ends(i0 - 1) and len({script[x][1:] for x in range(i0, se[0] + 1)}) <= 3 and se[0] < i1:
                i0 = se[0] + 1
            if i1 < len(script) - 1 and not ends(i1) and len({script[x][1:] for x in range(se[-1] + 1, i1 + 1)}) <= 3:
                i1 = se[-1]
        run = (script[i0], script[i1])
        spoken = lambda a, b: " ".join(m_.group() for pi in range(a[1], b[1] + 1)
                                       for ti, m_ in enumerate(re.finditer(r"\S+", passages[pi]["text"]))
                                       if (pi, ti) >= (a[1], a[2]) and (pi, ti) <= (b[1], b[2]))
        text = spoken(run[0], run[1])
        near = lambda a, b: " ".join(w[0].strip() for w in words if a <= (w[1] + w[2]) / 2 <= b)
        out = {"from": [run[0][1], run[0][2]], "to": [run[1][1], run[1][2]], "text": text}
        if pk is None:
            return {"status": "unsure", "why": "it would go before the start of the recording", **out}
        hp = m[pk]
        pe = heard[hp][2]
        out["after"] = " ".join(near(pe - 4, pe + 0.05).split()[-7:])
        if nk is None:
            # nothing in the script after it was heard: R carries on, if the recording stops there
            if len(heard) - hp - 1 <= 2 and dur - pe < 6:
                return {"status": "end", "before": "", **out}
            return {"status": "unsure", "why": "the recording goes on past the words before it, with words I can't place", **out}
        hn = m[nk]
        ns = heard[hn][1]
        out["before"] = " ".join(near(ns - 0.05, ns + 4).split()[:7])
        stray = heard[hp + 1:hn]
        if ns <= pe:
            return {"status": "unsure", "why": "the words on either side of it overlap", **out}
        if not stray:
            c = self.book.cut_before(sid, ns, pe) or {"t": round((pe + ns) / 2, 3), "len": max(0.1, ns - pe)}
            x, half = c["t"], max(0.3, c["len"] / 2)
            if not (pe - 0.35 <= x <= ns + 0.35):
                return {"status": "unsure", "why": "the pause between the words on either side isn't where I expect", **out}
            return {"status": "gap", "t": round(x, 3), "a": round(max(0.0, x - 0.01), 3), "b": round(min(dur, x + 0.01), 3),
                    "lead": round(half, 3), "tail": round(half, 3), "replaces": "", **out}
        # a fragment in the hole (a false start): the take replaces it, cut like a sentence
        if len(stray) > 8 or stray[-1][2] - stray[0][1] > 5:
            return {"status": "unsure", "why": "there's more in that spot than a false start, and I can't tell what", **out}
        c = self.book.replace_cuts(sid, stray[0][1], stray[-1][2], pe, ns)
        if not (pe - 0.35 <= c["a"] < c["b"] <= ns + 0.35):
            return {"status": "unsure", "why": "I can't find clean cuts around the stray words there", **out}
        return {"status": "gap", "t": c["a"], **c,
                "replaces": " ".join(w[0].strip() for w in words if c["a"] <= (w[1] + w[2]) / 2 <= c["b"]), **out}

    def end_passage(self, sid):
        """The passage to carry on in, from what the transcript heard at the end of the
        recording: the passage of the last word heard, or the next one when that word ends
        its passage. None while a take is still being transcribed."""
        r = self.result(sid)
        if r["pending"] or not r["words"]:
            return None
        passages = self.book.section(sid)["passages"]
        pos = read_positions(passages, r["words"], r["starts"], [self.book.duration(sid)])
        if not pos or pos[0]["p"] is None:
            return None
        p, w = pos[0]["p"], pos[0]["w"]
        if w >= len(re.findall(r"\S+", passages[p]["text"])) and p + 1 < len(passages):
            p += 1
        return passages[p]["id"]

    def readto(self, sid, ts):
        """Read positions for cut times ts, and whether they can be trusted yet."""
        r = self.result(sid)
        status = "deferred" if self.deferred and r["pending"] else "pending" if r["pending"] else "transcript"
        pos = read_positions(self.book.section(sid)["passages"], r["words"], r["starts"], ts) if status == "transcript" else []
        return {"words": status, "pos": pos}
