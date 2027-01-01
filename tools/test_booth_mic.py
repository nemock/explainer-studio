#!/usr/bin/env python3
"""Both booths: which mic opens, and the header line that says which session this is.

Run:  PYTHONPATH=src ~/myenv/bin/python3.12 tools/test_booth_mic.py [--shots <dir>]

The real pages from the real servers, in headless Chromium, with the browser's device list
replaced by a fake one (a tone behind each mic). Covers: the Mac's own mic is never opened
on its own, even when it is the system default or the only one; a pick made on one booth
port is used on another; plugging in and pulling out; R with no mic records nothing.
"""
import json
import os
import socket
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ["EXPLAINER_BOOTH_NO_DRIFT"] = "1"

from playwright.sync_api import sync_playwright          # noqa: E402

from explainer2 import boothinfo, recorder               # noqa: E402
from explainer2.audiobook import booth as abooth         # noqa: E402
from explainer2.project import Project                   # noqa: E402

recorder._announce_finish = lambda *a: None
WHISPER_STARTS = []              # no booth here may load the speech model (1.7-2.5 GB each)


def _no_whisper(self):
    WHISPER_STARTS.append(threading.current_thread().name)
    raise RuntimeError("test_booth_mic must not load whisper")


recorder._Whisper._start = _no_whisper
SHOTS = Path(sys.argv[sys.argv.index("--shots") + 1]) if "--shots" in sys.argv else None

IMAC = "iMac Microphone (Built-in)"
TEAMS = "Microsoft Teams Audio Device (Virtual)"
MOTIV = "MOTIV Mix Virtual (Virtual)"
MAONO = "Maono Wireless Mic RX (352f:0107)"
SHURE = "Shure MV7 (14ed:1012)"
OTHER = "Yeti Stereo Microphone (b58e:9e84)"

FAKE = """
(() => {
  const md = navigator.mediaDevices; let labels = %s; window.__opened = [];
  // ids are different on every origin, as in Chrome
  const id = l => 'id-' + location.port + '-' + l;
  // Chrome lists an alias for the system default first
  const devs = () => (labels.length ? [{ kind:'audioinput', deviceId:'default', label:'Default - ' + labels[0] }] : [])
    .concat(labels.map(l => ({ kind:'audioinput', deviceId:id(l), label:l })));
  md.enumerateDevices = async () => devs();
  const live = [];
  md.getUserMedia = async c => {
    const want = c.audio && c.audio.deviceId && c.audio.deviceId.exact;
    const l = want ? labels.find(x => id(x) === want) : labels[0];
    if (!l) throw new DOMException('gone', 'OverconstrainedError');
    window.__opened.push(l);
    const ctx = new AudioContext(), o = ctx.createOscillator(), d = ctx.createMediaStreamDestination();
    o.connect(d); o.start();
    const t = d.stream.getAudioTracks()[0], gs = t.getSettings.bind(t);
    t.getSettings = () => ({ ...gs(), deviceId: want || 'default' });
    Object.defineProperty(t, 'label', { value: l });
    live.push([l, t]);
    return d.stream;
  };
  window.__plug = next => {
    live.filter(([l]) => !next.includes(l)).forEach(([, t]) => { t.stop(); t.dispatchEvent(new Event('ended')); });
    labels = next; md.dispatchEvent(new Event('devicechange'));
  };
})()
"""


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def up(port):
    for _ in range(200):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2).read()
            return port
        except OSError:
            time.sleep(0.05)
    raise AssertionError("booth did not start")


def video_booth(d, title="A title with <b>&amp; \"quotes\"", **data):
    d.mkdir(parents=True)
    (d / "voiceover").mkdir()
    (d / "project.json").write_text(json.dumps({"title": title, "content_type": "short", **data}))
    (d / "script.json").write_text(json.dumps(
        {"segments": [{"id": i, "slide": f"s{i}", "text": f"Card number {i} says this."} for i in range(2)]}))
    port = free_port()
    os.environ["EXPLAINER_RECORDER_PORT"] = str(port)
    threading.Thread(target=recorder.run, args=(Project.load(d), False), daemon=True).start()
    return up(port)


def audiobook_booth(d):
    d.mkdir()
    (d / "book.json").write_text(json.dumps({"title": "A Book", "script": "script.json"}))
    (d / "script.json").write_text(json.dumps({"sections": [{"id": "CH01", "title": "One", "passages": [
        {"id": "CH01-01", "text": "Read this aloud.", "words": 3, "est_seconds": 2}]}]}))
    abooth.PORT = free_port()
    threading.Thread(target=abooth.run, args=(d, False), daemon=True).start()
    return up(abooth.PORT)


def describe_cases(ws):
    def d(rel, **data):
        p = ws / rel
        p.mkdir(parents=True)
        deck = data.pop("deck", None)
        if deck:
            (p / "deck.json").write_text(json.dumps({"title": deck}))
        return boothinfo.describe(p, data)

    x = d("Robot Roundup/outputs/2026-12-16_rrp-2026-12-16", title="Robot Roundup — 2026-12-16",
          content_type="short", deck="Robot Roundup: Spot and Veho")
    assert (x["kind"], x["detail"], x["date"], x["title"], x["dated"]) == \
        ("Wednesday show", "Robot Roundup", "2026-12-16", "Spot and Veho", True), x
    x = d("ig_carousel/outputs/2026-12-17_annas", title="Anna's Archive", content_type="short")
    assert (x["kind"], x["date"], x["title"], x["dated"]) == ("Daily tip", "2026-12-17", "Anna's Archive", True), x
    x = d("explainer-content/projects/2026-10-26_78_s1", title="S-1", content_type="deepdive", number=78)
    assert (x["kind"], x["title"], x["dated"]) == ("Deep dive #78", "S-1", False), x
    x = d("Product_Manager_Guide/module-09", title="Money", content_type="masterclass",
          series={"title": "The PM Guide", "episode": 9, "episodes_total": 14})
    assert (x["kind"], x["detail"], x["date"]) == ("Episode 9 of 14", "The PM Guide", ""), x
    x = d("ISO_14971_Masterclass/module-12", title="Post-Market", content_type="masterclass")
    assert (x["kind"], x["detail"]) == ("Module 12", "ISO 14971 Masterclass"), x
    x = d("Somewhere/new", content_type="nope")
    assert (x["kind"], x["title"]) == ("Video", "new"), x
    print("session line: shows, daily tip, deep dive, series, module, unknown: ok")


def main():
    tmp = Path(tempfile.mkdtemp(prefix="booth_mic_"))
    boothinfo.WORKSPACE = (tmp / "ws").resolve()
    boothinfo.MIC_FILE = tmp / "state" / "booth_mic.json"
    describe_cases(boothinfo.WORKSPACE)

    with sync_playwright() as p:
        br = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])

        def page(port, labels, w=1440):
            pg = br.new_context(viewport={"width": w, "height": 860}).new_page()
            pg.errors = []
            pg.on("pageerror", lambda e: pg.errors.append(str(e)))
            pg.add_init_script(FAKE % json.dumps(labels))
            pg.goto(f"http://127.0.0.1:{port}/")
            pg.wait_for_function("document.querySelector('#micSel,#mic').options.length && (micLive() || document.querySelector('#micWarn.on'))")
            return pg

        shown = "(document.querySelector('#micSel,#mic').selectedOptions[0] || {}).textContent"
        warn = "document.querySelector('#micWarn.on') ? document.querySelector('#micWarn').textContent : ''"
        opened = "micLive() && micLive().label"

        def settle(pg, want):
            pg.wait_for_function(f"({opened} || null) === {json.dumps(want)}", timeout=6000)
            pg.evaluate("micJob.then(() => {})")      # the warning clears just after the mic opens

        def shot(pg, name):
            if SHOTS:
                SHOTS.mkdir(parents=True, exist_ok=True)
                pg.screenshot(path=str(SHOTS / f"{name}.png"))

        tip = video_booth(tmp / "ws/ig_carousel/outputs/2026-12-17_tip")
        dive = video_booth(tmp / "ws/explainer-content/projects/2026-12-15_89_x", title="OpenAI says it proved Beal's conjecture: what that means",
                           content_type="deepdive", number=89)
        book = audiobook_booth(tmp / "book")

        for port, kind in ((tip, "video"), (book, "audiobook")):
            everything = [IMAC, TEAMS, MOTIV, OTHER, SHURE, MAONO]
            for have, want in ((everything, MAONO), (everything[:-1], SHURE), (everything[:-2], OTHER)):
                pg = page(port, have)
                settle(pg, want)
                assert pg.evaluate(shown) == want and not pg.evaluate(warn), (kind, pg.evaluate(shown), pg.evaluate(warn))
                assert pg.evaluate("__opened") == [want], pg.evaluate("__opened")
                assert not pg.errors, pg.errors
                pg.context.close()
            # nothing but the Mac's mic and virtual devices: open nothing, say so, then follow the plug
            pg = page(port, [IMAC, TEAMS, MOTIV])
            assert pg.evaluate("__opened") == [] and "No studio mic" in pg.evaluate(warn)
            assert pg.evaluate(shown) == "no studio mic"
            shot(pg, f"{kind}_no_mic")
            pg.evaluate("l => __plug(l)", [IMAC, MAONO])
            settle(pg, MAONO)
            assert not pg.evaluate(warn)
            pg.evaluate("l => __plug(l)", [IMAC])
            pg.wait_for_function("document.querySelector('#micWarn.on')")
            assert IMAC not in pg.evaluate("__opened")
            # the Mac's mic by hand: works, warned about, not remembered, given up for a studio mic
            pg.select_option("#micSel,#mic", label=IMAC)
            settle(pg, IMAC)
            pg.wait_for_function("document.querySelector('#micWarn').textContent.includes('built-in')")
            assert boothinfo.load_mic(kind) == ""
            pg.evaluate("l => __plug(l)", [IMAC, SHURE])
            settle(pg, SHURE)
            assert not pg.errors, pg.errors
            pg.context.close()
            print(f"{kind} booth: picks the studio mic, never the Mac's, follows the plug: ok")

        # a pick on one port is the default on another port, though the ids differ
        pg = page(tip, [IMAC, SHURE, MAONO])
        settle(pg, MAONO)
        pg.select_option("#micSel", label=SHURE)
        settle(pg, SHURE)
        for _ in range(100):
            if boothinfo.load_mic("video"):
                break
            time.sleep(0.02)
        assert boothinfo.load_mic("video") == "Shure MV7", boothinfo.load_mic("video")
        pg.context.close()
        pg = page(dive, [IMAC, SHURE, MAONO])
        settle(pg, SHURE)
        pg.context.close()
        pg = page(book, [IMAC, SHURE, MAONO])
        settle(pg, MAONO)                       # the book keeps its own pick
        pg.context.close()
        print("a pick on one booth's port is used on the next: ok")

        # R with no mic must not pretend to record; pulling the mic mid-take ends and saves the take
        pg = page(tip, [IMAC])
        pg.keyboard.press("Tab")
        pg.evaluate("startRec(0)")
        pg.wait_for_timeout(300)
        assert pg.evaluate("activeId") is None
        assert not list((tmp / "ws/ig_carousel/outputs/2026-12-17_tip/voiceover").glob("*.w*"))
        pg.evaluate("l => __plug(l)", [IMAC, MAONO])
        settle(pg, MAONO)
        pg.evaluate("startRec(0)")
        pg.wait_for_function("activeId === 0")
        shot(pg, "video_focus")
        pg.wait_for_timeout(900)
        pg.evaluate("l => __plug(l)", [IMAC])
        pg.wait_for_function("activeId === null && savingId === null && segs[0].recorded", timeout=15000)
        pg.wait_for_function("document.querySelector('#micWarn.on')")
        assert IMAC not in pg.evaluate("__opened")
        assert not pg.errors, pg.errors
        pg.context.close()
        pg = page(book, [IMAC, MAONO])
        pg.click("tr.sec")
        pg.wait_for_function("mode === 'idle' && sec")
        pg.evaluate("startRec()")
        pg.wait_for_function("mode === 'recording'")
        pg.wait_for_timeout(900)
        pg.evaluate("l => __plug(l)", [IMAC])
        pg.wait_for_function("mode === 'idle' && document.querySelector('#micWarn.on')", timeout=15000)
        pg.evaluate("startRec()")
        pg.wait_for_timeout(300)
        assert pg.evaluate("mode") == "idle"
        assert not pg.errors, pg.errors
        pg.context.close()
        print("no mic records nothing; a mic pulled mid-take ends the take: ok")

        pg = page(dive, [MAONO])
        line = pg.inner_text("body > .ident")
        assert line.startswith("Deep dive #89") and "started Tue, Dec 15" in line, line
        assert pg.title().startswith("Deep dive #89: OpenAI"), pg.title()
        shot(pg, "video_list")
        pg.context.close()
        pg = page(tip, [MAONO], w=1000)
        assert "Daily tip" in pg.inner_text("body > .ident") and "Thu, Dec 17" in pg.inner_text("body > .ident")
        assert '<b>&amp; "quotes"' in pg.inner_text("body > .ident"), pg.inner_text("body > .ident")
        assert pg.title().startswith("Daily tip, Thu, Dec 17: "), pg.title()
        shot(pg, "video_narrow")
        pg.context.close()
        pg = page(book, [MAONO])
        assert pg.inner_text(".ident").startswith("Audiobook"), pg.inner_text(".ident")
        shot(pg, "audiobook")
        pg.context.close()
        br.close()
        # the launcher recognizes a project's booth by its raw title in the page
        html = urllib.request.urlopen(f"http://127.0.0.1:{dive}/").read().decode()
        assert "OpenAI says it proved Beal's conjecture: what that means" in html and "{{" not in html
        print("header line and tab names: ok")
    assert not WHISPER_STARTS, f"a booth tried to load whisper {len(WHISPER_STARTS)} times"
    print("no speech model loaded: ok")
    print("ALL OK")


if __name__ == "__main__":
    main()
