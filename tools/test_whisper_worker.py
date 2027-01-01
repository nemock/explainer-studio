#!/usr/bin/env python3
"""The booth's whisper child stays loaded, and still cannot hang or crash the booth.

Run:  PYTHONPATH=src ~/myenv/bin/python3.12 tools/test_whisper_worker.py

A stand-in worker speaks the same one-line protocol as whisper_worker.py, so no model loads:
it answers with the file name, hangs on "hang", dies on "die" and reports an error on "bad".
Two stand-ins alive at once is a failure: only one booth on the Mac may hold the model.
"""
import fcntl
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from explainer2 import recorder             # noqa: E402

FAKE = r'''
import fcntl, json, sys, time
only = open(__file__ + ".alive", "a")
try:
    fcntl.flock(only, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    sys.exit("TWO MODELS LOADED AT ONCE")
for line in sys.stdin:
    w = json.loads(line).get("wav", "")
    if w == "hang":
        time.sleep(600)
    if w.startswith("slow"):
        time.sleep(0.3)
    if w == "die":
        sys.stderr.write("worker fell over\n"); sys.exit(3)
    ans = {"error": "ValueError: unreadable"} if w == "bad" else {"text": f" said {w} ", "words": [[w, 0.0, 0.5]]}
    print(json.dumps(ans), flush=True)
'''


OTHER_PROCESS = r"""
import sys
sys.path.insert(0, sys.argv[1])
from explainer2 import recorder
recorder.WHISPER_SLOTFILE = sys.argv[2]
w = recorder.WHISPER
w.cmd = [sys.executable, sys.argv[3]]
print(w.ask({"wav": "other"}, 10)["text"], flush=True)
sys.stdin.read()                 # keep the model until the test closes stdin
"""


def one_at_a_time(fake):
    """Separate booths (each its own _Whisper, the last one its own process) share one slot."""
    def booth():
        b = recorder._Whisper()
        b.cmd = [sys.executable, str(fake)]
        return b
    a, b = booth(), booth()
    say = lambda w, name: w.ask({"wav": name, "model": "m"}, 10)["text"].strip()
    recorder.WHISPER_YIELD_IDLE_S = 0.5

    # a warm-up never waits and never takes the model from another booth
    assert say(a, "a1") == "said a1"
    t0 = time.time()
    assert b.ask({"warm": "m"}, 10) == {} and time.time() - t0 < 0.5 and not b.up and a.up

    # a take gets the model from an idle booth, which takes it back when it needs it
    assert say(b, "b1") == "said b1" and b.up and not a.up
    assert say(a, "a2") == "said a2" and a.up and not b.up

    # a booth with a backlog hands over too, loses no take, and finishes its own
    recorder.WHISPER_YIELD_IDLE_S, recorder.WHISPER_YIELD_HELD_S = 60, 1
    got = []
    busy = threading.Thread(target=lambda: [got.append(say(a, f"slow{i}")) for i in range(12)])
    busy.start()
    time.sleep(0.2)
    assert say(b, "b2") == "said b2"
    assert len(got) < 12, "the other booth waited for the whole backlog"
    busy.join(60)
    assert got == [f"said slow{i}" for i in range(12)], got
    recorder.WHISPER_YIELD_IDLE_S, recorder.WHISPER_YIELD_HELD_S = 0.5, 60

    # waiting does not count as a hang; closing a booth that is waiting does not block
    assert say(a, "a3") == "said a3"
    with a.lock:                                     # a take in progress: a cannot yield
        err = []
        def waits():
            try:
                b.ask({"wav": "b3"}, 0.1)
            except Exception as e:
                err.append(e)
        t = threading.Thread(target=waits)
        t.start()
        time.sleep(1)
        assert t.is_alive() and not err, err         # past its 0.1 s timeout, still waiting
        t0 = time.time()
        b.stop()
        t.join(5)
        assert time.time() - t0 < 2 and "stopped while waiting" in str(err[0]), err

    # a render that starts while a booth waits goes first: no model loads until it is over
    assert say(a, "a5") == "said a5"
    recorder.RENDER_LOCKFILE = recorder.WHISPER_SLOTFILE + ".render"
    render = open(recorder.RENDER_LOCKFILE, "a")
    got = []
    with a.lock:
        t = threading.Thread(target=lambda: got.append(say(b, "b4")))
        t.start()
        time.sleep(0.5)
        fcntl.flock(render, fcntl.LOCK_EX)
    time.sleep(3)
    assert not a.up and not b.up and not got, "a model loaded during a render"
    render.close()
    t.join(10)
    assert got == ["said b4"], got

    # a booth in another process counts, and one that is killed gives the slot up
    a.stop()
    p = subprocess.Popen([sys.executable, "-c", OTHER_PROCESS, str(ROOT / "src"), recorder.WHISPER_SLOTFILE, str(fake)],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "said other"
    assert a.ask({"warm": "m"}, 10) == {} and not a.up
    assert say(a, "a4") == "said a4"                 # handed over by the other process
    a.stop()
    p.stdin.close()
    p.wait(10)
    b.stop()


def main():
    with tempfile.TemporaryDirectory() as td:
        recorder.WHISPER_SLOTFILE = str(Path(td) / "slot")      # never a real booth's model
        fake = Path(td) / "fake_worker.py"
        fake.write_text(FAKE)
        w = recorder.WHISPER
        w.cmd = [sys.executable, str(fake)]
        ask = lambda name, timeout=10: recorder._transcribe_isolated(name, "m", timeout)

        # stays up between takes: one process, text and word times back as a Transcript (a str)
        t = ask("a")
        pid = w.p.pid
        assert t == "said a" and isinstance(t, str) and t.words == [["a", 0.0, 0.5]], (t, t.words)
        assert ask("b") == "said b" and w.p.pid == pid

        # a bad file is that take's error; the loaded worker carries on
        try:
            ask("bad")
            raise AssertionError("expected an error")
        except RuntimeError as e:
            assert "unreadable" in str(e)
        assert w.p.pid == pid

        # a hang costs that take only: killed at the timeout, the next take gets a new worker
        t0 = time.time()
        try:
            ask("hang", timeout=1)
            raise AssertionError("expected a timeout")
        except subprocess.TimeoutExpired:
            pass
        assert time.time() - t0 < 5 and w.p is None
        assert ask("c") == "said c" and w.p.pid != pid
        pid = w.p.pid

        # a crash is reported with what the worker said, and the next take starts afresh
        try:
            ask("die")
            raise AssertionError("expected a crash")
        except RuntimeError as e:
            assert "fell over" in str(e), e
        assert ask("d") == "said d" and w.p.pid != pid

        # replaced after WHISPER_RECYCLE takes; stop() ends it
        pid = w.p.pid
        for i in range(recorder.WHISPER_RECYCLE):
            ask(f"r{i}")
        assert w.p.pid != pid
        w.stop()
        assert not w.up
        one_at_a_time(fake)
    print("OK — test_whisper_worker")


if __name__ == "__main__":
    sys.exit(main())
