#!/usr/bin/env python3
"""launch_booth.py --stop <project> finds its booth when the path has spaces, and stops only that one.

Run:  PYTHONPATH=src ~/myenv/bin/python3.12 tools/test_launch_booth_stop.py

Three real booths on throwaway projects, on free ports outside the booth pool, so a booth
that is open for recording is never looked at. Two share the first word of their folder
name ("The Teardown", "The Other Show"), which is what the old split() reduced both to.
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import launch_booth as lb                                # noqa: E402

RUN = "/usr/bin/python3 -m explainer2.cli "
for cmd, want in [
    (RUN + "record /w/plain --no-open", "/w/plain"),
    (RUN + "record /w/The Teardown/out/2026-01-01_x --no-open", "/w/The Teardown/out/2026-01-01_x"),
    (RUN + "record /w/on the record show/x", "/w/on the record show/x"),
    (RUN + "record --no-open /w/Monday MedTech/x", "/w/Monday MedTech/x"),
    (RUN + "book record /w/My Audiobook --no-open", "/w/My Audiobook"),
    (RUN + "render /w/record x", None),
    ("/usr/bin/python3 daily_beats/server.py record /w/x", None),
    ("", None),
]:
    assert lb._recorded_path(cmd) == want, (cmd, lb._recorded_path(cmd))


def free_port():
    while True:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            p = s.getsockname()[1]
        if p not in range(lb.BASE_PORT, lb.BASE_PORT + lb.NUM_PORTS):
            return p


def up(port):
    try:
        return urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2).status == 200
    except OSError:
        return False


def until(what, ok):
    for _ in range(80):
        if ok():
            return
        time.sleep(0.25)
    raise AssertionError(what)


with tempfile.TemporaryDirectory() as tmp:
    procs, booths = [], {}
    try:
        for name in ("The Teardown/2026-01-01_a", "The Other Show/2026-01-01_b", "plain/2026-01-01_c"):
            proj = Path(tmp).resolve() / name
            (proj / "work").mkdir(parents=True)
            (proj / "voiceover").mkdir()
            (proj / "project.json").write_text(json.dumps({"title": name}))
            (proj / "script.json").write_text(json.dumps({"version": 2, "segments": [{"id": 0, "slide": 0, "text": "One line."}]}))
            port = free_port()
            env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), EXPLAINER_RECORDER_PORT=str(port),
                       EXPLAINER_BOOTH_NO_DRIFT="1")
            procs.append(subprocess.Popen([sys.executable, "-m", "explainer2.cli", "record", str(proj), "--no-open"],
                                          env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
            until(f"{name} did not start", lambda: up(port))
            booths[proj] = port
        lb.ALL_PORTS = list(booths.values())              # never the real pool
        a, b, c = booths
        assert [lb._booth_project(p) for p in booths.values()] == [a, b, c]
        assert lb._port_occupant(booths[a]) == (True, f"another booth ({a.name})")
        lb.stop(a.parent)                                 # not a booth: nothing may stop
        assert all(up(p) for p in booths.values())
        lb.stop(a)
        until("the named booth did not stop", lambda: not up(booths[a]))
        assert up(booths[b]) and up(booths[c]), "another booth was stopped"
        lb.stop(c)
        until("the plain booth did not stop", lambda: not up(booths[c]))
        assert up(booths[b])
    finally:
        for p in procs:
            p.terminate()
        for p in procs:
            p.wait(10)
print("launch_booth --stop: ok")
