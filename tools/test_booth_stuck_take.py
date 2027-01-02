"""A take that never got its stop must not freeze the audiobook booth (APPX, 2027-01-01).

Two starts a second apart left the first take open; the transcriber waited on it forever and
"Finding where APPX-011 goes" never ended. Now:
  1. a new start closes a take of the same section that is still open, the normal way;
  2. the transcriber stops waiting on a take whose file stopped growing;
  3. /api/missing says what it is waiting for.

Run: PYTHONPATH=src python3 tools/test_booth_stuck_take.py
"""
import json
import os
import sys
import threading
import time
import urllib.request
from pathlib import Path

os.environ["EXPLAINER_RECORDER_PORT"] = "8797"
os.environ["EXPLAINER_BOOTH_NO_DRIFT"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_booth_missing as t  # noqa: E402
from explainer2.audiobook.align import Aligner  # noqa: E402

URL = "http://127.0.0.1:8797"


def post(q, data=b""):
    return json.loads(urllib.request.urlopen(urllib.request.Request(URL + q, data=data, method="POST")).read())


def main():
    sid = "S1"

    # 2. the transcriber gives up on a take whose file stopped growing
    book = t.fresh("stale")
    al = Aligner(book)
    seg = book.new_segment(sid)
    al.open.add((sid, seg))
    al._drop_stale()
    t.check((sid, seg) in al.open, "a take still being written was dropped")
    old = time.time() - 120
    os.utime(book.sdir(sid) / f"{seg}.wav", (old, old))
    al._drop_stale()
    t.check(not al.open, "a take that stopped growing is still waited on")

    # 1 and 3, over HTTP: start twice with no stop in between
    book = t.fresh("double")
    from explainer2.audiobook import booth
    threading.Thread(target=booth.run, args=(book.root, False), daemon=True).start()
    time.sleep(1.0)
    data, _ = t.read(t.sents(t.TEXT[0]))
    a = post(f"/api/seg/start?id={sid}&sr={t.SR}")["seg"]
    post(f"/api/seg/chunk?id={sid}&seg={a}", data[: t.SR])
    b = post(f"/api/seg/start?id={sid}&sr={t.SR}")["seg"]
    t.check(a != b, "second start reused the first take")
    post(f"/api/seg/chunk?id={sid}&seg={b}", data)
    post(f"/api/seg/stop?id={sid}&seg={b}")
    edl = json.loads((book.sdir(sid) / "edl.json").read_text())
    first = next(e for e in edl if e["seg"] == a)
    t.check("passage" in first, f"the first take was never closed: {first}")
    m = json.loads(urllib.request.urlopen(f"{URL}/api/missing?id={sid}&p=1&w0=0&w1=-1").read())
    t.check(m.get("status") != "pending", f"still waiting after both takes closed: {m}")
    post("/api/done")
    print("PASS: a take that never got its stop is closed or stopped being waited on")


if __name__ == "__main__":
    main()
