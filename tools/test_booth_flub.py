#!/usr/bin/env python3
"""Video booth Flub: cut a card's take at a pause, join the pickup, keep everything.

Run:  PYTHONPATH=src ~/myenv/bin/python3.12 tools/test_booth_flub.py

Synthetic speech (noise bursts = words, quiet gaps = pauses) through the real booth server
over HTTP, as the webm/opus the browser sends. No mic, no browser, whisper stubbed out.
Covers the cut points, the join (pause length, no click, untouched audio before the cut),
the takes archive, the text stamp, QC and drift on the joined file, and the failures that
must leave the card's take alone. Then the highlight: where each cut falls in the card text,
from whisper's word times and never guessed, and the flubbed card jumping the drift queue.
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ["EXPLAINER_RENDER_LOCK_HELD"] = "1"
os.environ.pop("EXPLAINER_BOOTH_NO_DRIFT", None)

from explainer2 import flub, recorder               # noqa: E402
from explainer2.media import scriptguard            # noqa: E402
from explainer2.project import Project              # noqa: E402

SR = 48000
CARDS = {0: "The first line reads well. The second line is the one he flubs.", 1: "Another card.",
         2: "A third card."}
HEARD = []                  # (stem, seconds) of every file whisper was given, in order
WORDS = [True]              # whisper returns word times (False: text only, as a stub would)
GATE = threading.Event()    # cleared: whisper is busy until it is set again
GATE.set()
rng = np.random.default_rng(7)


def fake_transcribe(path, model, timeout):
    """Card 1 read as the synthetic take reads it: five words over 1.0-3.0 s, eight over 3.5-5.5."""
    GATE.wait()
    HEARD.append((Path(path).stem, round(sf.info(path).duration, 2)))
    if not WORDS[0]:
        return CARDS[0]
    t = recorder.Transcript(CARDS[0])
    ws = CARDS[0].split()
    t.words = ([[w, 1.0 + i * 0.4, 1.3 + i * 0.4] for i, w in enumerate(ws[:5])]
               + [[w, 3.5 + i * 0.25, 3.7 + i * 0.25] for i, w in enumerate(ws[5:])])
    return t


recorder._transcribe_isolated = fake_transcribe
recorder._announce_finish = lambda *a: None
recorder._render_active = lambda: False


def audio(*plan):
    """("w", s) words, ("p", s) a pause between sentences (-55 dB: breath and reverb, well
    above the room), ("r", s) the bare room, ("k", s) a key thunk."""
    amp = {"w": 0.06, "p": 10 ** (-55 / 20), "r": 10 ** (-75 / 20), "k": 0.3}
    return np.concatenate([np.clip(rng.normal(0, amp[k], int(s * SR)), -.9, .9) for k, s in plan])


def webm(x):
    with tempfile.TemporaryDirectory() as td:
        sf.write(f"{td}/a.wav", x, SR, subtype="PCM_16")
        subprocess.run([recorder.FFMPEG, "-v", "error", "-y", "-i", f"{td}/a.wav", "-c:a", "libopus",
                        "-b:a", "128k", f"{td}/a.webm"], check=True)
        return Path(f"{td}/a.webm").read_bytes()


def gaps(x, thr=-40, least=0.1):
    """[(start, length)] of the quiet stretches, measured without any of flub.py."""
    n = int(0.01 * SR)
    f = x[:len(x) // n * n].reshape(-1, n)
    q = 20 * np.log10(np.sqrt((f ** 2).mean(axis=1)) + 1e-9) < thr
    out, i = [], 0
    while i < len(q):
        j = i
        while j < len(q) and q[j]:
            j += 1
        if (j - i) * 0.01 >= least:
            out.append((i * 0.01, (j - i) * 0.01))
        i = max(j, i + 1)
    return out


def near(a, b, tol=0.06):
    assert abs(a - b) <= tol, f"{a} is not within {tol} of {b}"


class Booth:
    def __init__(self, proj):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        os.environ["EXPLAINER_RECORDER_PORT"] = str(self.port)
        self.thread = threading.Thread(target=recorder.run, args=(proj, False), daemon=True)
        self.thread.start()
        self.wait(lambda: self.call("/session")[0] == 200)

    def call(self, path, body=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=body,
                                     method="GET" if body is None else "POST")
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")
        except OSError:
            return 0, None

    def wait(self, cond):
        end = time.time() + 30
        while time.time() < end:
            if cond():
                return
            time.sleep(0.05)
        raise AssertionError("timed out")

    def card(self, i=0):
        return self.call("/segments")[1][i]

    def checked(self):
        self.wait(lambda: (self.card()["drift"] or {}).get("status") == "done")


def text_checks():
    """Where a cut falls in the card text, without the booth."""
    text = "Kodak is making microfilm again. Libraries have used it for decades. The new film goes on sale next year."
    end = lambda w: text.index(w) + len(w)
    # The transcript: an ad-lib before the card, and a sentence stopped after "goes" and read
    # again. A cut in that stop keeps "...The new film goes", so he picks up at "on sale".
    heard = "OK this is fun".split() + text.split()[:11] + "The new film goes".split() + text.split()[11:]
    words, t = [], 0.0
    for w in heard:
        words.append([" " + w, t, t + 0.3])
        t += 0.4 if w[-1] not in ".," else 0.9
    at = lambda w, n=0: [x for x in words if x[0].strip() == w][n][2] + 0.05
    cands = [{"t": at("year.")}, {"t": at("goes", 0)}, {"t": at("decades.")}, {"t": at("again.")}, {"t": at("fun")}]
    flub.transcript_chars(text, words, cands)
    assert [c["char"] for c in cands] == [len(text), end("goes"), end("decades."), end("again."), 0], cands

    # whisper writes "four thousand" as " 4" then ",000" (2026-12-14, card 3 of the dog-breeds
    # tip): the highlight must reach "years.", not stop at "four"
    text = "Only seven were younger than four thousand years. Laura added more."
    words = [[" Only", 0.0, 0.3], [" seven", 0.3, 0.6], [" were", 0.6, 0.8], [" younger", 0.8, 1.2],
             [" than", 1.2, 1.5], [" 4", 1.5, 1.8], [",000", 1.8, 2.2], [" years.", 2.2, 2.7]]
    cands = [{"t": 3.0}]
    flub.transcript_chars(text, words, cands)
    assert cands[0]["char"] == text.index("years.") + len("years."), cands


def main():
    text_checks()
    with tempfile.TemporaryDirectory() as td:
        pdir = Path(td) / "2026-12-10_flub_test"
        vdir = pdir / "voiceover"
        vdir.mkdir(parents=True)
        (pdir / "project.json").write_text(json.dumps({"title": "t", "voice_source": "operator"}))
        script = {"segments": [{"id": i, "slide": f"s{i}", "text": t} for i, t in CARDS.items()]}
        (pdir / "script.json").write_text(json.dumps(script))
        cur = vdir / "seg_000.wav"
        b = Booth(Project.load(pdir))
        read = lambda p: sf.read(str(p), dtype="int16")[0]
        files = lambda: sorted(p.name for p in vdir.glob("seg_000*"))

        # 1. Nothing recorded: nothing to cut, and a stray pickup never becomes a take.
        assert b.call("/pauses?seg=0")[0] == 404
        code, r = b.call("/save?seg=1&cut=1.0&len=0.5", webm(audio(("w", 1.0))))
        assert code == 500 and not r["ok"] and not (vdir / "seg_001.wav").exists()

        # 2. The flubbed take saves whole, as any take does. Words 1.0-3.0, sentence pause
        #    3.0-3.5, words to 5.5, then 2.4 s lost hunting for his place with one lip smack
        #    in it, the flub, a trailing silence and the F key's thunk.
        take = audio(("r", 1.0), ("w", 2.0), ("p", 0.5), ("w", 2.0), ("p", 1.4), ("w", 0.04), ("p", 0.96),
                     ("w", 1.2), ("r", 0.6), ("k", 0.03), ("r", 0.1))
        assert b.call("/save?seg=0", webm(take))[1]["ok"]
        base = read(cur)
        near(len(base) / SR, len(take) / SR)

        # 3. Cut points: nearest first; not the silence before the thunk, not the lead-in, the
        #    smack does not split the long pause, and that pause is kept at 0.8 s, not 2.4.
        c = b.call("/pauses?seg=0")[1]["candidates"]
        assert len(c) == 2, c
        near(c[0]["t"], 5.9); near(c[0]["len"], flub.MAX_PAUSE); assert c[0]["kind"] == "paragraph"
        near(c[1]["t"], 3.25); near(c[1]["len"], 0.5); assert c[1]["kind"] == "sentence"
        #    Each cut says where the unread words begin, once whisper's word times are in.
        #    Never before: a guess would point him at the wrong words.
        p = b.call("/pauses?seg=0")[1]
        assert p["words"] in ("pending", "transcript"), p
        if p["words"] == "pending":
            assert not any("char" in x for x in p["candidates"]), p
        b.checked()
        p = b.call("/pauses?seg=0")[1]
        assert p["words"] == "transcript", p
        assert [x["char"] for x in p["candidates"]] == [len(CARDS[0]), len("The first line reads well.")], p

        # 4. The pickup, after a slow 1.2 s start, joined at the sentence pause.
        b.checked(); HEARD.clear()
        pickup = audio(("r", 1.2), ("w", 2.5), ("r", 0.4))
        code, r = b.call(f"/save?seg=0&cut={c[1]['t']}&len={c[1]['len']}", webm(pickup))
        assert code == 200 and r["ok"] and r["takes"] == 3, r
        info = sf.info(str(cur))
        assert (info.samplerate, info.channels, info.subtype) == (48000, 1, "PCM_16"), info
        j = read(cur)
        n, nf = round(c[1]["t"] * SR), int(flub.FADE_S * SR)
        assert np.array_equal(j[:n - nf], base[:n - nf]), "audio before the cut must be untouched"
        g = [x for x in gaps(j / 32768) if 2.5 < x[0] < 4.5]
        assert len(g) == 1, g
        near(g[0][0], 3.0); near(g[0][1], 0.5)                       # his own pause, once
        near(len(j) / SR, 3.0 + 0.5 + 2.5 + 0.4, 0.08)
        step = np.abs(np.diff(j[n - nf:n + nf].astype(int))).max()
        assert step < 400 and abs(int(j[n - 1])) <= 1 and abs(int(j[n])) <= 1, ("click at the join", step)

        # 5. Nothing lost: the uncut take and the raw pickup are in the takes archive.
        assert np.array_equal(read(vdir / "seg_000.take2.wav"), base)
        near(sf.info(str(vdir / "seg_000.take1.wav")).duration, len(pickup) / SR)
        lst = {t["take"]: t for t in b.call("/takes?seg=0")[1]}
        assert lst[1]["pickup"] and lst[1]["label"] == "pickup 1" and not lst[2]["pickup"], lst
        assert files() == ["seg_000.meta.json", "seg_000.take1.meta.json", "seg_000.take1.wav",
                           "seg_000.take2.meta.json", "seg_000.take2.wav", "seg_000.wav"], files()

        # 6. Stamp, QC and drift all describe the joined file.
        m = scriptguard.read_meta(vdir, "seg_000")
        assert m["text_sha256"] == scriptguard.text_hash(CARDS[0]) and m["stem"] == "seg_000", m
        near(r["qc"]["dur_s"], len(j) / SR)
        b.wait(lambda: HEARD and (b.card()["drift"] or {}).get("status") == "done")
        assert HEARD[-1] == ("seg_000", round(len(j) / SR, 2)), HEARD
        assert b.card()["needs"] == []

        # 7. Flub the pickup too: cut the joined take again, back at the same pause.
        c2 = b.call("/pauses?seg=0")[1]["candidates"]
        near(c2[0]["t"], 3.25)
        assert b.call(f"/save?seg=0&cut={c2[0]['t']}&len={c2[0]['len']}", webm(audio(("r", .3), ("w", 1.0))))[1]["ok"]
        near(sf.info(str(cur)).duration, 3.0 + 0.5 + 1.0, 0.08)
        assert np.array_equal(read(vdir / "seg_000.take4.wav"), j)

        # 8. A silent pickup, an unreadable one, and a cut past the end: refused, with the take
        #    and its stamp exactly as they were. The silent pickup is still archived.
        before, stamp = cur.read_bytes(), scriptguard.meta_path(vdir, "seg_000").read_bytes()
        code, r = b.call(f"/save?seg=0&cut={c2[0]['t']}&len=0.5", webm(audio(("r", 1.5))))
        assert code == 500 and "no voice" in r["error"], r
        assert (vdir / "seg_000.take5.wav").exists()
        assert b.call("/save?seg=0&cut=1.0&len=0.5", b"not audio")[0] == 500
        assert b.call("/save?seg=0&cut=99&len=0.5", webm(audio(("w", 1.0))))[0] == 500
        assert cur.read_bytes() == before
        assert scriptguard.meta_path(vdir, "seg_000").read_bytes() == stamp
        assert not [f for f in files() if f.endswith((".tmp", ".webm"))], files()

        # 9. Promote the uncut take: back to the original read, with its own stamp.
        assert b.call("/promote", json.dumps({"seg": 0, "take": 2}).encode())[1]["ok"]
        assert np.array_equal(read(cur), base) and scriptguard.read_meta(vdir, "seg_000")

        # 10. The card's text changed after the first part was read: a pickup cannot vouch for
        #     the words before the cut, so the take stays marked until he approves it.
        script["segments"][0]["text"] = "A changed first line. The second line is the one he flubs."
        (pdir / "script.json").write_text(json.dumps(script))
        b.card()
        assert b.call(f"/save?seg=0&cut={c[1]['t']}&len=0.5", webm(pickup))[1]["ok"]
        assert "recorded against older card text" in b.card()["needs"], b.card()["needs"]

        # 11. An ordinary save still replaces the take and archives the old one. Whisper gives
        #     text only this time: the last take's word times are not reused, and no transcript
        #     is coming, so there is no highlight ("none") rather than a stale one.
        WORDS[0] = False
        prev = read(cur)
        assert b.call("/save?seg=0", webm(audio(("r", .5), ("w", 2.0))))[1]["ok"]
        near(sf.info(str(cur)).duration, 2.5)
        last = max(int(p.name.split("take")[1][:-4]) for p in vdir.glob("seg_000.take*.wav"))
        assert np.array_equal(read(vdir / f"seg_000.take{last}.wav"), prev)
        assert b.card()["needs"] == []
        b.checked()
        p = b.call("/pauses?seg=0")[1]
        assert p["words"] == "none" and not any("char" in x for x in p["candidates"]), p

        # 12. F waits on one card's word times, so asking for its cuts moves it to the front of
        #     the drift queue, ahead of a card queued before it.
        WORDS[0] = True
        GATE.clear()
        HEARD.clear()
        assert b.call("/save?seg=1", webm(audio(("r", .5), ("w", 1.5))))[1]["ok"]
        b.wait(lambda: (b.card(1)["drift"] or {}).get("status") == "running")
        assert b.call("/save?seg=2", webm(audio(("r", .5), ("w", 1.5))))[1]["ok"]
        assert b.call("/save?seg=0", webm(take))[1]["ok"]
        p = b.call("/pauses?seg=0")[1]
        assert p["words"] == "pending" and not any("char" in x for x in p["candidates"]), p
        GATE.set()
        b.checked()
        b.wait(lambda: len(HEARD) == 3)
        assert [h[0] for h in HEARD] == ["seg_001", "seg_000", "seg_002"], HEARD
        p = b.call("/pauses?seg=0")[1]
        assert p["words"] == "transcript" and p["candidates"][-1]["char"] == len("A changed first line."), p   # step 10's text

        b.call("/done", b"")
        b.thread.join(30)
    print("OK — test_booth_flub")


if __name__ == "__main__":
    sys.exit(main())
