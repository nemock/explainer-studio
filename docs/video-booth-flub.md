# Flub and sentence fixes in the video booth

Fix one line without redoing the card: **F** cuts back to a pause and you read on to the end;
a click on a word picks one sentence in the middle and leaves the rest alone
([below](#one-sentence-and-yellow-words-2026-12-30)). Same idea and keys as the audiobook booth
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
From R to the end of the pickup it stays as it was when you pressed R. It never follows you
while you read: no speech recognition runs during a take (Dave, 2026-12-11).

The highlight only ever comes from whisper's word times for this take, matched against the
card. Until they are in, there is no highlight and the bar says "finding your place…". The
waveform, the cuts, ← → and Space all work meanwhile, so you can pick by ear. There is no
guess: one from reading speed was a sentence or more off on a take that opened with an ad-lib.

How long "finding your place" lasts: whisper stays loaded in the booth (it loads when the booth
opens), and F puts the card first in the drift queue. Measured on 2026-12-11 with the 12-10 Kodak
card 1 audio on a 26-30 s take, with the machine busy (load average 15 to 30): 5 to 8 s from F
to the highlight, the first flub of a session 8 s. During a render whisper waits, as it always
has (the bar says "finding your place once the render is done"), and it hands its memory back
until the render ends. After
15 minutes with nothing to transcribe it hands its memory back too, and the next take pays the
load again (25 to 41 s).

The transcript only counts what was said before the cut. A cut after a sentence read with a
word missing highlights that sentence as read, because the kept audio has it: pick an earlier
cut.

## One sentence, and yellow words (2026-12-30)

Same as the audiobook booth's (operator request), in Focus Mode on a recorded card.

- **Yellow words** are ones the transcript of this take heard differently. The booth already
  transcribes every take for the drift check, so nobody has to mark them. The card, the list
  and the top line show "1 to check". Click the chip or the word: it plays from 3 s before to
  1.5 s after. **✓ Sounds fine** clears it for this take. Approve take clears the whole card.
- **Click any other word** to pick its sentence; Shift-click takes in the next one too.
- **Space** plays it. **R** plays a 2.5 s pre-roll and records just that sentence (a card's
  first sentence has nothing before it, so it gets the 3-2-1 instead).

| While the sentence records | Does |
| --- | --- |
| R, Space or Enter | stop; the new reading goes where the old one was |
| F | start the sentence again (this attempt is not kept) |
| Esc | cancel; the old sentence stays |

Then Space plays it in place, R tries again, U brings back the old one, Esc is done. ← → Enter
Tab F C T E close the bar and do what they always do.

**What turns yellow** (`wordcheck.py`): card words the transcript replaced or dropped, minus
what it gets wrong on clean takes: numbers, contractions, homophones, spellings of names, and
small words swapped or dropped ("and", "the"). On the 3,698 transcribed cards on this Mac that
is about one card in six. The drift chip still shows every difference.

**QA marks** (`qamarks.py`, 2027-01-02). A QA run can turn words yellow too, so a booth reopened
for a re-record shows where the problem is:

```
python3 tools/qa_marks.py <project_dir>      # every mark: open, cleared or redone
python3 tools/qa_marks.py <project_dir> add --card 15 --words "exact words" --why "what is wrong"
```

The card shows "needs re-record" with the reason, Focus Mode opens on it, and a click on the
words plays them with the reason above. "Sounds fine" (or Approve take) makes the mark
`cleared`; reading those words again, by sentence, by flub or as a whole card, makes it
`redone`. Marks live in `work/qa_marks.json`, keyed to the take: re-recording another part of
the card keeps them, and Undo brings them back. Marking words he cleared on the same take is
refused. A mark replaces the card-level reason from `--rerecord` or a publish block. After a
flub with no word times the booth cannot tell which words were read again, so marks stay open.
Test: `tools/test_booth_qa_marks.py`.

**The length can change, and that is safe.** Cards are joined end to end and `align` rebuilds
the slide times and captions from the audio, as after any re-record. Rendering without `align`
is refused (`media/timelineguard.py`): the changed take no longer matches the timeline's stamp.

**How the splice works** (`flub.locate`, `flub.splice`): the audiobook booth's matcher
(`audiobook/align.locate_span`) finds the sentence from whisper's word times, and the cuts go
in the middle of the pauses on each side (words run together: the quietest moment between
them). Up to four words he said at the sentence's edge that are
not on the card go into the cut when they sit closer to it than to the sentence beside it, and
the bar names them (2027-01-02, same rule as the audiobook booth). The new reading is trimmed to its voice plus the half-pauses the old one had, with
8 ms fades; the rest is copied sample for sample. The stop key's thunk is cut off. A reading
with no voice in it changes nothing. If the card text was edited after the take, the joined
take keeps the older text stamp, as with a flub: tick Approve take if it now says the card.

Checked on 14 real cards (60 sentences): every sentence was found and every cut fell in quiet.

Endpoints: `/segments` has `flags` per card; `GET /locate?seg=N&w0=&w1=[&m0=&m1=]`; `POST
/save?seg=N&cut=&end=&lead=&tail=&w0=&w1=` (answers with `take`, where the new reading is, and
`prev`, the archived take that Undo promotes); `POST /wordok {seg,w0,w1,text}`. Cleared words are
in `work/word_checks.json`, keyed to the take. Replacing a sentence keeps the ones outside it.

Test: `tools/test_booth_card_sentence.py`.

**When the booth is not ready.** Placing a sentence needs the take's word times, and whisper
stands down during a render. Cards already transcribed keep theirs between sessions, so they
open at once. Otherwise the bar turns amber with NOT READY and the reason, Listen and Re-record
are greyed out, R and Space say what they are waiting for, and it opens by itself. In the list,
the header shows how many cards are still to be checked. Recording whole cards works throughout.

## What lands on disk

- `voiceover/seg_NNN.wav`: one joined take, 48 kHz 16-bit mono, with its `.meta.json` stamp.
  Audio QC and the drift check run on this file.
- `seg_NNN.takeN.wav`: the whole take from before the cut. T lists it; Promote brings it back.
- `seg_NNN.takeN.wav`, stamped `booth-pickup`: the raw pickup. T lists it as "pickup N", to
  listen to only, because it holds just part of the card (the end after a flub, one sentence after a sentence fix). Both files count as takes, so one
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
- **Highlight**: `transcript_chars` matches the words heard before the cut to the card's words
  (matches of one word are ignored). The drift check asks whisper for word times
  (`word_timestamps=True`) and keeps them for the take they belong to.
- **Whisper stays loaded**: `whisper_worker.py` is one child process that answers one take per
  line, so only the first take pays for loading the model. The booth keeps the old hang
  protection: a take that outlasts its timeout gets the child killed and the next take starts a
  new one, and a crash is reported as that take's error. The child is replaced every 40 takes,
  and stopped during a render and after 15 idle minutes. Loaded, it holds about 2.3 GB.
- **One model on the Mac at a time** (2027-01-01): six booths opened together by tests took the
  16 GB iMac into critical memory pressure on 2026-12-30. Whichever booth has the model holds a
  lock on `/tmp/explainer-whisper.lock`. A take in another booth waits for it; the holder hands
  it over between takes, once idle for 2 s or after 60 s of back-to-back takes. Opening a booth
  never waits: if the model is in use, the warm-up is skipped. Moving between booths costs one
  model load on the next take (take to words measured at 48 to 53 s with two booths taking
  turns). `EXPLAINER_BOOTH_NO_DRIFT=1` turns the model off in both booths, warm-up included.
- `GET /pauses?seg=N` lists the cuts. `words` is `transcript` (each cut then has `char`, the
  offset in the card text where the unread words start), `pending`, `deferred` (a render is
  running) or `none` (no word times are coming: drift is off or failed). Asking moves the card to
  the front of the drift queue, and queues it once more if its take was never transcribed with
  word times (a take from before 2026-12-31, when word times began to be saved with the
  transcript in `work/drift_transcripts.json`). `POST /save?seg=N&cut=T&len=L` joins a
  pickup; `/save` without `cut` is unchanged.

Tests: `PYTHONPATH=src ~/myenv/bin/python3.12 tools/test_booth_flub.py` (synthetic audio, no mic
and no browser) and `tools/test_whisper_worker.py` (the kept-loaded child: hang, crash, error,
recycle, with a stand-in that loads no model).
