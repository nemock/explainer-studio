#!/usr/bin/env python3
"""Audiobook booth: words that aren't in the recording go exactly where they belong.

2027-01-01: the end of CH05-007 was missing. Dave picked it and pressed R, and the take was
saved after the chapter's last line, with no warning. Now the booth asks where the words go:
  * a whole missing passage in the middle: a gap between the passages on either side,
    and the take inserted there keeps everything after it
  * a missing sentence with a false start in its place ("Seven eight..."): the run grows to
    the whole hole, and the take replaces the fragment
  * the passage right after the end of the recording: "end" (R carries on)
  * words that are in the recording: "present"
  * a hole with more than a false start in it: "unsure" (the booth records nothing)

Synthetic speech (noise bursts = words) with hand-made transcripts, as in
test_booth_sentence_fix.py. No whisper needed.

  PYTHONPATH=src ~/myenv/bin/python3.12 tools/test_booth_missing.py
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
from explainer2.audiobook.align import Aligner, passage_starts, timeline_words  # noqa: E402
from explainer2.audiobook.project import SR, Book  # noqa: E402

rng = np.random.default_rng(7)
TEXT = ["Alpha bravo charlie delta. Echo foxtrot golf hotel.",
        "India juliet kilo lima. Mike november oscar papa.",
        "Quebec romeo sierra tango. Uniform victor whiskey xray."]
WORD, GAP, PAUSE = 0.30, 0.12, 0.70


def read(sentences, t=0.5):
    out, words = [rng.normal(0, 0.0003, int(t * SR))], []
    for sent in sentences:
        for i, w in enumerate(sent):
            n = int(WORD * SR)
            out.append(rng.normal(0, 0.12, n) * np.hanning(n) ** 0.2)
            words.append([" " + w, round(t, 3), round(t + WORD, 3)])
            t += WORD
            g = GAP if i < len(sent) - 1 else PAUSE
            out.append(rng.normal(0, 0.0003, int(g * SR)))
            t += g
    out.append(rng.normal(0, 0.0003, int(0.5 * SR)))
    return (np.clip(np.concatenate(out), -1, 1) * 32767).astype("<i2").tobytes(), words


def sents(text):
    return [s.strip(" .").split() for s in text.split(".") if s.strip()]


def take(book, sid, data, words):
    seg = book.new_segment(sid)
    for i in range(0, len(data), SR):
        book.append(sid, seg, data[i:i + SR])
    book.stop(sid, seg)
    (book.sdir(sid) / f"{seg}.words.json").write_text(json.dumps(words))
    return seg


def check(cond, msg):
    if not cond:
        raise SystemExit("FAIL: " + msg)


class Al:
    """Aligner.missing without the whisper worker: words come from the caches."""
    def __init__(self, book):
        self.book = book

    def result(self, sid):
        w, _ = timeline_words(self.book, sid)
        return {"words": w, "starts": passage_starts(self.book.section(sid)["passages"], w), "pending": 0}

    missing = Aligner.missing


def fresh(name):
    tmp = Path(tempfile.mkdtemp(prefix=f"abook_miss_{name}_"))
    script = {"title": "T", "sections": [{"id": "S1", "title": "S1", "passages": [
        {"id": f"S1-00{i + 1}", "text": t, "words": 8} for i, t in enumerate(TEXT)]}]}
    (tmp / "s.json").write_text(json.dumps(script))
    return Book.init(tmp / "book", tmp / "s.json")


def main():
    sid = "S1"

    # 1. a whole passage missing in the middle
    book = fresh("mid"); al = Al(book)
    data, words = read(sents(TEXT[0]) + sents(TEXT[2]))
    take(book, sid, data, words)
    g = al.missing(sid, 1)
    check(g["status"] == "gap", f"missing passage: {g}")
    check(g["text"] == TEXT[1], f"run is the whole passage: {g['text']}")
    hotel = next(w for w in words if w[0].strip() == "hotel")[2]
    quebec = next(w for w in words if w[0].strip() == "Quebec")[1]
    check(hotel - 0.05 <= g["t"] <= quebec + 0.05 and g["a"] < g["b"], f"cut between hotel and Quebec: {g}")
    check(g["after"].endswith("hotel") and g["before"].startswith("Quebec"), f"neighbours: {g}")
    # insert it through the booth's own calls: everything after stays
    book.begin_replace(sid, g["a"], g["b"], g["lead"], g["tail"])
    d2, w2 = read(sents(TEXT[1]))
    take(book, sid, d2, w2)
    heard = " ".join(w[0].strip() for w in timeline_words(book, sid)[0])
    want = " ".join(x.strip(".") for x in " ".join(TEXT).split())
    check(heard == want, f"inserted in order:\n  {heard}\n  {want}")
    check(al.missing(sid, 1)["status"] == "present", "now present")

    # 2. a missing sentence with a false start where it should be
    book = fresh("frag"); al = Al(book)
    s = sents(TEXT[0]) + sents(TEXT[1])
    s[3] = ["Mike", "november"]                       # broke off after two words
    data, words = read(s + sents(TEXT[2]))
    take(book, sid, data, words)
    g = al.missing(sid, 1, 4, 7)                       # "Mike november oscar papa."
    check(g["status"] == "gap" and g["text"] == "Mike november oscar papa.", f"fragment: {g}")
    check(g["replaces"].replace(" ", "") == "Mikenovember", f"replaces the false start: {g}")
    book.begin_replace(sid, g["a"], g["b"], g["lead"], g["tail"])
    d2, w2 = read([["Mike", "november", "oscar", "papa"]])
    take(book, sid, d2, w2)
    heard = " ".join(w[0].strip() for w in timeline_words(book, sid)[0])
    check(heard == want, f"fragment replaced:\n  {heard}\n  {want}")

    # 3. the next passage after the end: R carries on
    book = fresh("end"); al = Al(book)
    data, words = read(sents(TEXT[0]))
    take(book, sid, data, words)
    check(al.missing(sid, 1)["status"] == "end", "next passage is the end")
    check(al.missing(sid, 2)["status"] == "end", "two passages on is still the end (nothing after)")
    check(al.missing(sid, 0)["status"] == "present", "recorded passage is present")

    # 4. something else in the hole: unsure, nothing to record
    book = fresh("junk"); al = Al(book)
    junk = [["zulu", "yankee", "nectar", "amber", "cobalt", "delta", "ember", "fable", "garnet", "harbor"]]
    data, words = read(sents(TEXT[0]) + junk + sents(TEXT[2]))
    take(book, sid, data, words)
    g = al.missing(sid, 1)
    check(g["status"] == "unsure" and g.get("why"), f"junk in the hole: {g}")

    # 5. over HTTP, on the last book: the route the page asks
    os.environ["EXPLAINER_RECORDER_PORT"] = "8799"
    import importlib
    from explainer2.audiobook import booth
    importlib.reload(booth)
    Aligner._run = lambda self: None               # no whisper here: the caches are hand made
    threading.Thread(target=booth.run, args=(book.root, False), daemon=True).start()
    time.sleep(1.0)
    get = lambda q: json.loads(urllib.request.urlopen("http://127.0.0.1:8799" + q).read())
    check(get(f"/api/missing?id={sid}&p=1&w0=0&w1=-1")["status"] == "unsure", "HTTP missing")
    check(get(f"/api/missing?id={sid}&p=0&w0=0&w1=3")["status"] == "present", "HTTP present")
    urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8799/api/done", data=b"", method="POST"))
    print("PASS: missing words are placed in their gap, at the end, or not at all")


if __name__ == "__main__":
    main()
