# Audiobook booth

A second booth mode for reading a book aloud: continuous reading of a whole section
(chapter) from a page view, with punch-and-roll pickups instead of one take per card.
Operator-approved direction 2026-12-03 (Founders Who Finish audiobook).

## Run it

```bash
bin/explainer2 book init /Volumes/Casima/claudeCode/FWF_Audiobook --script "<audiobook script.json>"
bin/explainer2 book record /Volumes/Casima/claudeCode/FWF_Audiobook --detach
bin/explainer2 book status /Volumes/Casima/claudeCode/FWF_Audiobook
```

Same fixed port as the video booth (8765), so only one booth runs at a time and Chrome
keeps its mic grant. `--detach` runs under `caffeinate -ims` in a new session.

## In the chair

Same keys as the video booth (2026-12-04 keymap, 2026-12-13 flub):

| Key | Does |
| --- | --- |
| R | record / stop. With a cursor or chunk in the middle, asks first, then records over what follows |
| Space (or P) | play / pause. Stops a take in progress; never starts one |
| F | flub: stop, jump to the nearest pause before it |
| ← / → | in cut mode, an earlier / later pause; otherwise jump a pause (with Shift, a chunk) |
| Space (cut mode) | hear the 4 s before the cut again |
| R (cut mode) | punch: cut there, play 2.5 s of pre-roll, record from the cut |
| U / Shift+U | undo / redo the last cut or take (nothing is ever deleted) |
| ↑ / ↓ | move your place marker a paragraph at a time; works during a take and never stops it |
| Esc | leave cut mode (also cancels the pre-roll) |

### Flub, as in the video booth

- **Words already read are highlighted** in blue in the passage, and the first white word
  (underlined) is where you start reading. ← and → move the highlight with the cut. It
  comes only from whisper's word times for the take, matched against the script; until
  they are in, the bar says "finding your place…" and the cuts and Space work meanwhile.
  It never follows you while you read.
- **The screen holds still** from F until the pickup is saved: the page scrolls only if
  the cut's words are off screen, and the pickup records in the same view. The bar turns
  red and shows "Recording from 0:49.1" with a running clock; it clears when you stop.
- **Whisper stays loaded** (the video booth's `whisper_worker.py` child), so the words for
  a take arrive in a few seconds; it loads when the booth opens, waits during a render
  ("finding your place once the render is done") and hands its memory back after 15
  idle minutes. The take just stopped goes to the front of the queue.
- `GET /api/readto?id=SID&t=T1,T2` gives, for each cut time, the passage index `p` and
  how many of its words were read before it, `w`; `words` is `transcript`, `pending`
  or `deferred`.

## How it works

- **Capture** is raw: `getUserMedia` with echo cancellation, noise suppression and AGC
  off, an AudioWorklet, 48 kHz 16-bit PCM streamed to the server in 0.5 s chunks. The
  video booth's default processing and Opus capture are not acceptable for ACX.
- **Segments** (`chapters/<ID>/seg_NNNN.wav`) are append-only; the WAV header is rewritten
  after every chunk, so a crash keeps everything received.
- **edl.json** lists the spans that make the section. A punch truncates the timeline at
  the cut (mid-pause) and the next segment's lead-in is trimmed so the join keeps the
  original pause length. 8 ms fades at each join. Every edl change is logged to
  `edl_history.jsonl`, which is what undo replays.
- **Pauses** are measured down from the voice, as in the video booth (`flub.py`): frames
  18 dB under the loud speech, 250 ms or more, with clicks under 80 ms not splitting a
  pause; 700 ms or more is labelled a paragraph pause. A join keeps the pause up to
  1.5 s (the video booth caps it at 0.8 s; a book's paragraph breaks are pacing). The
  old room-tone threshold found 2 pauses in the 54 s ACK take; this finds 15
  (2026-12-13).
- **Section recorded** stamps `state.json` with a hash of the section's text, so the home
  screen flags a section whose script changed after it was read.

Test: `PYTHONPATH=src ~/myenv/bin/python3.12 tools/test_audiobook_punch.py`.

## Still to build (phases 2 to 4)

Whisper review against passage IDs with approve or pickup; ACX mastering (-20 dB RMS,
-3.5 dB ceiling, room-tone head and tail) and an ACX measurement check; export of ACX
MP3s, per-chapter MP3s and a chaptered M4B; the book-wide QA report.
