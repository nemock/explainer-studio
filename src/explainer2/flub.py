"""Flub for the per-card video booth: find the pauses in a take, and join a pickup at one.

The operator presses F mid-take, the booth cuts back to a pause, and the rest of the card is
read again. The result is one WAV, because media/voiceover.py concatenates the card files
whole and trims nothing.

Same idea as the audiobook booth's punch (audiobook/project.py), with one difference that
matters: what counts as a pause is measured down from the VOICE, not up from the room-tone
check. Measured 2026-12-10 on real booth takes, the room is about -75 dB but the gaps between
sentences are about -55 (breath, reverb), so a room + 12 dB threshold missed nearly every
sentence pause; voice - 18 dB finds them, in a noisier take too.
"""
import difflib
import re

import numpy as np
import soundfile as sf

from .audiobook.project import FADE_S, SR, frame_db, hum_filter

FRAME = 0.02
BELOW_VOICE = 18.0    # dB under the loud speech frames that counts as a pause
MIN_PAUSE = 0.25
BLIP = 0.08           # a click or lip smack this short does not split a pause
MAX_PAUSE = 0.8       # longest pause kept at a join: hunting for your place is not pacing
MIN_LEAD = 0.15       # always kept before the first sound of a pickup
RATE = 14.0           # letters per second of speech: median of 309 verbatim takes, Dec 2026
OFF_PUNCT = 25        # letters an estimate must gain before it lands between unpunctuated words


class NoVoice(ValueError):
    """The pickup holds no speech, so there is nothing to join."""


def _runs(mask):
    """[(start, end)] frame ranges where mask is True."""
    edges = np.flatnonzero(np.diff(np.concatenate(([0], mask.astype(np.int8), [0]))))
    return list(zip(edges[::2].tolist(), edges[1::2].tolist()))


def _levels(path):
    x, sr = sf.read(str(path), dtype="float32")
    if sr != SR or x.ndim != 1:
        raise ValueError(f"{path}: expected {SR} Hz mono")
    return frame_db(hum_filter(x))


def _threshold(db):
    return float(np.percentile(db, 95)) - BELOW_VOICE


def _voice(db, thr):
    """(first, last) frame of sound; anything up to BLIP long is a click, not voice."""
    sound = [(a, b) for a, b in _runs(db >= thr) if (b - a) * FRAME > BLIP]
    return (sound[0][0], sound[-1][1]) if sound else None


def _gaps(path):
    """(first, last, [(a, b)] pause frame ranges inside the voice), or None if no voice."""
    db = _levels(path)
    if not len(db):
        return None
    thr = _threshold(db)
    voice = _voice(db, thr)
    if not voice:
        return None
    first, last = voice
    quiet = db < thr
    for a, b in _runs(~quiet):
        if (b - a) * FRAME <= BLIP:
            quiet[a:b] = True
    return first, last, [(a, b) for a, b in _runs(quiet)
                         if a > first and b < last and (b - a) * FRAME >= MIN_PAUSE]


def pauses(path):
    """Cut points in a take, nearest the end first: [{"t", "len", "kind", "spoken"}]. `t` is
    where to cut and `len` the pause the join will keep; `spoken` is the seconds of speech
    before the cut, pauses left out. The silence before the first word and after the last
    one (with the thunk of the key that stopped the take) are not candidates."""
    g = _gaps(path)
    if not g:
        return []
    first, _, gaps = g
    out, paused = [], 0
    for a, b in gaps:
        ln = (b - a) * FRAME
        keep = min(ln, MAX_PAUSE)
        out.append({"t": round(a * FRAME + keep / 2, 3), "len": round(keep, 3),
                    "kind": "paragraph" if ln >= 0.7 else "sentence",
                    "spoken": round((a - first - paused) * FRAME, 2)})
        paused += b - a
    return out[::-1]


def spoken_seconds(path):
    """Seconds of speech in a take, pauses left out (calibrates the reading rate)."""
    g = _gaps(path)
    return (g[1] - g[0] - sum(b - a for a, b in g[2])) * FRAME if g else 0.0


# ---------------------------------------------------------------- where the cut is in the text
# The booth highlights the words read before a cut, so the operator sees where to pick up.
# Two answers, the first instant and the second exact:
#   estimate    seconds of speech before the cut x his reading rate, snapped to the nearest
#               punctuation (a pause is usually where the script has a comma or a full stop)
#   transcript  whisper's word times for this take, matched to the script's words

def _letters(tok):
    return len(re.sub(r"[^A-Za-z0-9]", "", tok))


def _tokens(text):
    return list(re.finditer(r"\S+", text or ""))


def estimate_chars(text, cands, rate=RATE):
    """Set c["char"] on each cut: the text offset where the unread words begin. Later cuts
    never land before earlier ones."""
    toks = _tokens(text)
    if not toks:
        return cands
    ends, n = [], 0
    for m in toks:
        n += _letters(m.group())
        ends.append((n, m.end(), bool(re.search(r"[,.;:?!\u2014\u2013-]['\")\u2019\u201d]*$", m.group()))))
    floor = 0
    for c in sorted(cands, key=lambda c: c["t"]):
        want = c.get("spoken", 0) * rate
        best = min((e for e in ends if e[1] >= floor),
                   key=lambda e: abs(e[0] - want) + (0 if e[2] else OFF_PUNCT), default=ends[-1])
        c["char"] = floor = best[1]
    return cands


def _norm(tok):
    from .media.adlib import _norm_words
    return _norm_words(tok)


def transcript_chars(text, words, cands):
    """Set c["char"] from whisper's word times ([[word, start, end], ...]) for this take: the
    end of the last script word in what was said before the cut. Only the words before the cut
    are matched, so a sentence read twice cannot pull the first reading's words to the second.
    Words he added are ignored, and so are one-word matches, so a stray "the" cannot move the
    highlight to the far end of the card."""
    script, ends = [], []
    for m in _tokens(text):
        for w in _norm(m.group()):
            script.append(w)
            ends.append(m.end())
    heard = [(x, (a + b) / 2) for w, a, b in words for x in _norm(w)]
    for c in cands:
        said = [x for x, mid in heard if mid <= c["t"]]
        sm = difflib.SequenceMatcher(None, script, said, autojunk=False)
        hit = [blk.a + blk.size - 1 for blk in sm.get_matching_blocks() if blk.size >= 2]
        c["char"] = ends[max(hit)] if hit else 0
    return cands


def join(base, pickup, cut, pause, out):
    """base[:cut] + pickup -> out, 16-bit 48 kHz mono. The pickup's lead-in is trimmed so the
    join keeps `pause` seconds of silence. Both sides of the cut are inside a pause and fade
    over FADE_S, so there is no click; every other sample is copied unchanged."""
    x, sr = sf.read(str(base), dtype="int16")
    y, sr2 = sf.read(str(pickup), dtype="int16")
    if sr != SR or sr2 != SR or x.ndim != 1 or y.ndim != 1:
        raise ValueError(f"expected {SR} Hz mono on both sides of the join")
    n, nf = int(round(cut * SR)), int(FADE_S * SR)
    if not nf < n <= len(x):
        raise ValueError(f"cut {cut} s is outside the take")
    # the take's own voice sets the level, so a silent pickup cannot pass as speech
    voice = _voice(_levels(pickup), _threshold(_levels(base)))
    if not voice:
        raise NoVoice("no voice in the pickup")
    lead = max(MIN_LEAD, min(pause, MAX_PAUSE) / 2)
    y = y[int(max(0.0, voice[0] * FRAME - lead) * SR):].copy()
    x = x[:n].copy()
    ramp = np.linspace(0, 1, nf)
    x[-nf:] = np.round(x[-nf:] * ramp[::-1])
    y[:nf] = np.round(y[:nf] * ramp)
    sf.write(str(out), np.concatenate([x, y]), SR, subtype="PCM_16", format="WAV")
