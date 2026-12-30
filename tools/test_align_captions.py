#!/usr/bin/env python3
"""Regression: a paragraph break inside a segment must not reach the caption files.

Run:  ~/myenv/bin/python3.12 tools/test_align_captions.py

align.py wrote seg["text"] into SRT/VTT cues verbatim. A blank line ends a cue, so every
paragraph after the first was lost: Cut & Bond ep6's captions.srt kept 11,640 of 16,467
words (2026-12-30). Runs the real align.run with the speech model stubbed out.
"""
import json
import sys
import tempfile
import types
from contextlib import nullcontext
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from explainer2.deepdive.captions import parse_srt      # noqa: E402
from explainer2.media import align, timelineguard       # noqa: E402

SEGS = [{"id": 0, "slide": "s000", "start": 0.0, "end": 5.0,
         "text": "Good evening.\n\nSomewhere near you\nthere is water.\n\nLet's say so."},
        {"id": 1, "slide": "s001", "start": 5.0, "end": 9.0, "text": "One plain line."}]
WANT = ["Good evening. Somewhere near you there is water. Let's say so.", "One plain line."]


class Wav:
    def __init__(self, n): self.n = n
    def size(self, d): return 1 if d == 0 else self.n
    def to(self, _): return self
    def __getitem__(self, k): return Wav(k[1].stop - k[1].start)


class Bundle:
    sample_rate = 100
    def get_model(self):
        return types.SimpleNamespace(to=lambda d: (lambda chunk: (Emission(chunk.n), None)))
    def get_tokenizer(self): return lambda words: words
    def get_aligner(self):
        return lambda _e, toks: [[types.SimpleNamespace(start=i * 10, end=i * 10 + 5)]
                                 for i in range(len(toks))]


class Emission(Wav):
    def __getitem__(self, _): return None


def main():
    d = Path(tempfile.mkdtemp(prefix="align-captions-"))
    (d / "work").mkdir()
    (d / "captions").mkdir()
    (d / "work/segments.json").write_text(json.dumps({"segments": SEGS, "duration": 9.0}))
    proj = types.SimpleNamespace(
        dir=d, work=d / "work", captions_dir=d / "captions", brand={}, fps=24, size=(1920, 1080),
        write_json=lambda p, o: Path(p).write_text(json.dumps(o)))
    torch = types.SimpleNamespace(inference_mode=nullcontext)
    ta = types.SimpleNamespace(pipelines=types.SimpleNamespace(MMS_FA=Bundle()),
                               load=lambda _p: (Wav(900), 100))
    stubs = {n: mock.DEFAULT for n in dir(timelineguard)
             if callable(getattr(timelineguard, n)) and not n.startswith("__")}
    with mock.patch.dict(sys.modules, {"torch": torch, "torchaudio": ta}), \
            mock.patch.multiple(timelineguard, **stubs):
        align.run(proj)

    srt = (d / "captions/captions.srt").read_text()
    vtt = (d / "captions/captions.vtt").read_text()
    assert [c[2] for c in parse_srt(srt)] == WANT, srt
    for name, blocks in (("srt", srt.strip().split("\n\n")), ("vtt", vtt.strip().split("\n\n")[1:])):
        assert len(blocks) == len(SEGS) and all("-->" in b for b in blocks), (name, blocks)
    print("OK: paragraph breaks stay out of captions.srt and captions.vtt")


if __name__ == "__main__":
    main()
