"""QA marks: words a review wants the operator to listen to, yellow in the video booth.

wordcheck.py turns a word yellow when the booth's own transcript disagrees with the card.
This is the other source: a QA run that heard a problem marks the exact words and says why,
so a booth reopened for a re-record shows where the problem is (operator, 2027-01-02).

work/qa_marks.json: {"marks": [{"id", "seg", "text", "why", "at", "takes": {take: {"status",
"at"}}}]}. A mark belongs to the take it was made on (adlib.take_sig). For the take on disk it is

  open     he has not dealt with it: yellow, and the card says "needs re-record: <why>"
  cleared  he listened and pressed "Sounds fine", or approved the take
  redone   the words were read again since: this take is not one the mark knows

Re-recording another part of the card carries a mark over to the joined take; bringing an
older take back brings its marks back. Words are found in the card's current text each time.
"""
import json
import os
import re
import time
from pathlib import Path

from . import wordcheck

FILE = "qa_marks.json"


def load(work):
    try:
        rows = json.loads((Path(work) / FILE).read_text())["marks"]
        return [m for m in rows if isinstance(m["takes"], dict) and m["text"] and m["seg"] >= 0]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def _save(work, marks):
    path = Path(work) / FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps({"marks": marks}, indent=2, ensure_ascii=False))
    os.replace(tmp, path)


def find(text, words):
    """Every place `words` is in the card: [(first, last)], counting whitespace tokens."""
    from .media.adlib import _norm_words
    want = _norm_words(words or "")
    flat = [(x, i) for i, t in enumerate(re.findall(r"\S+", text or "")) for x in _norm_words(t)]
    n = len(want)
    return [(flat[k][1], flat[k + n - 1][1]) for k in range(len(flat) - n + 1)
            if n and [x for x, _ in flat[k:k + n]] == want]


def status(mark, sig, approved=False):
    if not sig:
        return "no take"
    here = mark["takes"].get(wordcheck._key(sig))
    if here is None:
        return "redone"
    return "cleared" if approved else here["status"]


def add(work, seg, stem, text, sig, words, why, approved=False):
    """Mark `words` on the card's current take. ValueError when there is nothing to mark, the
    words are not in the card exactly once, or he already ruled on them for this take."""
    if not sig:
        raise ValueError(f"card {seg + 1} has no recording")
    if not (why or "").strip():
        raise ValueError("say why: he sees it in the booth")
    hits = find(text, words)
    if len(hits) != 1:
        raise ValueError(f"{words!r} is in card {seg + 1} {len(hits)} times"
                         + ("; quote more of the sentence" if hits else "; copy the words from the card"))
    if approved:
        raise ValueError(f"he approved this take of card {seg + 1}; don't flag it again")
    w0, w1 = hits[0]
    marks, key = load(work), wordcheck._key(sig)
    for r in wordcheck.cleared(wordcheck.load(work), stem, sig):
        if r[0] <= w1 and w0 <= r[1]:
            raise ValueError(f"he listened to {r[2]!r} on this take and said it sounds fine; don't flag it again")
    now = time.time()
    for m in marks:
        if m["seg"] != seg or key not in m["takes"]:
            continue
        if any(a <= w1 and w0 <= b for a, b in find(text, m["text"])):
            if m["takes"][key]["status"] == "cleared":
                raise ValueError(f"he listened to {m['text']!r} on this take and said it sounds fine; don't flag it again")
            if find(text, m["text"]) == [(w0, w1)]:          # the same words again: keep one mark
                m["why"] = why.strip()
                _save(work, marks)
                return m
    n = max([int(m["id"][1:]) for m in marks] or [0]) + 1
    m = {"id": f"q{n}", "seg": seg, "text": " ".join(re.findall(r"\S+", text)[w0:w1 + 1]),
         "why": why.strip(), "at": now, "takes": {key: {"status": "open", "at": now}}}
    _save(work, marks + [m])
    return m


def open_marks(marks, seg, sig):
    return [m for m in marks if m["seg"] == seg and status(m, sig) == "open"]


def cleared_since(marks, seg, sig, at):
    """He cleared a mark on this take after `at`: an older request about the card is answered."""
    return any(m["seg"] == seg and status(m, sig) == "cleared"
               and m["takes"][wordcheck._key(sig)]["at"] > at for m in marks)


def merge(flags, marks, text):
    """The booth's yellow words plus the open QA marks. Where both question the same words
    they become one, with QA's reason on it."""
    flags = list(flags)
    for m in marks:
        spot = find(text, m["text"])
        if not spot:
            continue                        # the card was reworded; `why` still shows on it
        w0, w1 = spot[0]
        both = [f for f in flags if f["w0"] <= w1 and w0 <= f["w1"]]
        flags = [f for f in flags if f not in both]
        whys = [f["why"] for f in both if f.get("why")] + [m["why"]]
        w0, w1 = min([w0] + [f["w0"] for f in both]), max([w1] + [f["w1"] for f in both])
        flags.append({"w0": w0, "w1": w1, "text": " ".join(re.findall(r"\S+", text)[w0:w1 + 1]),
                      "heard": " ".join(f["heard"] for f in both if f["heard"]), "why": " · ".join(whys)})
    return sorted(flags, key=lambda f: f["w0"])


def clear(work, seg, sig, text, w0, w1):
    """"Sounds fine" on words w0..w1: the marks inside them are answered for this take."""
    marks = load(work)
    hit = [m for m in open_marks(marks, seg, sig)
           if any(w0 <= a and b <= w1 for a, b in find(text, m["text"]))]
    for m in hit:
        m["takes"][wordcheck._key(sig)] = {"status": "cleared", "at": time.time()}
    if hit:
        _save(work, marks)


def carry(work, seg, old, new, text, w0, w1=None):
    """Words w0..w1 (to the end without w1) were read again and the rest of the take kept:
    marks outside them still hold for the joined take. w0 None: nobody knows which words the
    new reading covers, so every mark stays and he decides."""
    marks, hit = load(work), False
    for m in marks:
        was = m["takes"].get(wordcheck._key(old)) if old else None
        if m["seg"] != seg or was is None:
            continue
        again = w0 is not None and any(b >= w0 and (w1 is None or a <= w1) for a, b in find(text, m["text"]))
        if not again:
            m["takes"][wordcheck._key(new)] = dict(was)
            hit = True
    if hit:
        _save(work, marks)
