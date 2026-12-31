"""Words to listen to again: review flags on a recorded section.

A flag is kept in chapters/<SECTION>/flags.json and is anchored to the script, not to a
time: passage id + the index of its first word (whitespace tokens of the passage text, as
the booth page numbers them) + how many words. Where that is in the recording is worked
out from the on-device transcript each time it is asked for, so a flag still points at the
right words after a punch, a cut or a sentence replacement. As a fallback for a word the
transcript never heard, the flag also keeps the take (segment) and the time inside it; a
take never changes on disk, so that stays true while the take is in the recording.

Add a flag from a shell (another session reviewing the takes does this):

  explainer2 book flag <book_dir> --section INTRO --at 2:22 --text "been less frustrated" \
      --heard "been lost frustrated" --note "one transcript heard 'lost'"

--text is the script words to mark (case and punctuation don't matter); --at is a time
in the section's recording that picks the right one when the text appears more than once.
Either is enough on its own. The booth shows open flags in yellow without a restart.

  explainer2 book flags <book_dir> [--section INTRO]          list, with where each is now
  explainer2 book unflag <book_dir> --section INTRO --flag INTRO-f1   clear one
"""
import json
import os
import re
import time
from pathlib import Path

from .align import locate_span, passage_starts, read_positions, timeline_words


def path(book, sid):
    return book.root / "chapters" / sid / "flags.json"


def load(book, sid):
    try:
        return json.loads(path(book, sid).read_text())
    except (OSError, ValueError):
        return []


def save(book, sid, flags):
    p = path(book, sid)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(str(p) + ".tmp")
    tmp.write_text(json.dumps(flags, indent=2, ensure_ascii=False))
    os.replace(tmp, p)


def open_count(book, sid):
    return sum(1 for f in load(book, sid) if f.get("status", "open") == "open")


def parse_time(s):
    """'2:22', '1:02:03', '142.5' -> seconds."""
    if s is None or s == "":
        return None
    parts = [float(x) for x in str(s).split(":")]
    t = 0.0
    for x in parts:
        t = t * 60 + x
    return t


def _norm_list(text):
    from ..flub import _norm
    return [x for tok in text.split() for x in _norm(tok)]


def _tokens(passage):
    """[(token index, [normalized pieces])] of a passage's whitespace tokens."""
    from ..flub import _norm
    return [(i, _norm(m.group())) for i, m in enumerate(re.finditer(r"\S+", passage["text"]))]


def find_text(passages, text):
    """Every place `text` is in the section: [(passage index, first token, last token)]."""
    want = _norm_list(text)
    if not want:
        return []
    hits = []
    for pi, p in enumerate(passages):
        flat = [(ti, x) for ti, xs in _tokens(p) for x in xs]
        for k in range(len(flat) - len(want) + 1):
            if [x for _, x in flat[k:k + len(want)]] == want:
                hits.append((pi, flat[k][0], flat[k + len(want) - 1][0]))
    return hits


def _transcript(book, sid):
    words, _missing = timeline_words(book, sid)
    return words, passage_starts(book.section(sid)["passages"], words)


def _seg_at(book, sid, t):
    for e in book.entries(sid):
        if e["start"] <= t <= e["start"] + e["len"]:
            return e["seg"], round(e.get("in", 0.0) + (t - e["start"]), 3)
    return None, None


def add(book, sid, text=None, at=None, heard=None, note=None, by=None):
    """Flag script words in a section. Returns the new flag. Raises ValueError when the
    words can't be found."""
    sec = book.section(sid)
    if not sec:
        raise ValueError(f"no section {sid}")
    passages = sec["passages"]
    at = parse_time(at)
    words, starts = _transcript(book, sid)
    if text:
        hits = find_text(passages, text)
        if not hits:
            raise ValueError(f"{text!r} is not in the script of {sid}")
        if len(hits) > 1 and at is not None:
            def dist(h):
                loc = locate_span(passages, words, starts, h[0], h[1], h[2], book.duration(sid))
                return abs(loc["t0"] - at) if loc else 1e9
            hits.sort(key=dist)
        pi, w0, w1 = hits[0]
    elif at is not None:
        pos = read_positions(passages, words, starts, [at + 0.3])[0]
        if pos["p"] is None or pos["w"] < 1:
            raise ValueError(f"no transcript words near {at:.1f}s in {sid}")
        pi, w0 = pos["p"], pos["w"] - 1
        w1 = w0
    else:
        raise ValueError("give --text or --at")
    toks = re.findall(r"\S+", passages[pi]["text"])
    loc = locate_span(passages, words, starts, pi, w0, w1, book.duration(sid))
    t = loc["t0"] if loc else at
    seg, seg_t = _seg_at(book, sid, t) if t is not None else (None, None)
    flags = load(book, sid)
    n = max([int(f["id"].rsplit("-f", 1)[1]) for f in flags if "-f" in f.get("id", "")] or [0]) + 1
    f = {"id": f"{sid}-f{n}", "passage": passages[pi]["id"], "word": w0, "words": w1 - w0 + 1,
         "text": " ".join(toks[w0:w1 + 1]), "heard": heard, "note": note, "by": by,
         "t": round(t, 2) if t is not None else None, "seg": seg, "seg_t": seg_t,
         "status": "open", "created": time.strftime("%Y-%m-%d %H:%M:%S")}
    save(book, sid, flags + [f])
    return f


def clear(book, sid, fid, how="ok"):
    flags = load(book, sid)
    hit = False
    for f in flags:
        if f["id"] == fid and f.get("status", "open") == "open":
            f["status"], f["cleared"] = how, time.strftime("%Y-%m-%d %H:%M:%S")
            hit = True
    if hit:
        save(book, sid, flags)
    return hit


def resolve(book, sid, words=None, starts=None, include_closed=False):
    """Open flags with where they are now: p (passage index), w0/w1 (token range on the
    page) and t0/t1 (timeline seconds, None when the words aren't in the recording)."""
    sec = book.section(sid)
    if not sec:
        return []
    passages = sec["passages"]
    if words is None:
        words, starts = _transcript(book, sid)
    ids = [p["id"] for p in passages]
    dur = book.duration(sid)
    out = []
    for f in load(book, sid):
        if f.get("status", "open") != "open" and not include_closed:
            continue
        r = dict(f)
        pi = ids.index(f["passage"]) if f.get("passage") in ids else None
        w0, w1 = f.get("word", 0), f.get("word", 0) + f.get("words", 1) - 1
        if pi is not None:          # the script may have been edited: find the words again
            toks = re.findall(r"\S+", passages[pi]["text"])
            if _norm_list(" ".join(toks[w0:w1 + 1])) != _norm_list(f.get("text", "")):
                near = [h for h in find_text(passages, f.get("text", "")) if h[0] == pi] \
                    or find_text(passages, f.get("text", ""))
                if near:
                    near.sort(key=lambda h: (h[0] != pi, abs(h[1] - w0)))
                    pi, w0, w1 = near[0]
                else:
                    pi = None
        r.update({"p": pi, "w0": w0, "w1": w1, "t0": None, "t1": None})
        if pi is not None:
            loc = locate_span(passages, words, starts, pi, w0, w1, dur)
            if loc:
                t0, t1 = book.voice_span(sid, loc["t0"], loc["t1"])     # yellow covers the whole sound
                r.update({"t0": t0, "t1": t1})
        if r["t0"] is None and f.get("seg"):        # the transcript missed it: the take's own time
            for e in book.entries(sid):
                if e["seg"] == f["seg"] and e.get("in", 0.0) <= f["seg_t"] <= e["end_in_seg"]:
                    t = round(e["start"] + f["seg_t"] - e.get("in", 0.0), 3)
                    r.update({"t0": t, "t1": round(t + 0.6 * max(1, f.get("words", 1)), 3)})
        out.append(r)
    return out
