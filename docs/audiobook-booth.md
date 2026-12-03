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

| Key | Does |
| --- | --- |
| Space | record / stop (records onto the end of the section) |
| F | flub: stop, jump to the nearest pause before it |
| ← / → | in cut mode, an earlier / later pause |
| P | hear the last 8 s, or in cut mode the 4 s before the cut |
| Space (cut mode) | punch: cut there, play 2.5 s of pre-roll, record from the cut |
| U | undo the last cut or take (nothing is ever deleted) |
| ↑ / ↓ | move your place marker between passages |
| Esc | leave cut mode |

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
- **Pauses** are found from the room-tone floor (`roomtone.json`, from the home-screen
  check) or the quietest 10% of frames: runs of 250 ms or more; 700 ms or more is
  labelled a paragraph pause.
- **Section recorded** stamps `state.json` with a hash of the section's text, so the home
  screen flags a section whose script changed after it was read.

Test: `PYTHONPATH=src ~/myenv/bin/python3.12 tools/test_audiobook_punch.py`.

## Still to build (phases 2 to 4)

Whisper review against passage IDs with approve or pickup; ACX mastering (-20 dB RMS,
-3.5 dB ceiling, room-tone head and tail) and an ACX measurement check; export of ACX
MP3s, per-chapter MP3s and a chaptered M4B; the book-wide QA report.
