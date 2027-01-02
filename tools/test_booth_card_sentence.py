#!/usr/bin/env python3
"""Video booth: yellow words, and re-recording one sentence in the middle of a card.

Run:  PYTHONPATH=src ~/myenv/bin/python3.12 tools/test_booth_card_sentence.py

Synthetic speech through the real booth server over HTTP, whisper stubbed out (the helpers
are test_booth_flub's). Covers which words turn yellow and which transcript slips do not,
"Sounds fine", finding a sentence, the splice (what is outside it is untouched, the pauses
stay, the stop key's thunk does not land mid-card), a longer reading, the takes archive and
undo, a silent reading, a page that has to wait for a render, and that the render refuses the old timeline afterwards.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_booth_flub as tb                              # noqa: E402
from test_booth_flub import SR, Booth, audio, gaps, near, webm   # noqa: E402

from explainer2 import flub, recorder, wordcheck          # noqa: E402
from explainer2.media import adlib, timelineguard                # noqa: E402
from explainer2.project import Project                    # noqa: E402

TEXT = "Here is the first line. Been less frustrated lately. And this one closes the card."
SHOT = os.environ.get("BOOTH_SHOT")          # a .png path: keep pictures of the waiting page
SAID = {"text": TEXT.replace("less", "lost")}


def fake_transcribe(path, model, timeout):
    """Words where the synthetic take has them: 5 over 0.5-2.5 s, 4 over 3.1-5.1, 6 over 5.7-7.7.
    Whisper's habit is kept: each sentence's first word starts early, inside the pause."""
    t = recorder.Transcript(SAID["text"])
    ws, out, k = SAID["text"].split(), [], 0
    for n, t0 in ((5, 0.5), (4, 3.1), (6, 5.7)):
        for i in range(n):
            a = t0 + i * 2.0 / n
            out.append([ws[k], round(a - (0.6 if i == 0 and t0 > 1 else 0), 2), round(a + 2.0 / n, 2)])
            k += 1
    t.words = out
    return t


recorder._transcribe_isolated = fake_transcribe


def question_checks():
    q = lambda a, b: [(x["text"], x["heard"]) for x in wordcheck.questions(a, b)]
    assert q("Been less frustrated.", "Been lost frustrated.") == [("less", "lost")]
    assert q("It finally works today.", "It works today.") == [("finally", "")]
    # what a transcript gets wrong on a clean take stays quiet
    for a, b in (("In 2019 that is four thousand dollars.", "In 2019, that's $4,000."), ("The F-D-A said no.", "The FDA said no."),
                 ("Then Maheshwari left.", "Then Maheswari left."), ("Set up the email.", "Setup the e-mail."),
                 ("So take a peek.", "Take a peak."), ("And the one we use.", "The one we use.")):
        assert q(a, b) == [], (a, b, q(a, b))
    assert wordcheck.questions("", "x") == [] == wordcheck.questions("x", "")


def extra_checks():
    """An extra word beside a sentence goes into its cut, and only its own (the rule itself is
    test_booth_sentence_extra's)."""
    ws = "Here is the first line. Even been less frustrated lately. And this one closes the card.".split()
    words, t = [], 0.5
    for w in ws:
        words.append([w, round(t, 2), round(t + 0.3, 2)])
        t += 0.3 + (0.6 if w.endswith(".") else 0)
    with tempfile.TemporaryDirectory() as td:
        sf.write(f"{td}/a.wav", audio(("r", .5), ("w", 1.5), ("p", .6), ("w", 1.5), ("p", .6), ("w", 1.8), ("r", .5)), SR)
        one, two = (flub.locate(f"{td}/a.wav", TEXT, words, *w) for w in ((0, 4), (5, 8)))
    assert two["extra_before"] == "even" and abs(two["t0"] - 2.6) < 0.01 and two["a"] < 2.6, two
    assert "extra_after" not in one and one["left_after"] == "even" and one["b"] <= 2.6, one


def page_waits(b, flags, end_render):
    """The page on a card whose sentence cannot be placed until a render ends."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        br = p.chromium.launch()
        pg = br.new_page(viewport={"width": 1400, "height": 900})
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"http://127.0.0.1:{b.port}/")
        pg.wait_for_selector("#list .chip")
        pg.keyboard.press("Tab")
        pg.click("#fText .w.flag")
        pg.wait_for_function("document.getElementById('cutMsg').textContent.includes('A render is using the Mac')")
        assert b.card()["flags"] == flags and b.card()["drift"]["status"] == "deferred", b.card()
        assert "wait" in pg.get_attribute("#cutBar", "class") and pg.is_disabled("#fxRec") and pg.is_disabled("#fxPlay")
        for key in ("r", "Space"):
            pg.keyboard.press(key)
            assert "waiting for a render" in pg.inner_text("#fStatus").lower(), (key, pg.inner_text("#fStatus"))
            assert pg.evaluate("fix.mode") == "pick" and pg.evaluate("activeId") is None
        if SHOT:
            pg.screenshot(path=SHOT)
        pg.keyboard.press("Escape")
        pg.keyboard.press("Tab")
        pg.wait_for_selector("#waitChip.on", timeout=15000)
        assert "render running" in pg.inner_text("#waitChip").lower()
        if SHOT:
            pg.screenshot(path=SHOT.replace(".png", "_list.png"))
        pg.keyboard.press("Tab")
        pg.click("#fText .w.flag")
        pg.keyboard.press("r")
        end_render()
        pg.wait_for_selector("#cutBar.fix:not(.wait) #fxRec:enabled", timeout=60000)
        assert "ready now" in pg.inner_text("#fStatus").lower(), pg.inner_text("#fStatus")
        pg.keyboard.press("Escape")
        pg.wait_for_selector("#waitChip.on", state="hidden", timeout=15000)
        assert not errs, errs
        br.close()


def main():
    question_checks()
    extra_checks()
    with tempfile.TemporaryDirectory() as td:
        pdir = Path(td) / "2026-12-30_sentence_test"
        vdir = pdir / "voiceover"
        vdir.mkdir(parents=True)
        (pdir / "project.json").write_text(json.dumps({"title": "t", "voice_source": "operator"}))
        (pdir / "script.json").write_text(json.dumps({"segments": [{"id": 0, "slide": "s0", "text": TEXT}]}))
        cur = vdir / "seg_000.wav"
        proj = Project.load(pdir)
        b = Booth(proj)
        post = lambda p, d: b.call(p, json.dumps(d).encode())
        read = lambda p: sf.read(str(p), dtype="int16")[0]

        assert b.call("/locate?seg=0&w0=0&w1=1")[0] == 404          # nothing recorded
        take = audio(("r", 0.5), ("w", 2.0), ("p", 0.6), ("w", 2.0), ("p", 0.6), ("w", 2.0), ("r", 0.5))
        assert b.call("/save?seg=0", webm(take))[1]["ok"]
        b.checked()
        base = read(cur)

        # 1. "less" is yellow, and "Sounds fine" clears it for this take only.
        f = b.card()["flags"]
        assert [(x["w0"], x["w1"], x["text"], x["heard"]) for x in f] == [(6, 6, "less", "lost")], f
        # 2. The sentence is words 5-8. The cuts sit mid-pause although whisper put the pause
        #    inside the first word, and the yellow stays inside the sentence.
        loc = b.call("/locate?seg=0&w0=5&w1=8&m0=6&m1=6")[1]
        assert loc["status"] == "ok", loc
        near(loc["a"], 2.8); near(loc["b"], 5.4); near(loc["lead"], 0.3); near(loc["tail"], 0.3)
        assert loc["a"] < loc["m0"] < loc["m1"] < loc["b"], loc
        first, last = (b.call(f"/locate?seg=0&w0={x}&w1={y}")[1] for x, y in ((0, 4), (9, 14)))
        assert first["a"] == 0 and abs(last["b"] - len(base) / SR) < 0.03, (first, last)

        # 3. A longer reading, 1 s late off the mark, with the stop key's thunk at the end.
        timelineguard.stamp(proj)
        url = (f"/save?seg=0&cut={loc['a']}&end={loc['b']}&lead={loc['lead']}&tail={loc['tail']}&w0=5&w1=8")
        assert post("/wordok", {"seg": 0, "w0": 0, "w1": 0, "text": "Here"})[1]["ok"]      # outside the sentence
        assert post("/wordok", {"seg": 0, "w0": 6, "w1": 6, "text": "less"})[1]["ok"]      # inside it
        assert b.card()["flags"] == []
        SAID["text"] = TEXT.replace("Here", "Sheer").replace("less", "lost")
        code, r = b.call(url, webm(audio(("r", 1.0), ("w", 3.0), ("r", 0.15), ("k", 0.05), ("r", 0.05))))
        assert code == 200 and r["ok"] and r["takes"] == 3 and r["prev"], r
        j = read(cur)
        info = sf.info(str(cur))
        assert (info.samplerate, info.channels, info.subtype) == (48000, 1, "PCM_16"), info
        near(len(j) / SR, len(base) / SR + 1.0)
        na, nb, nf = round(loc["a"] * SR), round(loc["b"] * SR), int(flub.FADE_S * SR)
        assert np.array_equal(j[:na - nf], base[:na - nf]), "the card before the sentence changed"
        assert np.array_equal(j[-(len(base) - nb - nf):], base[nb + nf:]), "the card after it changed"
        assert np.abs(j).max() < 0.35 * 32768, (np.abs(j).argmax() / SR, np.abs(j).max(), "the stop key's thunk landed mid-card")
        g = [x for x in gaps(j / 32768) if 1 < x[0] < 7]
        assert len(g) == 2, g
        near(g[0][1], 0.6, 0.08); near(g[1][1], 0.6, 0.12)
        near(r["take"]["start"], loc["a"]); near(r["take"]["len"], 3.45, 0.1)    # 0.15 s of the pause came from the old take

        # 4. The new reading is checked afresh; what was cleared outside it stays cleared.
        b.checked()
        assert [x["text"] for x in b.card()["flags"]] == ["less"], b.card()["flags"]
        # 5. The old timeline no longer describes the audio, so a render without align is refused.
        assert timelineguard.fingerprint(proj)["digest"] != json.loads(timelineguard.stamp_path(proj).read_text())["digest"]
        t = {x["take"]: x for x in b.call("/takes?seg=0")[1]}
        assert t[1]["pickup"] and not t[r["prev"]]["pickup"], t

        # 6. Undo is the whole old take, back byte for byte, with what was cleared on it.
        assert post("/promote", {"seg": 0, "take": r["prev"]})[1]["ok"]
        assert np.array_equal(read(cur), base)
        b.checked()
        assert b.card()["flags"] == [], b.card()["flags"]

        # 7. Nothing said, or a span outside the take: the card keeps what it has.
        code, r = b.call(url, webm(audio(("r", 2.0), ("k", 0.05), ("r", 0.05))))
        assert code == 500 and "no voice" in r["error"], r
        code, r = b.call("/save?seg=0&cut=50&end=60&lead=.3&tail=.3&w0=5&w1=8", webm(audio(("w", 1.0))))
        assert code == 500 and np.array_equal(read(cur), base), r

        # 8. The first and the last sentence: nothing before, nothing after.
        for loc, w in ((first, "w0=0&w1=4"), (last, "w0=9&w1=14")):
            n = len(read(cur))
            code, r = b.call(f"/save?seg=0&cut={loc['a']}&end={loc['b']}&lead={loc['lead']}&tail={loc['tail']}&{w}",
                             webm(audio(("r", 1.0), ("w", 2.0), ("r", 1.0))))
            assert code == 200 and r["ok"], r
            near(len(read(cur)) / SR, n / SR, 0.12)
        # 9. Reopened while a render holds whisper off (2026-12-31): the word times saved with
        #    the transcript place a sentence at once. A project from before they were saved has
        #    to wait: the yellow stays, and the page says it is not ready instead of ignoring R.
        b.checked()
        flags = b.card()["flags"]
        assert flags
        real, recorder._render_active = recorder._render_active, lambda: True
        try:
            b2 = Booth(proj)
            assert b2.card()["flags"] == flags
            assert b2.call("/locate?seg=0&w0=6&w1=6")[1]["status"] == "ok"
            saved = proj.work / adlib.TRANSCRIPTS
            data = json.loads(saved.read_text())
            assert data["seg_000"].pop("words")
            saved.write_text(json.dumps(data))
            page_waits(Booth(proj), flags, lambda: setattr(recorder, "_render_active", real))
        finally:
            recorder._render_active = real
        # 10. An approved take has no yellow words: his ruling outranks the transcript.
        assert post("/approve", {"seg": 0, "on": True})[1]["ok"] and b.card()["flags"] == []
    print("ok: yellow words and sentence replacement in the video booth")


if __name__ == "__main__":
    main()
