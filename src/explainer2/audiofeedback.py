"""Take-quality feedback for the video recording booth, in the operator's terms.

Ported from the audiobook booth (2026-12-04). Three ideas carry over:

1. Judge what will be left after cleanup, not raw numbers. Mains hum and rumble are
   removed before anything is measured (the cleanup chain's high-pass does the same).
2. The voice level is the level of the voiced frames, not the whole-file mean, so a take
   with pauses is not called "quiet".
3. The verdict on room noise comes from running the take through the real narration
   cleanup (media/cleanup.py: high-pass, denoise, compression, loudnorm to -14 LUFS) and
   measuring the quietest half second: that is the hiss a viewer hears between phrases.

numpy, soundfile and ffmpeg only.
"""
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf

from .media import cleanup

FRAME_S = 0.05
CLEAN_GOOD = -48.0    # room after cleanup at or below this: not noticeable in a -14 LUFS video
CLEAN_BAD = -40.0     # above this the hiss is plainly audible between phrases


def hum_filter(x, sr):
    """High-pass at 90 Hz plus notches at 60/120/180 Hz (mains hum), zero phase."""
    if len(x) < 16:
        return x
    X = np.fft.rfft(x.astype(np.float64))
    f = np.fft.rfftfreq(len(x), 1 / sr)
    g = np.clip(f / 90.0, 0, 1) ** 4                     # smooth 4th-order-ish roll-off
    for h in (60, 120, 180):
        g *= 1 - np.exp(-0.5 * ((f - h) / 1.0) ** 2)     # ~2 Hz wide notch
    return np.fft.irfft(X * g, len(x)).astype(np.float32)


def frame_db(x, sr, s=FRAME_S):
    n = max(1, int(s * sr))
    m = len(x) // n
    if not m:
        return np.array([])
    fr = x[:m * n].reshape(m, n).astype(np.float64)
    return 10 * np.log10(np.mean(fr ** 2, axis=1) + 1e-12)


def _read(path):
    x, sr = sf.read(str(path), dtype="float32", always_2d=True)
    return x.mean(axis=1), sr


def room_floor(path):
    """Room-tone check: hum-filtered median level of a few seconds of silence."""
    x, sr = _read(path)
    x = hum_filter(x[int(0.5 * sr):], sr)                # skip the click of arming the mic
    d = frame_db(x, sr, 0.5)
    return float(np.median(d)) if len(d) else None


def roomtone_verdict(path):
    """The room alone can't fail a take: what counts is how far the voice sits above it,
    which each take's chip judges. Only a genuinely loud room is flagged here."""
    try:
        fl = room_floor(path)
    except Exception:
        fl = None
    if fl is None:
        return {"level": "unknown", "notes": ["analysis failed"]}
    fl = round(fl, 1)
    if fl < -50:
        return {"floor_db": fl, "level": "good", "notes": [f"room noted ({fl:g} dB); each take says if it's clean"]}
    if fl < -40:
        return {"floor_db": fl, "level": "warn",
                "notes": [f"loud room ({fl:g} dB); takes may still be fine, their chips will say"]}
    return {"floor_db": fl, "level": "bad", "notes": [f"very loud room ({fl:g} dB); find the noise first"]}


def cleaned_floor(path):
    """Run the narration cleanup chain on the take and return the quietest 0.5 s (dB):
    the room as the viewer will hear it. None if the take has no half-second pause."""
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "clean.wav"
        af = f"{cleanup.PREFILTER},loudnorm=I={cleanup.TARGET['I']}:TP={cleanup.TARGET['TP']}:LRA={cleanup.TARGET['LRA']}"
        r = subprocess.run(["ffmpeg", "-hide_banner", "-y", "-i", str(path), "-af", af,
                            "-ar", "48000", "-ac", "1", str(out)], capture_output=True)
        if r.returncode or not out.exists():
            return None
        y, sr = _read(out)
    # the room is what's left in the pauses: frames well below the cleaned voice. A dense
    # take with under half a second of pause can't be judged here (its quietest moment is
    # still voice), so it returns None and the verdict falls back to voice-above-room.
    d = frame_db(y, sr)
    if not len(d):
        return None
    voice = float(np.percentile(d, 90))
    gaps = d[d < voice - 25]
    if len(gaps) < int(0.5 / FRAME_S):
        return None
    return float(np.median(gaps))


def analyze(path, room_db=None):
    """Level, peak, clipping, voice above room and room-after-cleanup for one take.
    Returns stats plus 'level' (good/warn/bad) and plain-language 'notes'."""
    x, sr = _read(path)
    dur = len(x) / sr if sr else 0
    if not len(x):
        return {"dur_s": 0, "level": "bad", "notes": ["empty take"]}
    peak = float(20 * np.log10(max(float(np.abs(x).max()), 1e-9)))
    clips = int(np.sum(np.abs(x) >= 0.995))
    y = hum_filter(x, sr)
    d = frame_db(y, sr)
    floor = room_db if room_db is not None else (float(np.percentile(d, 5)) if len(d) else -90.0)
    voiced = d[d > max(floor + 15, -55)]
    out = {"dur_s": round(dur, 2), "peak_db": round(peak, 1), "clips": clips}
    if not len(voiced):
        return {**out, "level": "bad", "notes": ["no voice detected (wrong mic?)"]}
    speech = float(10 * np.log10(np.mean(10 ** (voiced / 10))))
    gaps = d[d < speech - 20]                       # the room as heard in this take's pauses
    room = float(np.median(gaps)) if len(gaps) >= 10 else floor
    above = speech - room
    after = cleaned_floor(path)
    notes, level = [], "good"
    if clips:
        level = "bad"; notes.append(f"clipping ({clips} samples at full scale); turn the gain down a touch")
    elif peak > -1.0:      # the cleanup's limiter (-1.5 dB true peak) handles anything below this
        level = "warn"; notes.append(f"very hot peaks ({peak:.1f} dB), close to clipping")
    if after is not None and after > CLEAN_BAD:
        level = "bad"; notes.append(f"room noise audible after cleanup ({after:.0f} dB); get closer or find the noise")
    elif after is not None and after > CLEAN_GOOD:
        level = "warn" if level == "good" else level
        notes.append(f"faint room noise after cleanup ({after:.0f} dB)")
    if after is None and above < 20:             # no pause to judge the cleaned room by
        level = "warn" if level == "good" else level
        notes.append(f"voice only {above:.0f} dB above the room")
    if speech < -50:
        level = "warn" if level == "good" else level
        notes.append(f"very quiet voice ({speech:.0f} dB); right mic selected?")
    return {**out, "speech_db": round(speech, 1), "room_db": round(room, 1), "above_room_db": round(above, 1),
            "clean_floor_db": None if after is None else round(after, 1), "level": level, "notes": notes}
