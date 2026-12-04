"""Where each passage starts in a section's recording, from an on-device transcript.

Every take (segment) is transcribed once, with word times, and cached next to it as
<seg>.words.json. A closed segment never changes on disk (edits only move its in/out
points in the edit list), so the cache stays valid; the words are mapped onto the
timeline through the current edit list each time they are asked for.

Passage starts are found by matching the first few words of each passage, in order,
against the timeline's words. A passage that was not read (or not recognised) gets None.

mlx_whisper runs in a child process with a hard timeout: on the Metal GPU it holds the
GIL, and a hung transcription must never freeze the booth (the video booth learned this).
"""
import json
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

ASR_TIMEOUT_S = 600

_CODE = (
    "import sys, json, mlx_whisper; "
    "r = mlx_whisper.transcribe(sys.argv[1], path_or_hf_repo=sys.argv[2], word_timestamps=True); "
    "print(json.dumps([[w['word'].strip(), round(w['start'], 3), round(w['end'], 3)] "
    "for s in r['segments'] for w in s.get('words', [])]))"
)


def _model():
    from ..media.adlib import MODEL      # the model the video booth's drift check uses
    return MODEL


def transcribe_words(wav: Path, timeout=ASR_TIMEOUT_S):
    r = subprocess.run([sys.executable, "-c", _CODE, str(wav), _model()],
                       capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or "transcribe failed").strip()[-300:])
    return json.loads(r.stdout.strip().splitlines()[-1])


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
        threading.Thread(target=self._run, daemon=True).start()

    def want(self, sid, segs):
        with self.lock:
            for s in segs:
                if (sid, s) not in self.open and (sid, s) not in self.queue and (sid, s) not in self.failed:
                    self.queue.append((sid, s))
        self.wake.set()

    def pending(self, sid):
        with self.lock:
            return sum(1 for q in self.queue if q[0] == sid)

    def _run(self):
        while True:
            self.wake.wait(5)
            self.wake.clear()
            while True:
                with self.lock:
                    # never compete with a take being recorded: wait until the mic is idle
                    job = None if self.open else next((q for q in self.queue if q not in self.open), None)
                if job is None:
                    break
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
        return {"starts": starts, "words": words, "pending": self.pending(sid)}
