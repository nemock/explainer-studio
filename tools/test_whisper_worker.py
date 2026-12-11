#!/usr/bin/env python3
"""The booth's whisper child stays loaded, and still cannot hang or crash the booth.

Run:  PYTHONPATH=src ~/myenv/bin/python3.12 tools/test_whisper_worker.py

A stand-in worker speaks the same one-line protocol as whisper_worker.py, so no model loads:
it answers with the file name, hangs on "hang", dies on "die" and reports an error on "bad".
"""
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from explainer2 import recorder             # noqa: E402

FAKE = r'''
import json, sys, time
for line in sys.stdin:
    w = json.loads(line).get("wav", "")
    if w == "hang":
        time.sleep(600)
    if w == "die":
        sys.stderr.write("worker fell over\n"); sys.exit(3)
    ans = {"error": "ValueError: unreadable"} if w == "bad" else {"text": f" said {w} ", "words": [[w, 0.0, 0.5]]}
    print(json.dumps(ans), flush=True)
'''


def main():
    with tempfile.TemporaryDirectory() as td:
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
    print("OK — test_whisper_worker")


if __name__ == "__main__":
    sys.exit(main())
