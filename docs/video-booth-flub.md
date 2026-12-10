# Flub in the video booth

Fix one line without redoing the card. Same idea and keys as the audiobook booth
([audiobook-booth.md](audiobook-booth.md)), for the per-card booth (`recorder.py`,
`assets/recorder.html`). Operator request, 2026-12-10.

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
- `GET /pauses?seg=N` lists the cuts. `POST /save?seg=N&cut=T&len=L` joins a pickup; `/save`
  without `cut` is unchanged.

Test: `PYTHONPATH=src ~/myenv/bin/python3.12 tools/test_booth_flub.py` (synthetic audio, no mic
and no browser).
