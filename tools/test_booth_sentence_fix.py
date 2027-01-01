#!/usr/bin/env python3
"""Audiobook booth: review flags and re-recording one sentence in the middle of a section.

Synthetic speech (noise bursts = words) with a hand-made transcript cache, so no whisper is
needed. Checks: a flag found by text and by time, where it is after edits, the sentence's
cut points sit in its pauses, the new take replaces only that sentence and keeps everything
after it with the same pauses, one Undo puts the old sentence back, an empty take changes
nothing, clearing a flag, and the HTTP endpoints.

  PYTHONPATH=src ~/myenv/bin/python3.12 tools/test_booth_sentence_fix.py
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
from explainer2.audiobook import flags  # noqa: E402
from explainer2.audiobook.align import passage_starts, timeline_words  # noqa: E402
from explainer2.audiobook.project import SR, Book  # noqa: E402

rng = np.random.default_rng(11)
TEXT = ["One two three. Four five six. Seven eight nine.", "Ten eleven twelve. Thirteen fourteen fifteen."]
WORD, GAP, PAUSE = 0.30, 0.12, 0.70


def read(sentences, t=0.5):
    """sentences: [[word, ...], ...] -> (int16 bytes, words cache [[w, t0, t1]])."""
    out, words = [rng.normal(0, 0.0003, int(t * SR))], []          # -70 dBFS room
    for k, sent in enumerate(sentences):
        for i, w in enumerate(sent):
            n = int(WORD * SR)
            out.append(rng.normal(0, 0.12, n) * np.hanning(n) ** 0.2)
            words.append([" " + w, round(t, 3), round(t + WORD, 3)])
            t += WORD
            g = GAP if i < len(sent) - 1 else PAUSE
            out.append(rng.normal(0, 0.0003, int(g * SR)))
            t += g
    out.append(rng.normal(0, 0.0003, int(0.5 * SR)))
    x = np.concatenate(out)
    return (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes(), words


def take(book, sid, data, words):
    seg = book.new_segment(sid)
    for i in range(0, len(data), SR):
        book.append(sid, seg, data[i:i + SR])
    book.stop(sid, seg)
    (book.sdir(sid) / f"{seg}.words.json").write_text(json.dumps(words))
    return seg


def sentences(text):
    return [s.strip(" .").split() for s in text.split(".") if s.strip()]


def check(cond, msg):
    if not cond:
        raise SystemExit("FAIL: " + msg)


def reworded():
    """Passage starts when the opening was not read word for word."""
    script = ["Finishing is not one big heroic moment. That is what finishing looks like most of the time.",
              "You don’t build a real company in highlight reels. You build it in the in-between.",
              "The original pitch deck? A disaster. Total eye chart. You build it in the open most of the time.",
              "The product still had potential. That made it worse."]
    ps = [{"id": str(i), "text": t} for i, t in enumerate(script)]
    def starts(*said):                   # one word a second
        return list(passage_starts(ps, [[w, float(i), i + 0.8] for i, w in enumerate(" ".join(said).split())]).values())
    n = len(script[0].split())
    added, dropped = "You don't need to build a real company in highlight reels.", "The product had potential, and that made it worse."
    changed = "Your original pitch deck? A disaster. Total eye chart."
    check(starts(script[0], added) == [0, n, None, None], f"words added: {starts(script[0], added)}")
    check(starts(script[0]) == [0, None, None, None], "a passage not read yet was found")
    check(starts(script[0], "You don't need") == [0, None, None, None], "three words are not a passage")
    got = starts(script[0], added, changed, dropped)
    a = n + len(added.split())
    check(got == [0, n, a, a + len(changed.split())], f"added, changed, dropped: {got}")
    check(starts(script[0], added, dropped)[2] is None, "a skipped passage was found")
    check(starts(*script)[1] == n, "word for word")
    print("reworded openings: ok")


def main():
    reworded()
    tmp = Path(tempfile.mkdtemp(prefix="abook_fix_"))
    script = {"title": "T", "sections": [{"id": "S1", "title": "S1", "passages": [
        {"id": "S1-001", "text": TEXT[0], "words": 9}, {"id": "S1-002", "text": TEXT[1], "words": 6}]}]}
    (tmp / "s.json").write_text(json.dumps(script))
    book = Book.init(tmp / "book", tmp / "s.json")
    sid = "S1"
    data, words = read(sentences(TEXT[0]) + sentences(TEXT[1]))
    seg1 = take(book, sid, data, words)
    dur0 = book.duration(sid)

    # 1. flags: by text, by time; where they are
    f1 = flags.add(book, sid, text="five", heard="fife", note="listen", by="test")
    check(f1["passage"] == "S1-001" and f1["word"] == 4 and f1["words"] == 1, f"flag by text: {f1}")
    w, st = timeline_words(book, sid)[0], None
    tw = next(x for x in timeline_words(book, sid)[0] if x[0].strip() == "eleven")
    f2 = flags.add(book, sid, at=tw[1] + 0.1)
    check(f2["passage"] == "S1-002" and f2["text"].lower().startswith("eleven"), f"flag by time: {f2}")
    try:
        flags.add(book, sid, text="not in the script")
        check(False, "unknown text should not flag")
    except ValueError:
        pass
    r = {f["id"]: f for f in flags.resolve(book, sid)}
    five = next(x for x in timeline_words(book, sid)[0] if x[0].strip() == "five")
    check(abs(r[f1["id"]]["t0"] - five[1]) < 0.05, f"flag place {r[f1['id']]} vs {five}")

    # 2. the sentence "Four five six." and its cuts
    from explainer2.audiobook.align import locate_span
    tl, _ = timeline_words(book, sid)
    starts = passage_starts(book.section(sid)["passages"], tl)
    loc = locate_span(book.section(sid)["passages"], tl, starts, 0, 3, 5, dur0)
    check(loc is not None, "sentence not located")
    cuts = book.replace_cuts(sid, loc["t0"], loc["t1"], loc["prev_end"], loc["next_start"])
    check(loc["prev_end"] < cuts["a"] < loc["t0"] and loc["t1"] < cuts["b"] < loc["next_start"], f"cuts {cuts} {loc}")
    after_old = book.read_range(sid, cuts["b"], dur0)

    # 3. re-record it: longer this time; everything after stays
    book.begin_replace(sid, cuts["a"], cuts["b"], cuts["lead"], cuts["tail"])
    nd, nw = read([["four", "five", "six", "really"]], t=0.8)
    seg2 = take(book, sid, nd, nw)
    ents = book.entries(sid)
    check([e["seg"] for e in ents] == [seg1, seg2, seg1], f"edl after replace {[e['seg'] for e in ents]}")
    new_e = ents[1]
    dur1 = book.duration(sid)
    check(abs(dur1 - (dur0 - (cuts["b"] - cuts["a"]) + new_e["len"])) < 0.01, "durations don't add up")
    tail_now = book.read_range(sid, new_e["start"] + new_e["len"], dur1)
    check(abs(len(tail_now) - len(after_old)) <= 2 and np.allclose(tail_now[2000:-2000], after_old[2000:-2000], atol=1e-4),
          "the audio after the sentence changed")
    # joins keep the pauses: silence around the new take near the original PAUSE
    from explainer2.audiobook.project import frame_db
    def gap_at(t):
        x = book.read_range(sid, t - 1.2, t + 1.2)
        q = frame_db(x) < -45
        mid = len(q) // 2
        a = mid
        while a > 0 and q[a - 1]:
            a -= 1
        b = mid
        while b < len(q) and q[b]:
            b += 1
        return (b - a) * 0.02
    g1 = gap_at(new_e["start"] + cuts["lead"] * 0.5)
    g2 = gap_at(new_e["start"] + new_e["len"] - cuts["tail"] * 0.5)
    check(abs(g1 - PAUSE) < 0.2 and abs(g2 - PAUSE) < 0.2, f"pauses at the joins {g1:.2f} {g2:.2f} (want ~{PAUSE})")
    check(book.state(sid).get("passage") == book.state(sid).get("passage") and not book.state(sid).get("replacing"),
          "replacing left in state")
    # the flag on "five" now points into the new take; "eleven" moved by the length change
    r2 = {f["id"]: f for f in flags.resolve(book, sid)}
    check(new_e["start"] <= r2[f1["id"]]["t0"] <= new_e["start"] + new_e["len"], f"flag not in the new take {r2[f1['id']]}")
    shift = dur1 - dur0
    check(abs(r2[f2["id"]]["t0"] - (r[f2["id"]]["t0"] + shift)) < 0.05, "later flag didn't follow the edit")

    # 4. one Undo puts the old sentence back; Redo puts the new one back
    why = book.undo(sid)
    check(why.startswith("replace") and abs(book.duration(sid) - dur0) < 0.01, f"undo: {why}")
    book.redo(sid)
    check(abs(book.duration(sid) - dur1) < 0.01, "redo")
    book.undo(sid)

    # 5. a take with nothing said changes nothing
    edl_before = book.edl(sid)
    book.begin_replace(sid, cuts["a"], cuts["b"], cuts["lead"], cuts["tail"])
    seg3 = book.new_segment(sid)
    book.append(sid, seg3, (rng.normal(0, 0.0003, SR) * 32767).astype("<i2").tobytes())
    book.stop(sid, seg3)
    check(book.edl(sid) == edl_before, "an empty sentence take changed the edit list")
    check(not (book.sdir(sid) / "edl_redo.jsonl").read_text().strip() if (book.sdir(sid) / "edl_redo.jsonl").exists() else True,
          "an empty take left a redo")
    # an old pending replacement is ignored: the next take goes on the end as usual
    st = book.state(sid)
    book.set_state(sid, pending_replace={**cuts, "at": time.time() - 999, "passage": None})
    seg4 = take(book, sid, *read([["sixteen"]]))
    check(book.edl(sid)[-1]["seg"] == seg4 and len(book.edl(sid)) == 2, "stale replacement was used")
    book.undo(sid)

    # 6. clear a flag
    check(flags.clear(book, sid, f1["id"]) and len(flags.resolve(book, sid)) == 1, "clear")
    check(not flags.clear(book, sid, f1["id"]), "clear twice")

    # 7. HTTP: flags, locate, replace
    os.environ["EXPLAINER_RECORDER_PORT"] = "8798"
    import importlib
    from explainer2.audiobook import booth
    importlib.reload(booth)
    import explainer2.audiobook.align as al
    al.Aligner._run = lambda self: None            # no whisper here: the cache is hand made
    threading.Thread(target=booth.run, args=(tmp / "book", False), daemon=True).start()
    time.sleep(1.0)

    def call(path, body=None):
        req = urllib.request.Request("http://127.0.0.1:8798" + path, data=body,
                                     method="POST" if body is not None else "GET")
        return json.loads(urllib.request.urlopen(req).read())
    fl = call(f"/api/flags?id={sid}")["flags"]
    check(len(fl) == 1 and fl[0]["p"] == 1 and fl[0]["t0"] is not None, f"/api/flags {fl}")
    lc = call(f"/api/locate?id={sid}&p=0&w0=3&w1=5")
    check(lc["status"] == "ok" and abs(lc["a"] - cuts["a"]) < 0.01 and abs(lc["b"] - cuts["b"]) < 0.01, f"/api/locate {lc}")
    check(call(f"/api/book")["sections"][0]["flags"] == 1, "book summary flag count")
    call(f"/api/replace?id={sid}", json.dumps({k: lc[k] for k in ("a", "b", "lead", "tail")}).encode())
    seg = call(f"/api/seg/start?id={sid}&sr={SR}", b"")["seg"]
    call(f"/api/seg/chunk?id={sid}&seg={seg}", nd)
    r = call(f"/api/seg/stop?id={sid}&seg={seg}", b"")
    check(r["take"] and abs(r["take"]["start"] - cuts["a"]) < 0.01, f"stop take {r['take']}")
    check([e["seg"] for e in book.entries(sid)][1] == seg, "HTTP replace not spliced")
    call(f"/api/replace?id={sid}", json.dumps({"cancel": True}).encode())
    call(f"/api/flags?id={sid}", json.dumps({"op": "clear", "fid": fl[0]["id"]}).encode())
    check(call(f"/api/flags?id={sid}")["flags"] == [], "clear over HTTP")
    call("/api/done", b"")
    print("audiobook sentence fix + flags: all checks passed", tmp)


if __name__ == "__main__":
    main()
