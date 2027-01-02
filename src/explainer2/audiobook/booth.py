"""Audiobook booth server. `explainer2 book record <dir>` serves a local page on the
same fixed port as the video booth (8765, so Chrome keeps its mic grant) and keeps
running until Finish session or a signal. `--detach` starts it under caffeinate in a
new session, like tools/launch_booth.py does for the video booth.

Every request that changes anything writes to disk before it answers, so a session can
stop at any moment and the next one opens where it left off."""
import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .. import boothinfo
from . import flags as flagmod
from .project import SR, STATES, Book, text_hash, wav_bytes

ASSETS = Path(__file__).resolve().parent.parent / "assets"
PORT = int(os.environ.get("EXPLAINER_RECORDER_PORT", "8765"))


def summary(book):
    out = []
    for s in book.sections():
        st = book.state(s["id"])
        words = sum(p.get("words", 0) for p in s["passages"])
        stale = bool(st.get("text_sha256")) and st["text_sha256"] != text_hash(book.section_text(s["id"]))
        out.append({"id": s["id"], "title": s.get("title", s["id"]), "words": words,
                    "est_seconds": sum(p.get("est_seconds", 0) for p in s["passages"]),
                    "passages": len(s["passages"]), "state": st.get("state", "not_started"),
                    "dur": book.duration(s["id"]) if (book.root / "chapters" / s["id"]).exists() else 0,
                    "stale": stale,
                    "at_last": bool(s["passages"]) and st.get("passage") == s["passages"][-1]["id"],
                    "quality": ((st.get("qc") or {}).get("section") or {}).get("level"),
                    "flags": flagmod.open_count(book, s["id"])})
    return out


def run(root, open_browser=True):
    book = Book(root)
    lock = threading.Lock()
    from .align import Aligner
    aligner = Aligner(book)
    html = (ASSETS / "audiobook_booth.html").read_text().replace(
        "{{BOOTH_MIC_JS}}", (ASSETS / "booth_mic.js").read_text())
    worklet = (ASSETS / "audiobook_worklet.js").read_text()
    done = {"v": False}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json"):
            data = body if isinstance(body, (bytes, bytearray)) else (
                body.encode() if isinstance(body, str) else json.dumps(body).encode())
            try:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def _q(self, k, d=None):
            return parse_qs(urlparse(self.path).query).get(k, [d])[0]

        def _body(self):
            return self.rfile.read(int(self.headers.get("Content-Length", 0) or 0))

        def _json(self):
            b = self._body()
            return json.loads(b) if b else {}

        def do_GET(self):
            p = urlparse(self.path).path
            try:
                if p == "/":
                    return self._send(200, html.replace("{{TITLE}}", book.meta.get("title") or "Audiobook"),
                                      "text/html; charset=utf-8")
                if p == "/worklet.js":
                    return self._send(200, worklet, "application/javascript")
                if p == "/mic":
                    return self._send(200, {"label": boothinfo.load_mic("audiobook")})
                if p == "/api/book":
                    with lock:
                        book.reload()
                        return self._send(200, {"title": book.meta.get("title"), "sr": SR,
                                                "roomtone": _read(book.root / "roomtone.json"),
                                                "sections": summary(book)})
                sid = self._q("id")
                if p == "/api/section":
                    with lock:
                        book.reload()
                        s = book.section(sid)
                        if not s:
                            return self._send(404, {"error": "no such section"})
                        st = book.state(sid)
                        ents = book.entries(sid)
                        return self._send(200, {
                            "id": sid, "title": s.get("title", sid), "passages": s["passages"],
                            "state": st, "dur": book.duration(sid),
                            "edl": [{k: e[k] for k in ("seg", "in", "len", "start")} for e in ents]})
                if p == "/api/audio":
                    t0, t1 = float(self._q("t0", 0)), float(self._q("t1", 0))
                    x = book.read_range(sid, t0, t1)
                    return self._send(200, wav_bytes(x), "audio/wav")
                if p == "/api/peaks":
                    t0, t1 = float(self._q("t0", 0)), float(self._q("t1", 0))
                    return self._send(200, {"t0": t0, "t1": t1,
                                            "peaks": book.peaks(sid, t0, t1, int(self._q("n", 600)))})
                if p == "/api/qc":
                    return self._send(200, book.qc(sid))
                if p == "/api/align":
                    with lock:
                        return self._send(200, aligner.result(sid))
                if p == "/api/pauses":
                    return self._send(200, {"candidates": book.pauses(sid, float(self._q("t")))})
                if p == "/api/flags":           # read from disk each time: a review can add them live
                    with lock:
                        book.reload()
                        r = aligner.result(sid)
                        return self._send(200, {"flags": flagmod.resolve(book, sid, r["words"], r["starts"]),
                                                "pending": r["pending"]})
                if p == "/api/locate":          # where script words are in the recording, and the cuts to replace them
                    with lock:
                        return self._send(200, aligner.locate(sid, int(self._q("p")), int(self._q("w0")),
                                                              int(self._q("w1"))))
                if p == "/api/passage_cut":      # cut point to re-record from a passage's start
                    with lock:
                        return self._send(200, aligner.passage_cut(sid, int(self._q("p"))))
                if p == "/api/missing":         # where words that aren't in the recording belong
                    with lock:
                        return self._send(200, aligner.missing(sid, int(self._q("p")), int(self._q("w0", 0)),
                                                               int(self._q("w1", -1))))
                if p == "/api/readto":
                    ts = [float(x) for x in (self._q("t") or "").split(",") if x]
                    with lock:
                        return self._send(200, aligner.readto(sid, ts))
                return self._send(404, {"error": "not found"})
            except Exception as e:                     # noqa: BLE001 - report, never die
                return self._send(500, {"error": repr(e)})

        def do_POST(self):
            p = urlparse(self.path).path
            sid = self._q("id")
            try:
                if p == "/mic":
                    boothinfo.save_mic("audiobook", self._json()["label"])
                    return self._send(200, {"ok": True})
                with lock:
                    if p == "/api/seg/start":
                        # one take at a time: a take of this section still open never got
                        # its stop (two starts a second apart, APPX 2027-01-01). Close it
                        # the normal way, so it is trimmed, transcribed and not waited on.
                        for s2, g2 in [o for o in aligner.open if o[0] == sid]:
                            book.stop(sid, g2)
                            aligner.open.discard((s2, g2))
                            aligner.want(sid, [g2])
                        seg = book.new_segment(sid, int(self._q("sr", SR)))
                        aligner.open.add((sid, seg))
                        return self._send(200, {"seg": seg})
                    if p == "/api/seg/chunk":
                        d = book.append(sid, self._q("seg"), self._body())
                        return self._send(200, {"seg_dur": round(d, 3)})
                    if p == "/api/seg/stop":
                        seg = self._q("seg")
                        dur = book.stop(sid, seg)
                        aligner.open.discard((sid, seg))
                        aligner.want(sid, [seg], first=True)
                        q = book.qc(sid, seg)
                        book.set_state(sid, qc=q)
                        take = next(({"start": e["start"], "len": e["len"]} for e in book.entries(sid)
                                     if e["seg"] == seg), None)
                        return self._send(200, {"dur": dur, "qc": q, "take": take})
                    if p == "/api/replace":
                        b = self._json()
                        if b.get("cancel"):
                            book.cancel_replace(sid)
                        else:
                            book.begin_replace(sid, float(b["a"]), float(b["b"]), float(b["lead"]), float(b["tail"]))
                        return self._send(200, {"ok": True})
                    if p == "/api/flags":
                        b = self._json()
                        if b.get("op") == "clear":
                            return self._send(200, {"ok": flagmod.clear(book, sid, b["fid"], b.get("how", "ok"))})
                        return self._send(400, {"error": "op must be clear"})
                    if p == "/api/punch":
                        b = self._json()
                        return self._send(200, {"dur": book.punch(sid, float(b["t"]), float(b["len"]))})
                    if p == "/api/undo" and self._q("peek"):
                        why, secs = book.undo_preview(sid)
                        return self._send(200, {"why": why, "removes": round(secs, 2)})
                    if p == "/api/restart":
                        first = book.start_over(sid)
                        return self._send(200, {"dur": book.duration(sid), "passage": first})
                    if p in ("/api/undo", "/api/redo"):
                        why = book.undo(sid) if p == "/api/undo" else book.redo(sid)
                        # where the recording now ends, by the transcript; the passage a take
                        # was tagged with only when the transcript isn't ready. Older takes have
                        # no tag, and falling back to the first passage said "CH02-001" for a
                        # recording that ended in CH02-011 (2027-01-01).
                        rp = aligner.end_passage(sid)      # (this handler already holds the lock)
                        rp = rp or book.resume_passage(sid) or book.state(sid).get("passage")
                        if why:
                            book.set_state(sid, passage=rp or book.section(sid)["passages"][0]["id"],
                                           qc=book.qc(sid))
                        return self._send(200, {"done": why, "dur": book.duration(sid), "passage": rp,
                                                "can_undo": book.undo_preview(sid)[0] is not None,
                                                "can_redo": (book.sdir(sid) / "edl_redo.jsonl").exists()
                                                and bool((book.sdir(sid) / "edl_redo.jsonl").read_text().strip())})
                    if p == "/api/passage":
                        b = self._json()
                        book.set_state(sid, passage=b.get("passage"))
                        return self._send(200, {"ok": True})
                    if p == "/api/state":
                        b = self._json()
                        new = b.get("state")
                        if new not in STATES:
                            return self._send(400, {"error": f"state must be one of {STATES}"})
                        kw = {"state": new}
                        if new == "recorded":   # stamp the text this audio was read against
                            kw["text_sha256"] = text_hash(book.section_text(sid))
                            kw["recorded_dur"] = book.duration(sid)
                        return self._send(200, book.set_state(sid, **kw))
                    if p == "/api/roomtone":
                        return self._send(200, book.save_roomtone(self._body()))
                    if p == "/api/done":
                        done["v"] = True
                        return self._send(200, {"ok": True})
                return self._send(404, {"error": "not found"})
            except Exception as e:                     # noqa: BLE001
                return self._send(500, {"error": repr(e)})

    try:
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    except OSError as e:
        raise RuntimeError(f"port {PORT} is busy ({e}). Is the video booth or another audiobook "
                           f"booth open? Close it first; the port stays fixed so Chrome keeps the mic grant.")
    url = f"http://127.0.0.1:{PORT}/"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(f"AUDIOBOOK BOOTH READY -> {url}  ({book.root})", flush=True)
    if open_browser:
        from ..boothwindow import open_booth_tab   # the booth's own Chrome window
        open_booth_tab(url)
    try:
        while not done["v"]:
            time.sleep(0.3)
    except KeyboardInterrupt:
        pass
    time.sleep(0.3)
    srv.shutdown()
    srv.server_close()
    print("AUDIOBOOK BOOTH CLOSED", flush=True)


def detach(root, open_browser=True):
    """Start the booth detached and caffeinated so it outlives the shell that opened it."""
    root = Path(root).resolve()
    logp = root / "booth.log"
    start_at = logp.stat().st_size if logp.exists() else 0
    log = open(logp, "a")
    cmd = ["/usr/bin/caffeinate", "-ims", sys.executable, "-m", "explainer2.cli", "book", "record", str(root)]
    if not open_browser:
        cmd.append("--no-open")
    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2]) + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                            start_new_session=True, env=env, cwd=str(root))
    for _ in range(60):
        time.sleep(0.25)
        with open(logp) as fh:
            fh.seek(start_at)
            new = fh.read()
        if "AUDIOBOOK BOOTH READY" in new:
            print(f"booth running (pid {proc.pid}) -> http://127.0.0.1:{PORT}/")
            return proc.pid
        if proc.poll() is not None:
            break
    print("booth did not come up; see", root / "booth.log")
    return None


def _read(p):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return None
