#!/usr/bin/env python3
"""Audiobook booth: punch-and-roll on synthetic speech (bursts of noise = words, gaps =
pauses). Checks the edit list, pause finding, the lead-in trim that keeps the original
pause length at a join, undo, resume from disk, and the HTTP server end to end.

  PYTHONPATH=src ~/myenv/bin/python3.12 tools/test_audiobook_punch.py
"""
import json
import os
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from explainer2.audiobook.project import SR, Book, frame_db  # noqa: E402

rng = np.random.default_rng(7)


def speech(plan):
    """plan: list of ("w", secs) word runs and ("p", secs) pauses -> int16 bytes."""
    out = []
    for kind, s in plan:
        n = int(s * SR)
        if kind == "w":
            out.append(rng.normal(0, 0.12, n) * np.hanning(n) ** 0.2)
        else:
            out.append(rng.normal(0, 0.0003, n))          # -70 dBFS room
    x = np.concatenate(out)
    return (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()


def record(book, sid, data, chunk=SR):          # 0.5 s chunks of int16
    seg = book.new_segment(sid)
    for i in range(0, len(data), chunk):
        book.append(sid, seg, data[i:i + chunk])
    return seg, book.stop(sid, seg)


def silences(x, thr=-45):
    db = frame_db(x)
    q = db < thr
    runs, i = [], 0
    while i < len(q):
        if q[i]:
            j = i
            while j < len(q) and q[j]:
                j += 1
            runs.append(((i) * 0.02, (j - i) * 0.02))
            i = j
        else:
            i += 1
    return runs


def main():
    tmp = Path(tempfile.mkdtemp(prefix="abook_"))
    script = {"title": "Test", "author": "A", "narrator": "A", "sections": [
        {"id": "CH01", "title": "One", "passages": [
            {"id": "CH01-001", "text": "Hello there.\n\nSecond paragraph.", "words": 4, "est_seconds": 2, "notes": []}]}]}
    sp = tmp / "in.json"
    sp.write_text(json.dumps(script))
    book = Book.init(tmp / "book", sp)
    sid = "CH01"

    # 1. room tone
    rt = book.save_roomtone(speech([("p", 3.0)]))
    assert rt["level"] == "good", rt

    # 2. first read: word 1.0, pause 0.5, word 1.2, pause 0.9 (paragraph), word 0.8 (flub)
    seg1, dur = record(book, sid, speech([("p", 0.4), ("w", 1.0), ("p", 0.5), ("w", 1.2), ("p", 0.9), ("w", 0.8)]))
    assert abs(dur - 4.8) < 0.05, dur

    # 3. flub at the end -> candidates nearest first
    c = book.pauses(sid, dur)
    assert len(c) >= 2, c
    assert c[0]["kind"] == "paragraph" and abs(c[0]["len"] - 0.9) < 0.05, c
    assert c[1]["kind"] == "sentence" and abs(c[1]["len"] - 0.5) < 0.05, c

    # 4. punch at the paragraph pause, then read again with a slow 0.7 s start
    cut = c[0]
    d = book.punch(sid, cut["t"], cut["len"])
    assert abs(d - cut["t"]) < 0.01, (d, cut)
    seg2, dur2 = record(book, sid, speech([("p", 0.7), ("w", 1.5), ("p", 0.3)]))
    edl = book.edl(sid)
    assert [e["seg"] for e in edl] == [seg1, seg2], edl
    # the join keeps the original 0.9 s paragraph pause (+/- one frame or two)
    x = book.read_range(sid, 0, dur2)
    gaps = [g for g in silences(x) if 2.0 < g[0] < 3.6]
    assert gaps and abs(gaps[0][1] - 0.9) < 0.08, gaps
    assert abs(dur2 - (cut["t"] + 0.45 + 1.5 + 0.3)) < 0.1, dur2

    # 5. undo the take, then undo the punch: back to the original read
    assert book.undo(sid).startswith("start")
    assert book.undo(sid).startswith("punch")
    assert abs(book.duration(sid) - 4.8) < 0.05
    # 5b. redo brings both back, in order; undo them again to carry on
    assert book.redo(sid).startswith("punch") and book.redo(sid).startswith("start")
    assert abs(book.duration(sid) - dur2) < 0.05 and book.redo(sid) is False
    assert book.resume_passage(sid) is None or isinstance(book.resume_passage(sid), str)
    book.undo(sid); book.undo(sid)
    assert abs(book.duration(sid) - 4.8) < 0.05

    # 6. resume: a fresh Book sees the same timeline; a half-written segment survives
    seg3 = book.new_segment(sid)
    book.append(sid, seg3, speech([("w", 0.5)]))           # browser "dies" here, no stop
    b2 = Book(tmp / "book")
    assert abs(b2.duration(sid) - 5.3) < 0.05, b2.duration(sid)

    # 6b. key thunks at both ends of a take are trimmed off; the voice keeps 0.4 s / 0.5 s
    click = (np.clip(rng.normal(0, 0.5, int(0.03 * SR)), -1, 1) * 32767).astype("<i2").tobytes()
    data = click + speech([("p", 0.9), ("w", 1.0), ("p", 1.2)]) + click + speech([("p", 0.1)])
    b2.stop(sid, seg3)
    before = b2.duration(sid)
    seg4, after = record(b2, sid, data)
    added = after - before
    assert abs(added - (0.4 + 1.0 + 0.5)) < 0.08, added

    # 7. HTTP server end to end on a spare port
    os.environ["EXPLAINER_RECORDER_PORT"] = "8799"
    import importlib
    from explainer2.audiobook import booth
    importlib.reload(booth)
    threading.Thread(target=booth.run, args=(tmp / "book", False), daemon=True).start()
    base = "http://127.0.0.1:8799"
    for _ in range(40):
        try:
            urllib.request.urlopen(base + "/api/book"); break
        except OSError:
            time.sleep(0.1)

    def call(path, body=None):
        req = urllib.request.Request(base + path, data=body, method="POST" if body is not None else "GET")
        r = urllib.request.urlopen(req)
        b = r.read()
        return json.loads(b) if r.headers.get("Content-Type") == "application/json" else b

    bk = call("/api/book")
    assert bk["sections"][0]["id"] == "CH01"
    s = call("/api/section?id=CH01")
    assert abs(s["dur"] - after) < 0.05
    seg = call("/api/seg/start?id=CH01&sr=48000", b"")["seg"]
    call(f"/api/seg/chunk?id=CH01&seg={seg}", speech([("p", 0.3), ("w", 1.0)]))
    dur = call(f"/api/seg/stop?id=CH01&seg={seg}", b"")["dur"]
    assert abs(dur - (after + 1.3)) < 0.06, dur
    wav = call(f"/api/audio?id=CH01&t0=0&t1={dur}")
    assert wav[:4] == b"RIFF" and len(wav) > SR * 2 * 6
    cands = call(f"/api/pauses?id=CH01&t={dur}")["candidates"]
    assert cands, cands
    st = call("/api/state?id=CH01", json.dumps({"state": "recorded"}).encode())
    assert st["state"] == "recorded" and st["text_sha256"]
    assert call("/")[:15] == b"<!DOCTYPE html>"
    call("/api/done", b"")
    print("audiobook punch-and-roll: all checks passed", tmp)


if __name__ == "__main__":
    main()
