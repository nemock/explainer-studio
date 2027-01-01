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
  idle minutes. The take just stopped goes to the front of the queue. Only one booth on the Mac
  holds the model at a time (see video-booth-flub.md), so the first take after you worked in
  another booth waits for it to load here.
- **A passage is found by its opening words.** Exact wording first; if that fails, at least four
  of its first ten words, close together, between the passages on either side (2027-01-01: "You
  don't need to build a real company" for "You don't build a real company" was reported as not
  recorded).
- `GET /api/readto?id=SID&t=T1,T2` gives, for each cut time, the passage index `p` and
  how many of its words were read before it, `w`; `words` is `transcript`, `pending`
  or `deferred`.

### Words to listen to, and fixing one sentence (2026-12-30)

- **Yellow words** are review flags: someone listening to the takes (usually another
  Claude session) marked them as worth a listen. The home screen counts them per section
  ("● 1 to check") and the section's subtitle has a "1 to check" link that jumps to the
  next one. Click a yellow word: it plays from 3 s before to 1.5 s after. **✓ Sounds fine**
  clears it. The booth reads the flags from disk, so new ones show without a restart.
- **Click any recorded word** to pick its sentence (Shift-click a word in the next sentence
  to take that in too). Space plays it; R pre-rolls 2.5 s and records just that sentence.
  The new take goes where the old sentence was and **everything after it stays**. The cuts
  sit in the pauses either side and keep their lengths, as a punch does. R or Space stops;
  F during the take starts the sentence again; afterwards Space plays it in place, R tries
  again, U puts the old sentence back (no question asked: it removes no reading). Nothing
  said = nothing changes. A click on a passage outside its words still picks the chunk.
- Flags live in `chapters/<ID>/flags.json`, anchored to the script (passage id, first word
  index, word count) and placed in the recording from the transcript each time, so they
  follow punches and replacements. Each also keeps its take and the time inside it, used
  when the transcript can't place the words. Add, list and clear them from a shell:

  ```
  explainer2 book flag BOOK --section INTRO --at 2:22 --text "been less frustrated" \
      --heard "been lost frustrated" --note "one transcript heard lost" --by review
  explainer2 book flags BOOK [--section INTRO] [--all]
  explainer2 book unflag BOOK --section INTRO --flag INTRO-f1
  ```

  `--text` alone finds the words in the script (case and punctuation ignored); `--at` picks
  between repeats, or alone flags the word heard at that time.
- Endpoints: `GET /api/flags?id=SID`, `POST /api/flags?id=SID {"op":"clear","fid"}`,
  `GET /api/locate?id=SID&p=&w0=&w1=` (where script words are, plus the cut points
  `a`, `b`, `lead`, `tail`), `POST /api/replace?id=SID {a,b,lead,tail}` or `{"cancel":true}`
  (the next take replaces a..b; ignored after 2 minutes).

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

Tests: `PYTHONPATH=src ~/myenv/bin/python3.12 tools/test_audiobook_punch.py` and
`tools/test_booth_sentence_fix.py` (flags and sentence replacement).

## Still to build (phases 2 to 4)

Whisper review against passage IDs with approve or pickup; ACX mastering (-20 dB RMS,
-3.5 dB ceiling, room-tone head and tail) and an ACX measurement check; export of ACX
MP3s, per-chapter MP3s and a chaptered M4B; the book-wide QA report.
