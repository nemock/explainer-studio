#!/usr/bin/env python3
"""QA marks in the video booth: words a review turned yellow, and what the operator did.

Run:  PYTHONPATH=src ~/myenv/bin/python3.12 tools/test_booth_qa_marks.py

The real booth server and the real command, synthetic speech, whisper stubbed out (helpers
from test_booth_card_sentence). Covers the mark and its reason on the card, "Sounds fine",
the sentence redone, another sentence redone, Undo, a flub, a whole new take, approval, and
that words he cleared are not flagged again. BOOTH_SHOT=<file.png> keeps a picture.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_booth_card_sentence as tc                      # noqa: E402
from test_booth_flub import Booth, audio, webm             # noqa: E402

from explainer2 import qamarks                             # noqa: E402
from explainer2.project import Project                     # noqa: E402

TOOL = Path(__file__).resolve().parent / "qa_marks.py"
WHY = "the word is clipped"


def main():
    tc.SAID["text"] = tc.TEXT                              # the transcript agrees with the card
    with tempfile.TemporaryDirectory() as td:
        pdir = Path(td) / "2027-01-02 qa marks"
        (pdir / "voiceover").mkdir(parents=True)
        (pdir / "project.json").write_text(json.dumps({"title": "t", "voice_source": "operator"}))
        (pdir / "script.json").write_text(json.dumps({"segments": [{"id": 0, "slide": "s0", "text": tc.TEXT}]}))
        b = Booth(Project.load(pdir))
        post = lambda p, d: b.call(p, json.dumps(d).encode())

        def tool(*a):
            r = subprocess.run([sys.executable, str(TOOL), str(pdir), *a], capture_output=True, text=True)
            return r.returncode, r.stdout + r.stderr

        def mark(words, why=WHY):
            return tool("add", "--card", "1", "--words", words, "--why", why)

        def states():
            return [ln.split("  ")[2] for ln in tool()[1].splitlines() if ln.startswith("q")]

        def flags():
            return [(f["text"], f.get("why")) for f in b.card()["flags"]]

        def redo(w0, w1):
            loc = b.call(f"/locate?seg=0&w0={w0}&w1={w1}")[1]
            assert loc["status"] == "ok", loc
            code, r = b.call(f"/save?seg=0&cut={loc['a']}&end={loc['b']}&lead={loc['lead']}&tail={loc['tail']}"
                             f"&w0={w0}&w1={w1}", webm(audio(("r", .5), ("w", 2.0), ("r", .5))))
            assert code == 200, r
            b.checked()
            return r["prev"]

        whole = audio(("r", 0.5), ("w", 2.0), ("p", 0.6), ("w", 2.0), ("p", 0.6), ("w", 2.0), ("r", 0.5))
        assert mark("less frustrated")[0] == 2             # nothing recorded yet
        assert b.call("/save?seg=0", webm(whole))[1]["ok"]
        b.checked()
        assert flags() == [] and b.card()["needs"] == []

        # 1. Words that are not there, or there twice, are refused. A mark shows with its reason.
        for bad in ("never written", "the"):
            assert mark(bad)[0] == 2, bad
        code, out = mark("Less, FRUSTRATED")
        assert code == 0, out
        assert flags() == [("less frustrated", WHY)] and b.card()["needs"] == [WHY], b.card()
        # the card-level request the watcher writes does not say it a second time
        (pdir / "work" / "rerecord_request.json").write_text(json.dumps({"at": time.time(), "cards": {"0": "card"}}))
        assert b.card()["needs"] == [WHY]
        page(b)

        # 2. "Sounds fine" clears the mark and the card, and the same words are not flagged again.
        assert post("/wordok", {"seg": 0, "w0": 6, "w1": 7, "text": "less frustrated"})[1]["ok"]
        assert flags() == [] and b.card()["needs"] == [] and states() == ["cleared"]
        code, out = mark("been less frustrated lately")
        assert code == 2 and "sounds fine" in out, out

        # 3. Another sentence read again: an open mark outside it stays, one inside is redone.
        assert mark("first line")[0] == 0 and mark("closes the card")[0] == 0
        prev = redo(0, 4)
        assert states() == ["cleared", "redone", "open"] and flags() == [("closes the card.", WHY)], states()
        # 4. Undo brings the old take back, and its marks with it.
        assert post("/promote", {"seg": 0, "take": prev})[1]["ok"]
        b.checked()
        assert states() == ["cleared", "open", "open"]

        # 5. A flub: the words before the cut keep their marks, the ones after are redone.
        cuts = b.call("/pauses?seg=0")[1]
        assert cuts["words"] == "transcript", cuts
        c = cuts["candidates"][0]                          # the last pause
        assert b.call(f"/save?seg=0&cut={c['t']}&len={c['len']}", webm(audio(("r", .5), ("w", 2.0), ("r", .5))))[0] == 200
        b.checked()
        assert states() == ["cleared", "open", "redone"], states()

        # 6. A whole new take redoes them all, and may be marked afresh. Approval clears it.
        assert b.call("/save?seg=0", webm(whole))[1]["ok"]
        b.checked()
        assert states() == ["redone"] * 3
        assert mark("less frustrated")[0] == 0 and states()[-1] == "open"
        assert post("/approve", {"seg": 0, "on": True})[1]["ok"]
        assert flags() == [] and states()[-1] == "cleared" and mark("first line")[0] == 2

        # 7. QA and the transcript questioning the same words make one yellow run.
        m = {"text": "less frustrated", "why": WHY}
        one = qamarks.merge([{"w0": 6, "w1": 6, "text": "less", "heard": "lost"}], [m], tc.TEXT)
        assert [(f["w0"], f["w1"], f["heard"], f["why"]) for f in one] == [(6, 7, "lost", WHY)], one
    print("ok: QA marks in the video booth")


def page(b):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        br = p.chromium.launch()
        pg = br.new_page(viewport={"width": 1400, "height": 900})
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"http://127.0.0.1:{b.port}/")
        pg.wait_for_selector("#list .chip")
        pg.keyboard.press("Tab")
        assert pg.locator("#fText .w.flag").all_inner_texts() == ["less", "frustrated"]
        pg.click("#fText .w.flag")
        pg.wait_for_selector("#cutBar.fix:not(.wait) #fxOk")
        assert WHY in pg.inner_text("#cutMsg") and "QA" in pg.inner_text("#cutMsg"), pg.inner_text("#cutMsg")
        if os.environ.get("BOOTH_SHOT"):
            pg.screenshot(path=os.environ["BOOTH_SHOT"])
        assert not errs, errs
        br.close()


if __name__ == "__main__":
    main()
