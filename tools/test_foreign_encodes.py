#!/usr/bin/env python3
"""The foreign-encode guard sees real outside encodes and not the job's own wrappers.

Run:  python3 tools/test_foreign_encodes.py

2026-12-28. `explainer2 submit -- ffmpeg ... -c:v libx264 ...` never started ffmpeg: the
guard matched the encoder's name in the command lines of the job's own python wrapper and
caffeinate, so the job waited on itself while holding the engine lock. Uses real processes.
The ffmpeg here is given an input that never arrives, so it is a live process with an
encoder on its command line that encodes nothing.
"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = os.environ.get("RENDERLOCK_SRC", str(ROOT / "src"))   # point at another copy to compare
sys.path.insert(0, SRC)
from explainer2 import renderlock                  # noqa: E402

MARK = f"foreign-test-{os.getpid()}"               # ignore any real encode on this Mac
FFMPEG = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"
ENCODE = [FFMPEG, "-v", "error", "-f", "rawvideo", "-s", "16x16", "-i", "pipe:0",
          "-metadata", f"title={MARK}", "-c:v", "libx264", "-f", "null", "-"]
PROBE = ("import json, sys; sys.path.insert(0, sys.argv[1]); "
         "from explainer2 import renderlock; print(json.dumps(renderlock.foreign_encodes()))")


def mine(found):
    return [int(pid) for pid, cmd in found if MARK in cmd]


def probe(*prefix, tail=()):
    """foreign_encodes() as seen by a separate process."""
    out = subprocess.run([*prefix, sys.executable, "-c", PROBE, SRC, *tail],
                         capture_output=True, text=True, timeout=60, check=True).stdout
    return mine(json.loads(out))


def main():
    # 1. The job's own wrappers: python under caffeinate, both with the whole ffmpeg
    #    command in their arguments, as the runner starts `exec-locked`.
    wrapped = dict(prefix=("/usr/bin/caffeinate", "-ims"), tail=["--", *ENCODE])
    assert probe(*wrapped["prefix"], tail=wrapped["tail"]) == [], "the job waited on itself"

    # 2. The session's waiting `explainer2 submit ... libx264`: outside the job's tree.
    submitter = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", *ENCODE])
    # 3. A real ffmpeg, in its own session the way childproc starts one.
    encode = subprocess.Popen(ENCODE, stdin=subprocess.PIPE, start_new_session=True)
    try:
        time.sleep(1)
        assert encode.poll() is None, "the stand-in encode did not stay up"
        assert probe() == [encode.pid], "outside encode missed, or the submitter counted"
        assert probe(*wrapped["prefix"], tail=wrapped["tail"]) == [encode.pid], \
            "a wrapped job must still see a real outside encode"
        assert mine(renderlock.foreign_encodes()) == [], "our own child is not foreign"
    finally:
        for p in (submitter, encode):
            p.kill()
            p.wait()
    assert probe() == [], "a finished encode must clear"
    print("OK — test_foreign_encodes")


if __name__ == "__main__":
    sys.exit(main())
