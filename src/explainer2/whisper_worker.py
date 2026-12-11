"""Whisper, kept loaded: the child process behind recorder._transcribe_isolated.

Reads one JSON request per line on stdin, {"wav": path, "model": repo} (or {"warm": repo} to
load the model and transcribe nothing), and answers each with
one JSON line on stdout: {"text": str, "words": [[word, start, end], ...]} or {"error": str}.
mlx_whisper caches the model it last loaded, so only the first take pays for loading it
(44 s on a busy machine against 4.8 s warm, for a 34 s take on 2026-12-11). Exits when stdin closes, so
it never outlives the booth. Run standalone; imports nothing from explainer2.
"""
import json
import os
import sys


def main():
    out = os.fdopen(os.dup(1), "w")      # answers only: anything a library prints goes to stderr
    os.dup2(2, 1)
    import mlx.core as mx
    import mlx_whisper
    for line in sys.stdin:
        try:
            req = json.loads(line)
            if "warm" in req:
                # load the model and run the word-timing path once, on 30 s of faint noise:
                # warming on silence skipped word timing, and the first F took 11 s instead of 5-8
                import numpy as np
                noise = np.random.default_rng(0).normal(0, 0.01, 16000 * 30).astype(np.float32)
                mlx_whisper.transcribe(noise, path_or_hf_repo=req["warm"], word_timestamps=True)
                out.write(json.dumps({"text": "", "words": []}) + "\n")
                out.flush()
                mx.clear_cache()
                continue
            r = mlx_whisper.transcribe(req["wav"], path_or_hf_repo=req["model"], word_timestamps=True)
            ans = {"text": r["text"], "words": [[w["word"], w["start"], w["end"]]
                                                for s in r.get("segments", []) for w in s.get("words", [])]}
        except Exception as e:           # one bad file must not take the loaded model with it
            ans = {"error": f"{type(e).__name__}: {e}"[:300]}
        out.write(json.dumps(ans) + "\n")
        out.flush()
        mx.clear_cache()                 # keep the weights, hand back this take's scratch buffers


if __name__ == "__main__":
    main()
