# Flub in the video booth

Fix one line without redoing the card. Same idea and keys as the audiobook booth
([audiobook-booth.md](audiobook-booth.md)), for the per-card booth (`recorder.py`,
`assets/recorder.html`). Operator request, 2026-12-10; the held view and the highlight,
2026-12-11.

## In the chair (Focus Mode)

Press **F** when you flub a line. The take stops and saves, and the booth plays the 4 seconds
before the nearest pause. Press **R** and it plays a 2.5 s pre-roll, then records by itself.
Read on from the cut to the end of the card.

| Key in cut mode | Does |
| --- | --- |
| R | pre-roll, then record from the chosen cut |
| ← / → | an earlier / later pause |
| Space (or P) | hear the 4 s before the cut again |
| Esc | leave; the take stays as recorded (also cancels the pre-roll) |

Every other key waits until you press R or Esc. F also works on a card that is already
recorded, when you notice the flub after stopping, and inside a pickup. While a pickup is
recording, Space, Enter and R do what they do in any take: stop, keep and roll the next card,
restart the whole card.

**The screen holds still** from F until the pickup is saved. The card text stays where it was
when you pressed F: the cut bar opens below it without moving a line, and no player or status
appears under it. The pickup records in the same view. The cut bar turns red and shows
"Recording from 0:18" with a running clock, and its keys change to the ones a take uses. The
normal card view comes back once the pickup is saved, or at once if you press Enter (next card)
or R (restart the card).

**Words already read are highlighted** in blue, the same blue as the kept part of the waveform.
← and → move the highlight with the cut, so the first white word is where you start reading.
The highlight stays where it was for the whole pickup. It does not follow you while you read;
that would need live speech recognition, which the booth does not have.

The highlight comes from two places:

- **Right away, an estimate**: the seconds of speech before the cut, times a reading rate of 14
  letters a second, moved to the nearest comma or full stop. The bar says "highlight is a guess
  until the transcript is in". An ad-lib before the card's text, or a long stumble, puts the
  estimate a clause or more too far.
- **Once the drift check has transcribed the take, the transcript**: whisper's word times,
  matched against the card. The highlight moves to the real spot and the bar drops the note.
  That takes about as long as the take on a quiet machine, and nearer twice that while other
  work is running (45 s for a 25 s take on 2026-12-11). Takes waiting in the drift queue ahead
  of this one add to it. A card restored from an earlier session has no word times, so its
  highlight stays an estimate.

The transcript only counts what was said before the cut. A cut after a sentence read with a
word missing highlights that sentence as read, because the kept audio has it: pick an earlier
cut.

## What lands on disk

- `voiceover/seg_NNN.wav`: one joined take, 48 kHz 16-bit mono, with its `.meta.json` stamp.
  Audio QC and the drift check run on this file.
- `seg_NNN.takeN.wav`: the whole take from before the cut. T lists it; Promote brings it back.
- `seg_NNN.takeN.wav`, stamped `booth-pickup`: the raw pickup. T lists it as "pickup N", to
  listen to only, because it holds just the end of the card. Both files count as takes, so one
  flub takes a card from 1 take to 3.

If the pickup has no voice in it or cannot be read, nothing is joined and the card keeps the
take it had. The booth says so.

If the card's text changed after the first part was read, the joined take keeps the older text
stamp and shows "recorded against older card text". The pickup cannot vouch for the words
before the cut. Tick Approve take if it does say the card.

## How it works (`src/explainer2/flub.py`)

- **Pauses** are runs of 250 ms or more that sit 18 dB under the take's loud speech. The
  audiobook booth measures up from the room-tone check instead. On real booth takes that missed
  nearly every sentence pause: the room is about -75 dB, the gaps between sentences about -55.
- **Cut** is mid-pause. The silence before the first word and after the last one is never
  offered, so the thunk of the F key cannot pass for a pause.
- **Join** keeps the original pause length, up to 0.8 s, by trimming the pickup's lead-in.
  There is an 8 ms fade on each side. Everything before the cut is copied sample for sample.
- **Highlight**: `estimate_chars` (reading rate, snapped to punctuation, never backwards) and
  `transcript_chars` (the words heard before the cut, matched to the card's words; matches of
  one word are ignored). The drift worker asks whisper for word times
  (`word_timestamps=True`, no measurable extra cost) and keeps them for the take they belong to.
- `GET /pauses?seg=N` lists the cuts, each with `char`, the offset in the card text where the
  unread words start, and `words`: `transcript`, `pending` (an estimate, the transcript is on its
  way) or `none` (an estimate, and no transcript is coming). `POST /save?seg=N&cut=T&len=L`
  joins a pickup; `/save` without `cut` is unchanged.

Test: `PYTHONPATH=src ~/myenv/bin/python3.12 tools/test_booth_flub.py` (synthetic audio, no mic
and no browser).
