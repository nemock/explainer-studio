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

from .audiobook.align import heard_timed, locate_span
from .audiobook.project import FADE_S, SR, frame_db, hum_filter, widen

FRAME = 0.02
BELOW_VOICE = 18.0    # dB under the loud speech frames that counts as a pause
MIN_PAUSE = 0.25
BLIP = 0.08           # a click or lip smack this short does not split a pause
MAX_PAUSE = 0.8       # longest pause kept at a join: hunting for your place is not pacing
MIN_LEAD = 0.15       # always kept before the first sound of a pickup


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
    """Cut points in a take, nearest the end first: [{"t", "len", "kind"}]. `t` is where to
    cut and `len` the pause the join will keep. The silence before the first word and after
    the last one (with the thunk of the key that stopped the take) are not candidates."""
    g = _gaps(path)
    if not g:
        return []
    out = []
    for a, b in g[2]:
        ln = (b - a) * FRAME
        keep = min(ln, MAX_PAUSE)
        out.append({"t": round(a * FRAME + keep / 2, 3), "len": round(keep, 3),
                    "kind": "paragraph" if ln >= 0.7 else "sentence"})
    return out[::-1]


# ---------------------------------------------------------------- where the cut is in the text
# The booth highlights the words read before a cut, so the operator sees where to pick up.
# Only from whisper's word times for this take: a guess from his reading rate was a sentence
# or more off on real takes that open with an ad-lib (2026-12-11), so there is no guess.

def _tokens(text):
    return list(re.finditer(r"\S+", text or ""))


def _norm(tok):
    from .media.adlib import _norm_words
    return _norm_words(tok)


def heard_words(words):
    """whisper's [[word, start, end], ...] -> [(normalized word, mid time), ...].
    whisper splits a number into pieces: " 4" then ",000". A piece that starts with
    punctuation (",000", ".5", "%") continues the word before it; read alone, ",000" became
    "zero" and "four thousand" never matched, so the highlight stopped at "four" (2026-12-14)."""
    joined = []
    for w, a, b in words:
        if joined and w and not w[0].isspace() and not w[0].isalnum():
            joined[-1] = [joined[-1][0] + w, joined[-1][1], b]
        else:
            joined.append([w, a, b])
    return [(x, (a + b) / 2) for w, a, b in joined for x in _norm(w)]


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
    heard = heard_words(words)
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


# ---------------------------------------------------------------- replacing one sentence
# The audiobook booth's sentence fix, for a card: the words are found with the same matcher,
# and the new reading goes in where the old one was. Everything outside a..b is copied.

def _span(text, words, w0, w1, extras=False):
    """locate_span on a card, plus the case it cannot hold from the left: the card's first
    word misheard ("Beal" heard as "Beale"), so nothing before it matches."""
    card = [{"id": "card", "text": text}]
    loc = locate_span(card, words, {"card": 0.0}, 0, w0, w1, extras=extras)
    if loc or w0 > 0:
        return loc
    for k in range(1, 5):
        got = locate_span(card, words, {"card": 0.0}, 0, k, max(k, w1))
        if got:
            t1, nxt = (got["t1"], got["next_start"]) if w1 >= k else (got["prev_end"] or got["t0"], got["t0"])
            return {"t0": round(heard_timed(words)[0][1], 3), "t1": t1, "prev_end": None, "next_start": nxt}
    return None


def locate(path, text, words, w0, w1, mark=None):
    """Where card words w0..w1 are in a take, from whisper's word times, and the cuts to
    replace them: a in the pause before, b in the pause after, and how much of each pause the
    new reading must bring (lead, tail). None when the transcript cannot place them.
    `mark` = (first, last) questioned word: adds m0..m1, the whole sound of those words.
    A word or so he said at the sentence's edge that isn't on the card goes into the cut too
    (extra_before / extra_after), so it does not stay beside the new reading."""
    loc = _span(text, words, w0, w1, extras=True)
    if not loc:
        return None
    db = _levels(path)
    dur = len(db) * FRAME
    voice = _voice(db, _threshold(db))
    if not voice:
        return None
    first, last = voice[0] * FRAME, voice[1] * FRAME
    gaps = [(a * FRAME, b * FRAME) for a, b in _gaps(path)[2]]
    heard = heard_timed(words)
    t0, t1, prev_end, next_start = loc["t0"], loc["t1"], loc["prev_end"], loc["next_start"]
    if prev_end is None:                  # the card opens with it: keep the run-up as it was
        a, lead = 0.0, min(max(first, MIN_LEAD), MAX_PAUSE)
    else:
        a, half = _pause_near(db, gaps, heard, prev_end, t0)
        lead = max(MIN_LEAD, half)
    if next_start is None:                # the card ends with it
        b, tail = dur, min(max(dur - last, MIN_LEAD), MAX_PAUSE)
    else:
        b, half = _pause_near(db, gaps, heard, t1, next_start)
        tail = max(MIN_LEAD, half)
    if b - a < 0.1:
        return None
    out = {"t0": t0, "t1": t1, "a": round(a, 3), "b": round(b, 3), "lead": round(lead, 3), "tail": round(tail, 3),
           **{k: loc[k] for k in ("extra_before", "extra_after", "left_before", "left_after") if k in loc}}
    if mark:
        m = _span(text, words, *mark) or loc
        m0, m1 = widen(db, m["t0"], m["t1"])
        out.update({"m0": round(max(a, m0), 3), "m1": round(min(b, m1), 3)})
    return out


def _pause_near(db, gaps, heard, before, after):
    """(cut, half the pause) between two words heard ending at `before` and starting at
    `after`. Whisper often counts the pause as part of the word on one side of it, so a pause
    inside either word's time counts if it reaches the boundary; one on the far side of a
    word does not. The longest wins. Words run together have none: cut at the quietest
    moment between them."""
    lo = max([a for _, a, b in heard if abs(b - before) < 0.002] or [before - 0.15])
    hi = min([b for _, a, b in heard if abs(a - after) < 0.002] or [after + 0.15])
    near = [(a, b) for a, b in gaps
            if b >= before - 0.2 and a <= after + 0.2 and lo < (a + b) / 2 < hi]
    if near:
        a, b = max(near, key=lambda g: g[1] - g[0])
        return (a + b) / 2, (b - a) / 2
    lo = max(0, int((min(before, after) - 0.15) / FRAME))
    hi = min(len(db), int((max(before, after) + 0.15) / FRAME) + 1)
    return ((lo + int(np.argmin(db[lo:hi])) + 0.5) * FRAME if hi > lo else (before + after) / 2), 0.0


def splice(base, pickup, a, b, lead, tail, out):
    """base[:a] + the pickup's reading + base[b:] -> out, 16-bit 48 kHz mono. The pickup is
    trimmed to its voice plus `lead` before and `tail` after, which is what the two halves of
    the old pauses held. Where the pickup has less quiet than that (he stopped on the last
    word), the old pause gives the rest. Every cut fades over FADE_S; the rest is copied unchanged."""
    x, sr = sf.read(str(base), dtype="int16")
    y, sr2 = sf.read(str(pickup), dtype="int16")
    if sr != SR or sr2 != SR or x.ndim != 1 or y.ndim != 1:
        raise ValueError(f"expected {SR} Hz mono on both sides of the join")
    na, nb, nf = int(round(a * SR)), min(len(x), int(round(b * SR))), int(FADE_S * SR)
    if not (0 <= na < nb and a < len(x) / SR):
        raise ValueError(f"span {a}-{b} s is outside the take")
    db, old = _levels(pickup), _levels(base)
    thr = _threshold(old)                 # the take's own voice sets the level, as in join()
    runs = _runs(db >= thr)
    sound = [r for r in runs if (r[1] - r[0]) * FRAME > BLIP]
    # A long thunk of the key that stops the take: short for a word, at the very end, after a gap.
    if len(sound) > 1 and (sound[-1][1] - sound[-1][0]) * FRAME <= 0.16 \
            and (len(db) - sound[-1][1]) * FRAME <= 0.3 and (sound[-1][0] - sound[-2][1]) * FRAME >= 0.12:
        sound.pop()
    if not sound:
        raise NoVoice("no voice in the pickup")
    # Any sound after the last word (that key, a lip smack) would land mid-card: stop before it.
    stop = min([int((r[0] - 1) * FRAME * SR) for r in runs if r[0] > sound[-1][1]] + [len(y)])
    y0, y1 = int((sound[0][0] * FRAME - lead) * SR), int((sound[-1][1] * FRAME + tail) * SR)
    quiet = lambda i, j: bool((old[max(0, int(i / SR / FRAME)):int(j / SR / FRAME) + 1] < thr).all())
    if y0 < 0:
        na, y0 = (na - y0 if a > 0 and quiet(na, na - y0) else na), 0
    if y1 > stop:
        nb, y1 = (nb - (y1 - stop) if nb < len(x) and quiet(nb - (y1 - stop), nb) else nb), stop
    y = y[y0:y1].copy()
    head, rest = x[:na].copy(), x[nb:].copy()
    nf = min(nf, len(y) // 2)
    ramp = np.linspace(0, 1, nf)
    y[:nf] = np.round(y[:nf] * ramp)
    y[-nf:] = np.round(y[-nf:] * ramp[::-1])
    if len(head) >= nf:
        head[-nf:] = np.round(head[-nf:] * ramp[::-1])
    if len(rest) >= nf:
        rest[:nf] = np.round(rest[:nf] * ramp)
    sf.write(str(out), np.concatenate([head, y, rest]), SR, subtype="PCM_16", format="WAV")
    return {"start": round(na / SR, 3), "len": round(len(y) / SR, 3)}
