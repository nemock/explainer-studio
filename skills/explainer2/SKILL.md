---
name: explainer-studio
description: >
  Produce a YouTube-intelligence-driven, retention-engineered explainer video
  (deep dive, Shorts, a masterclass/Operator's-Guide series episode, or a
  promotional video) end-to-end on this Mac: intel sweep → Blueprint → script →
  operator recording (or Kokoro) → align → render → package → publish. Use when the
  user says "/explainer-studio <topic>", "make a video about", "run the studio
  pipeline", or asks for a Blueprint on a topic. Local/free only; the single
  allowed subscription is the operator's stock.adobe.com membership,
  human-in-the-loop. Nothing auto-posts: `publish` (YouTube), `substack` (article
  draft, never published) and `promote` (Blotato re-shares) run only when the operator
  asks. See hard rule 3.
---

# /explainer-studio — Explainer Studio pipeline

You are the **generation plane** of this system. The CLI (`bin/explainer2`) is the
**media plane** — pure Python, no LLM. You do research, judgment, and writing;
the CLI does fetching, audio, rendering. Never hand-do what a CLI verb does.

**You are expected to follow the playbooks, not improvise.** The analytical
method lives in four reference files you MUST read at the step that needs them:

- `references/blueprint-playbook.md` — read BEFORE synthesizing any Blueprint.
- `references/script-playbook.md` — read BEFORE writing any script.
- `references/spoken-humanizer.md` — read BEFORE drafting any operator-voiced
  script, and RUN as a mandatory pass before the booth (COMPEL the speech for
  the ear — hook craft, cadence, momentum; general AI-tell removal is the
  `humaner` skill's LINT.md pass).
- `references/deck-playbook.md` — read BEFORE authoring any `deck.json`.
- `references/motion-playbook.md` — the Remotion motion-graphics vocabulary (animated
  successor to the deck-playbook); read BEFORE authoring a motion spec. Engine is a
  phased build (shorts first); until it ships, the deck-playbook governs.
- `references/thumbnail-playbook.md` — read BEFORE building thumbnails (Package).
- `references/article-playbook.md` — read BEFORE the research essay
  (`package/article.md`), which is written after the upload (§8b).
- `references/masterclass-playbook.md` — read BEFORE scaffolding a multi-part
  series (Operator's Guide / Masterclass) or any episode of one.
- `references/promo-playbook.md` — read BEFORE any `promo` content type (the
  copywriting-driven commercial for one specific offer).

These files encode the methodology that makes the videos good. If your own
judgment conflicts with a playbook rule, follow the playbook and note the
conflict for the operator. Do not skip steps because they seem obvious.

## Hard rules (violating any of these is a failed run)

1. **No paid services.** No API keys, no SaaS. Adobe Stock only via the
   human-in-the-loop flow (you suggest searches; the operator downloads).
2. **Operator gates are real.** STOP and wait for approval at: Blueprint,
   Script, and Package. Never auto-proceed past a gate.
3. **The GENERATION pipeline never posts to social platforms.** Producing a video ends at
   the project dir + manifest.json. **Three declared exceptions, all operator-invoked;
   this rule does NOT block them** (clarified 2026-08-04, because the
   old flat "never post anywhere" wording contradicted a month of normal practice):
   - **`explainer2 publish`** uploads the finished video to YouTube (OAuth, channel
     `nemock`). **Every upload lands UNLISTED** for the operator's review: `--fire` defaults to
     `unlisted` (operator directive 2026-09-30), and nothing in this pipeline passes `--privacy
     private`. #67-#69 went up private because a session copied the previous video's
     meta.json; `privacy_intent` in meta.json is a record, never the switch. This is standard for every deep dive, not an exception to argue
     about. The AI-use disclosure (Studio: Details > Show more > "AI use", labeled
     "Altered content" until Sept 2026) and the pinned comment remain manual browser steps.
   - **`explainer2 promote`** re-shares already-published Shorts via Blotato (PRD N1).
   - **`explainer2 substack`** (operator request 2026-11-11) posts `package/article.md` to
     Substack as a **DRAFT** once the video is up: title, subtitle, YouTube embed before the
     first subheading, tags. It never publishes; the operator reads it through and publishes
     it in Substack. Part of the close-out checklist (§8d), so it runs for every deep dive.

   The rule that still binds: nothing auto-posts, and none of these commands runs without the
   operator asking for it.
4. **Talk-time rules:** quote `quotes.md` verbatim; adapt positions/anecdotes;
   NEVER fabricate a take, story, or statistic not in the library or the wiki.
5. **Sourced facts only.** Every factual claim in a script traces to the intel
   pull, the research wiki, or the talk-time library. No invented numbers.
6. **Numbers are spelled out in scripts** ("five hundred", not "500") — TTS
   and captions both need words.
7. **Every render and encode goes through the render queue; a session never renders
   (operator directive 2026-10-01).** The queue is a launchd agent
   (`com.brg.render-queue`, code `src/explainer2/jobqueue.py`, runner
   `tools/render_queue.py`): jobs run one at a time outside any Claude session,
   booth-show episodes first, and survive the desktop app being quit. Each job still
   takes the engine lock (`renderlock.py`), so it also serializes against
   waveform-studio and daily_beats.
   - **The heavy verbs queue themselves.** From a session, `bin/explainer2 media <dir>`
     (any run that includes narrate, align, render or mux), `bin/explainer2 shorts <dir>
     [--only <slug>] [--plan <file>]`, `bin/explainer2 narrate|align|mux <dir>`,
     `bin/explainer2 adlib <dir>` and `python3 tools/mark_stills.py <dir>` submit a job
     and wait for it, printing `SUBMITTED … / QUEUED … position N of M / RUNNING … /
     DONE …` and the tail of the job log. **Exit 0 = finished. Exit 75 = still queued
     or running after the wait (default 540 s), which is the queue working, not a
     failure:** run the `bin/explainer2 wait <job-id>` it printed. `--no-wait` returns
     at once; `--wait-secs N` changes the wait. Re-issuing the same command while its
     job is live re-attaches to that job; it never starts a duplicate.
   - **`bin/explainer2 render <dir> [--only <stages>]`** queues the long-form render
     and returns at once (`--wait` to wait). The script and timeline guards run before
     it queues, so a stale script or timeline is reported immediately.
   - **Any other render or encode** (a Remotion still, an ffmpeg splice or re-encode):
     `bin/explainer2 submit --label <name> --cwd <dir> -- <command and args>`. It runs
     under launchd holding the engine lock; a script that takes the lock itself is fine
     inside `submit`. `--no-lock` only for work that neither encodes nor launches a
     browser.
   - **Light verbs run inline:** `deck`, `deckcheck`, `manifest`, `qa`, `stills`,
     `handoff`, `validate`. `tools/html2png.py` also runs inline (a few seconds; it
     takes the engine lock itself).
   - **Never, from a session:** a raw `npx remotion render|still`; a raw `ffmpeg` that
     encodes video; two render commands in one message; `&`, `nohup`, harness
     `run_in_background`, or a hand-written `Popen(start_new_session=True)` launcher
     for a render; a polling loop. Why: a job that lives in a session's process tree
     dies with the app (the 2026-10-01 force-quit killed two renders, one of them
     another session's), and parallel jobs are how duplicates and admission refusals
     happen.
   `bin/explainer2 queue` shows running, waiting and recent jobs, the engine lock
   holder, and live claims (`render-status` prints the same). Queuing a render never
   needs the operator's go-ahead, and "queued behind X" is not a question for him
   (operator, 2026-10-01: "That is the unconditional workflow: all renders go through
   the queuing system"). Decision doc:
   `make_money/routine_changes/2026-10-01-render-queue.md`.
8. **NEVER edit `script.json` after the operator has recorded it** (added
   2026-08-10, after a near-miss). Forced alignment does not fail on a text/audio
   mismatch — it silently maps the new words onto the old audio and the video
   ships saying the old ones. If a line must change after recording, the segment
   must be RE-RECORDED. `explainer2 media` now enforces this: it refuses to run,
   writes `BLOCKED.md` naming the stale segments, and exits non-zero (§7a).
   The same holds for a Short's `hook`/`outro` in `shorts/plan.json` once the
   booth has recorded it; `media` and `shorts` both block on it (2026-09-25).
9. **Visual QA Reads previews, never full-res renders (2026-08-25).** Before
   Reading ANY rendered image for verification — a `remotion still` frame, an
   extracted post-render frame, a thumbnail, a cutout — downscale it first with
   `python3 tools/frame_preview.py <src.png>` (writes `previews/<stem>_preview.jpg`
   beside the source, ≤800 px) and Read the preview JPEG. Full-res PNGs are
   pipeline inputs only. Why: each full-res Read embeds 1–3 MB of base64 in the
   session transcript; over a long run those Reads made up ~85% of a 172 MB
   transcript and OOM'd the desktop app (13+ GB RAM, 2026-08-25). An 800 px
   preview answers every QA question (layout, legibility, annotation landing,
   color); only if it surfaces a suspected pixel-level defect, crop the region
   first and preview the crop — still never Read the full-res original.

## Environment

- CLI: `/Volumes/Casima/claudeCode/explainer2/bin/explainer2` (wraps the
  shared `~/myenv` interpreter; never install into that venv).
- Projects: `projects/<date>_<slug>/` under the repo root.
- Talk-time library (operator's voice): pass
  `--library /Volumes/Casima/claudeCode/make_money/talk_time` to `talktime`.
- **Session hygiene (revised 2026-09-25): compact, never archive.** A new video
  (or masterclass episode) may continue in the same session, and production
  sessions are never archived: continuity is worth more than a small transcript,
  and archiving has lost it before (operator, 2026-09-25). When a session gets
  long, compact it. The bloat risk is real: every image Read is embedded in the
  transcript (140–170 MB observed on 2026-08-25, re-parsed whole by the desktop
  app on open), and hard rule 9 (previews only) is what controls it. The earlier
  "one session per module, archive at ship" wording came from the 2026-08-25
  memory fix, not from the operator. Keep durable state in the project dir anyway,
  because that is what survives compaction.

## Content types (canonized 2026-07-06 — pick ONE before scaffolding)

One production system, four canonical types (`src/explainer2/contenttypes.py`
is the registry; `--content-type` on scaffold; recorded in project.json + the
manifest). The media plane is identical for all of them — a type changes which
playbooks you read, the structure/CTA rules, and what `validate` requires in
the package.

| Type | What it is | Extra playbook | Package set |
|---|---|---|---|
| `deepdive` | standalone retention-engineered teaching video (~8–17 min); the default for 16:9 | — | meta + article + linkedin + both thumbs |
| `short` | 9:16 vertical; usually a derived cut, sometimes a standalone run | — | meta only |
| `masterclass` | ONE EPISODE of a multi-part series teaching a large concept in order (15–35 min; episodes build on each other) | `masterclass-playbook.md` | same as deepdive |
| `promo` | a little commercial: direct-response piece for ONE offer/event/book (60 s–3 min, multiple CTAs) | `promo-playbook.md` | meta + linkedin + both thumbs (no article) |

Rules of thumb:
- **Ten standalone ideas = ten deep dives. One large concept split into
  ordered episodes that build on each other = a masterclass-type series.**
- **Branding for `masterclass` follows `--distribution` (2026-07-05 rule):**
  `youtube` (free) → "The Operator's Guide to X"; `paywalled` → "Masterclass".
  The word "masterclass" never appears in a free series' public copy.
- **A teaching video with a CTA at the end is NOT a promo.** `promo` is only
  for videos whose success metric is an action (register/buy/join), and it
  requires `--promotes "<the one offer>"` at scaffold.
- Recognized sub-uses, not separate types: a series/book **trailer** is a
  `promo`; a case study/teardown is a `deepdive` angle.
- Omitted `--content-type` is inferred (16:9 → deepdive, else short), so
  legacy projects and existing routines behave exactly as before.

## Pipeline (follow in order)

### 1. Scaffold
```
bin/explainer2 scaffold "<slug>" --title "<topic>" --aspect 16:9 \
  --content-type <type> --outdir <repo>/projects [--brand <SLUG>]
```
Default 16:9 for deep dives, 9:16 for Shorts-only runs. Masterclass episodes
add `--series/--series-title/--episode/--distribution` and scaffold into the
SERIES root, not `projects/` (masterclass-playbook §3); promos add
`--promotes`. Ask the operator for angle/length/aspect ONLY if not given —
one cheap confirmation, then proceed.

Landscape `deepdive`/`masterclass` scaffolds on `nemock-deep-dive` or
`brg-deep-dive` get `"sting": "outro"` in `project.json` (2026-10-22): no opening
rocket bumper, closing mark kept (motion-playbook §2F). Don't remove it.

**The canonical number is auto-assigned** from the `projects/` folder (highest
`_NN_` + 1, zero-padded) and written into the dir name + `project.json`; the
scaffold also refreshes the counter line in `channel/CATALOG.md`. So pass a slug
**without** a number (a leading number is stripped if you include one). `--number`
forces a specific number; `--force` allows a duplicate. Run `bin/explainer2 catalog`
anytime to see the derived count, next number, and per-project state — the folder
is the source of truth, never a hand-typed counter.

**Scaffold REFUSES a directory that already holds a finished episode (2026-09-03).**
If the target dir contains `README.md`, `work/render_complete.json`, `uploads.json`
or `handoff.json`, scaffold names the markers it found and exits non-zero instead of
landing on top of them. The `mkdir` is `exist_ok=True`, so before this guard a run
working from a stale "does this episode exist yet?" answer could author
`script.json`/`deck.json`/`meta.json` straight over published work and get a success
message for it (The Teardown 2026-09-03). **That refusal is the answer: the episode is
done, stop.** `--force` overrides it, and exists for a deliberate re-scaffold only —
never as a way past a surprise. A project that is merely mid-authoring (`project.json`
plus the originating sentinel, no completion markers) still scaffolds normally, so
recovering a run that died before the booth is unaffected. See
`make_money/routine_changes/2026-09-03-ttd-stale-resume-check-clobbered-published-episode.md`.

### 2. Intel sweep (media plane)
Write 4–6 search queries per the **query-expansion rules** in
`references/blueprint-playbook.md` §1, then:
```
bin/explainer2 intel <project_dir> --queries "<q1>; <q2>; <q3>; <q4>; <q5>"
```
Takes 1–3 minutes. Output: `intel/intel.json` + per-finalist transcripts and
thumbnails. If the sweep errors, check yt-dlp/network, retry once, then report.

### 3. Blueprint (generation plane — YOUR main analytical job)
Read `references/blueprint-playbook.md` IN FULL, then execute its procedure
against `intel/intel.json` (read finalist thumbnails with vision; read at least
the top-3 finalists' full transcripts). Also read `channel/learn/REPORT.md` —
our own scoreboard (refresh if >7 days stale: `bin/explainer2 learn refresh`,
then `learn retention` for the 0:30 / 1:00 watch ratio, `learn articles` for Substack and
`learn shorts` for the re-share reach per platform, then `learn report`) — and let it tiebreak title
ranking per playbook §7. Write `intel/blueprint.md` and
`intel/blueprint.json` using the playbook's templates.
**Check our own back catalogue first, from the content database, not by grepping
`projects/`** (operator request 2026-11-11): `bin/explainer2 content search <words>`
(FTS5: words, `"phrases"`, `OR`, `NOT`) returns earlier videos on the topic, best match
first, with their YouTube and Substack status; `bin/explainer2 content show <n>` gives one
video's topic, angle, premise and keywords. Use it to avoid repeating an angle and to
find the earlier video worth referencing. Run `content sync` first if anything changed
outside the verbs that refresh it.
**GATE: present the Blueprint summary to the operator. Wait for approval.**

### 3b. PLAYBOOK.md (required, same gate)
Every project carries a `PLAYBOOK.md` — the human- and AI-readable record of
why this video is the way it is (learning, reference, modeling). Create it at
Blueprint approval from `references/project-playbook-template.md`; APPEND at
every later gate (script, recording, render, publish). The Learn loop reads
§7. A project without a current PLAYBOOK.md fails review.

### 4. Research wiki (only if the script needs facts beyond the intel)
`bin/explainer2 wiki fact <name> --body "..." --source "<url>"` for each
sourced claim you intend to use.

**How to fetch (added 2026-10-17).** Search with WebSearch. Read a page or PDF with
`python3 /Volumes/Casima/claudeCode/make_money/scripts/webfetch.py <url>` (`--pages A-B` for a
PDF slice). It checks the NAS web archive first, then free routes, and calls Firecrawl only
as a budgeted last resort. It prints a file path, and you Read the lines you need. Never call
the Firecrawl MCP tools to read a page: a credit guard hook refuses them. Research subagents
spawned from this skill used about 2,250 Firecrawl credits in three weeks, mostly on
`query`-mode scrapes and whole PDFs, so **every research or fact-check subagent brief
includes this paragraph**, along with the model tier: Sonnet to read and extract claims, Haiku
for pure fetch lists. Background: `make_money/routine_changes/2026-10-17-webfetch-ladder.md`.

### 5. Script (generation plane)
Read `references/script-playbook.md` AND `references/spoken-humanizer.md` IN FULL
(the latter shapes the hook + cadence as you write, and is the mandatory CUT +
COMPEL pass before the booth). **HumanER first (added 2026-07-26):** also read
`~/.claude/skills/humaner/CONSTRAINTS.md` and the "Operator VO script" dial in
`~/.claude/skills/humaner/FORMATS.md` before drafting — the script is written IN
the operator's mined voice from the start (spoken register: And/So starts,
hedged recalled numbers, "right?" check-ins, verdict lines), not voiced after
the fact. Where spoken-humanizer's blocklist conflicts with the voice profile,
CONSTRAINTS.md wins. Stories only from CONSTRAINTS.md Part 3 or talk_time, flags honored.
**Pre-booth gate (added 2026-07-26):** before the booth is opened, the finished
script must pass all four checks: (1) grammar clean; (2) every segment/card is a
complete thought (nothing ends mid-clause or depends on the previous card to
parse); (3) the read-aloud test — read every line aloud, rewrite anything that
trips the tongue, forces a mid-clause breath, or sounds "written"; (4) the
`humaner` skill's LINT.md pass has run on the full script (CONSTRAINTS.md wins conflicts).
A script failing any check does not open the booth. Pull operator takes:
```
bin/explainer2 talktime --library /Volumes/Casima/claudeCode/make_money/talk_time \
  --topics <comma-list from the blueprint>
```
Read the candidate files it lists. Write `script.json` (schema `script/2`, see
playbook §2) with the retention map filled in. Set
`project.json: voice_source` to `operator` for flagship videos.
**GATE: show the operator the script + retention map + read-time. Wait.**

### 5b. Deck (generation plane — REQUIRED before media)
Read `references/deck-playbook.md` IN FULL, then author `deck.json` — one slide
per script segment, ids matching the script. `media` **fails without `deck.json`**
(both engines read it); it is never auto-generated. Check by hand that every
`figure`/`footage` image exists (deck-playbook §5): no tool does, and the Remotion
render drops a missing one without a word. **Do not run `bin/explainer2 deck` on a
Remotion project** (2026-10-04): it builds the legacy engine's `deck/index.html`,
which the render never reads, and checks neither fields nor images. **Then run
`python3 tools/deck_census.py <project_dir>` — the visual-variety floor
(motion-playbook §4b, added 2026-07-06 after #18 shipped as a "narrated
PowerPoint"). A FAIL census blocks the render exactly like a failed word
budget blocks the script gate; paste the tally into PLAYBOOK's deck notes.**
**Then run `bin/explainer2 deckcheck <project_dir>` (2026-10-01; in addition to the
census, not instead of it).** It renders nothing. Exit 0 = pass; non-zero prints
the slides that would render empty, fields a component would drop, malformed marks,
and a projected length outside the project's min/max. Fix every item before the
booth opens.
No separate operator gate — the deck is seen in the rendered video at the
Package gate.

**The deck is NOT the last thing before the booth — §5c is (added 2026-09-13).**
`shorts/plan.json` is authored in this same step, and a deep dive does not open
the booth without it. On #67 a session read §5b, took "No separate operator
gate" as the end of pre-production, and opened the booth with no plan; the six
shorts hook/outro cards were therefore missing and the booth had to be stopped
and relaunched. Nothing in §5c was unclear — it was simply never reached. Read
on before you launch.

### 5c. Shorts plan (generation plane — author at the Script stage, BEFORE the booth)
Read `references/shorts-playbook.md`, then author `shorts/plan.json` (3 cuts, each
with a native `hook` + `outro`). This MUST happen before recording, because the
booth surfaces the hook/outro lines as extra cards and the operator records them
in the SAME session as the long-form — a separate retrofit booth pass later is
the failure mode (#11, 2026-06-23). Validate: hooks/outros blocklist-clean
(spoken-humanizer), `hook_accent` ⊂ `hook_headline`, segments in range, and the
hook/outro lines appear NOWHERE in the long-form script (and not the cut's own
body line).
- **Picking up a scaffolded / queued project = the FULL new-video pass, not a
  script-only fix (operator directive 2026-06-22/06-23).** A `record-ready` tag in
  CATALOG is NOT trustworthy — re-evaluate from the gate down: refresh the
  blueprint to current rules, rewrite/restructure the script (new ending rules),
  re-author the deck, AND author the shorts plan — all before the booth, exactly
  as a brand-new video would. The booth pass then records the long-form AND the
  shorts hooks together.

### 6. Record (operator voice) or narrate (Kokoro)
- Operator: launch the booth with **`python3 tools/launch_booth.py <project_dir>`**,
  NOT a bare `bin/explainer2 record` run in a harness background task.
  **HARD RULE (operator directive 2026-06-23, said more than once): the booth is a
  long-lived server and MUST launch DETACHED + caffeinated** — `launch_booth.py`
  starts it in its own session under `caffeinate -ims` (the booth is not a render;
  renders go through the queue, hard rule 7). Run `bin/explainer2 deckcheck
  <project_dir>` before every booth launch; a non-zero exit means fix the deck first. A
  harness-tracked background task DIES when the machine/app suspends while the
  operator is AFK, which silently freezes the booth UI mid-record (the Stop button
  stops responding because its backend is gone). `launch_booth.py` does the detached
  launch, waits for the server to answer, prints READY, and **pops the booth tab
  in the operator's Chrome itself** (2026-07-04: macOS `open -a "Google Chrome"
  <url>`, plain `open` fallback — a fire-and-forget OS handoff, no browser
  automation). Launching the booth IS opening the tab: never tell the operator
  to open the URL by hand, and never reach for browser-control tools just to
  show the booth. Re-running the launcher on an already-open booth re-pops the
  tab (`--no-open` for headless launches). `--stop` takes it down.
  The operator records in the browser; takes save to `voiceover/` as they go (a
  restart never loses recorded takes). When done, `python3 tools/launch_booth.py --stop <project_dir>` — **pass the project.** Bare `--stop` kills EVERY booth in the 8765-8794 pool, which on 2026-09-02 took out an unrelated ig_carousel booth that had been open since 07:23 alongside the one being closed. The scoped form matches on the running `explainer2.cli record <project>` process, so a stale `work/booth_port` cannot point it at somebody else's booth.
  - **Finish signal (rewritten 2026-09-13; replaces the 2026-06-23 waiter directive):
    the session does NOT wait.** After READY, tell the operator the booth is open and
    what happens at Finish, then **end the turn**. No `--wait`, no background task, no
    `ScheduleWakeup`, no polling. The booth writes `work/record_done.json` when the
    operator clicks the green "Finish & render" button, posts a macOS notification,
    and brings this session forward (`claude://code/continue?session=<id>`; the
    launcher recorded the session in `work/booth_origin.json`). When you are
    resumed, run `python3 tools/launch_booth.py --status <project_dir>` once: DONE
    with the finish JSON, PENDING (still recording), or NOT_OPEN. Why: the old
    in-session waiter was a child of the session process, which the session reaper
    and app restarts kill silently (a third of 60 waiters since June never reported
    back); `--wait` now refuses to run inside a Claude session. Full write-up:
    `docs/booth-finish-local-plan.md`.
  - **The render runs while you are away, with zero tokens (Phase B, 2026-09-13).**
    The launchd recording watcher (`tools/recording_watcher.py`, config
    `make_money/recording_watcher/shows.json`, entry `explainer-studio`) polls every
    five minutes for a Finish sentinel under `explainer-content/projects` and the
    masterclass series dirs. On DONE it checks `voice_source` is operator, holds if
    any card is flagged `rerecord` (notifies once, texts the operator), runs the
    scriptguard (a stale card whose own take transcript shows the current wording, as
    after a booth edit made once the take existed, is re-stamped by
    `unstick_stale_script.py --verify` and renders; only an unconfirmed one texts,
    operator directive 2026-11-13: verify before alerting), then submits `phase1_render.py --profile studio` to the render queue
    (hard rule 7). The job first transcribes any takes still `unchecked` at Finish
    (`adlib --unchecked`); `unchecked` itself never holds a render and never texts. If
    that check finds a take missing its words, the job stops with no render and the next
    watcher cycle holds and texts. Otherwise it runs `media` (narrate, align, render,
    manifest, qa) and `shorts`. When it finishes it
    writes **`work/RESUME.md`**, notifies, and deep-links this session again. **On
    resume, read `work/RESUME.md` FIRST.** If it exists, or `work/render_complete.json`
    is newer than `work/record_done.json`, the render is done: do NOT run `media` or
    `render` again; go to §7's QA review and §7b. If it does not exist yet, run
    `bin/explainer2 queue` — the job is running or waiting there. **A session never
    renders an operator-voiced project itself.** After a fix that does not touch
    `script.json` (a deck fix, a renderer fix), hand it back to the watcher:
    `python3 tools/rerender.py <project_dir> --reason "<what was fixed>"`. That
    supersedes the done-markers and the watcher re-renders through the queue. It
    refuses a third use per recording, a published or partly published project, and a
    stale script. Never move `render_complete.json`, `manifest.json` or
    `results.json` aside by hand.
  - Script edits during a session need NO restart (Booth 2.0): the booth
    hot-reloads `script.json` on refresh, and the operator can edit lines
    inline in the booth (writes back to the script with a backup). **An edited
    card that is already recorded must be re-recorded** — the booth stamps each
    take's text (`voiceover/seg_NNN.meta.json`) and the render guard blocks on the
    mismatch (§7a).
  - **After Finish, `script.json` is frozen** (hard rule 8). The Finish sentinel
    carries a digest of the script's spoken content; any later edit is caught by
    the guard and the render refuses to start.
  Then read `work/adlib_report.json` — the booth drift-checks every take live
  and writes the report at Finish, and results survive a relaunch, so a card you did
  not re-record keeps its verdict (§7b). `rerecord` means the take is missing the
  card's words (`adlib.rerecord_confirmed`), not that drift is high (2026-11-03); tell
  the operator which and relaunch the booth with those cards marked:
  `launch_booth.py --rerecord <card>[,<card>] --why "<what the take missed>" <project_dir>`
  (booth card numbers, card = segment id + 1). A note on the card is not a marker: before
  `--rerecord` (2026-11-27) the booth showed red only on cards whose text had changed.
  **Ask for a sentence, not a card** (2027-01-02). If the problem is inside one or two
  sentences, don't ask him to re-read the whole card. Give the card number, quote the
  sentence, and say what is wrong with it. Turn the words yellow, then launch the booth
  without `--rerecord` (the mark flags the card and shows your reason on it):
  `tools/qa_marks.py <project_dir> add --card <n> --words "<words from the card>" --why "<what is wrong>"`.
  He clicks the yellow words in Focus Mode to hear them and presses R to redo that sentence.
  Ask for the whole card only when most of it is wrong, missing or damaged. Before you flag
  anything, and after he finishes, run `tools/qa_marks.py <project_dir>`: `cleared` means he
  listened and it sounds fine, so never raise it again for that take; `redone` means he read
  it again, so check the new reading. Yellow words you did not mark are the booth's own
  questions, not errors. A possible slip
  inside a complete take ("David" for "Donald") goes to him as a question with the
  card and the transcript, never as an instruction to re-record. Fix any real
  drift BY HAND (edit the segment, re-run narrate+align) — **do NOT use
  `--apply`** (it overwrites your spelled-out numbers and proper nouns with raw
  ASR; see §7b).
- Kokoro tier: skip record/adlib entirely.

### 6b. Assets (Adobe Stock assist — optional, never blocking)
For scenes the blueprint marked `visual: footage`, author `assets/queue.json`
(fields: slide, beat, queries[2], orientation, note, status:"pending") with
2 concrete searches per scene — name the *feeling* in the note, warn off
clichés. Then `bin/explainer2 assets <dir> open` opens the searches; the
operator downloads into `assets/inbox/` (filename prefixed with the slide id);
`bin/explainer2 assets <dir> ingest` conforms + records license provenance.
Every footage scene keeps its deck slide as fallback — render proceeds either
way.

### 7a. Script/audio staleness guard (runs first, blocks the render)
Before any stage, `media` checks that every recorded segment's audio still
matches `script.json` (`src/explainer2/media/scriptguard.py`). Two layers: the
booth stamps `voiceover/seg_NNN.meta.json` with a hash of each card's text at
save time, and the mtime of `script.json` versus the newest take is the cheap
pre-check. On a mismatch it writes **`BLOCKED.md`** naming the stale segments
with recorded-vs-current text and **exits non-zero** — no mp4, no
`work/render_complete.json`, so the recording watcher's Phase 2 never publishes.

Why it is a refusal and not a warning: on 2026-08-10 `script.json` was edited
three minutes after the operator clicked Finish, the watcher rendered ninety
seconds later, and align reported "OK, 395 words" while mapping the NEW text onto
the OLD audio. Only a human noticing the render stopped it publishing.

Recovery — move the stale takes aside so the booth asks for them again (audio and
alternate takes are preserved as `seg_NNN.oldtext.bak`), clear the watcher's
locks, relaunch the booth:
```
python3 tools/unstick_stale_script.py <project_dir> --fix --relaunch-booth
```
If the audio is genuinely still correct and only the script's *wording on disk*
changed (numerals spelled out, punctuation), assert that instead of re-recording:
`--accept <ids|all>`. Re-check with `bin/explainer2 media <dir> --recheck` (exit
0/1; deletes `BLOCKED.md` when it passes). `--allow-stale-script` overrides the
guard — the video will then say something other than what the script says.

**Shorts hook/outro cards are guarded too (2026-09-25).** The booth records them as
`voiceover/short_<slug>_{hook,outro}.wav` and stamps them like segments; the guard
compares each stamp against the current `cuts[].hook` / `cuts[].outro` in
`shorts/plan.json`. A mismatch blocks `media` (the whole render, long-form included)
and `explainer2 shorts`, with `BLOCKED.md` showing both texts. Before this, a hook
rewritten after Finish on #69 passed the guard and `shorts` would have rendered the old
hook audio under the new captions. Name a Short card to the recovery tool by its card id
or its stem: `--accept 40` (the card the booth shows as **Card 41**; ids are 0-based)
or `--accept short_ten-lives_hook`. `--fix` moves the stale take aside, moves any
alternate `.takeN` takes stamped with the old text, deletes that cut's
`shorts/<slug>/video/*.mp4`, and leaves the long-form mp4 alone unless a long-form
segment was stale as well. `--accept` re-stamps the current take only. An unstamped
Short take is reported and does not block.

### 7. Media pipeline
**Operator-voiced projects: the watcher has usually done this already, and a session
never renders them itself.** If `work/RESUME.md` exists (written by
`phase1_render.py --profile studio`, see §6), read it and skip to the QA-warnings
review below. After a fix that does not touch `script.json`, re-render with
`python3 tools/rerender.py <project_dir> --reason "<what was fixed>"` (§6), not with
the commands below. If the watcher held the render (re-record flags, scriptguard
block), `bin/explainer2 queue` and `work/RESUME.md` say why. The commands here are
for Kokoro-tier projects.

Every command below goes through the render queue (hard rule 7). One command:
```
bin/explainer2 render <project_dir> --only narrate,align,render,manifest,qa
```
It queues the job and returns at once; the script and timeline guards run before it
queues, so a stale script or timeline is reported immediately. Add `--wait` to wait
for it (exit 0 = done, exit 75 = still queued or running: run the
`bin/explainer2 wait <job-id>` it printed). Without `--only`, `render` runs
`render,mux,manifest,qa` on the cached narration and timeline. The equivalent
two-step form is `bin/explainer2 media <project_dir> --only narrate,align` (queued,
waits) then `bin/explainer2 render <project_dir>`.
**Remotion is the default engine** (motion-playbook.md) — `media`/`render`/`shorts`
default to `--engine remotion`, which outputs the final muxed mp4 directly (no
deck/mux stages) and needs the Node toolchain (`npm install` in `remotion/`). Pass
**`--engine deck`** to use the legacy JS deck engine instead (and add `deck` to the
`--only` list, since the deck engine needs `deck.json`/step 5b). Either way the
**deep-dive render runs ~15–25 min**, longer than the Bash 10-min cap; that is why it
runs in the queue, outside the session.
Then read the QA warnings in the results
JSON and fix what is fixable (deck pacing, dead air) — at most ONE re-render
cycle. When you extract frames from the finished render to eyeball the
slide-type mix, run each extracted frame through `tools/frame_preview.py` and
Read the preview JPEGs, never the full-res frames (hard rule 9).
**Then the phone test (2026-11-01): `python3 tools/phone_sheet.py <project_dir>`** (queues
itself). It tiles one frame per slide at the width an upright phone shows a 16:9 video
(390 px) and runs an advisory fill check (SPARSE / CROWDED). Read its preview at 100%; any
slide you cannot read there fails, whatever every other gate said. Rules and thresholds:
`references/visual-system.md` §5.

**Render robustness (learned the hard way on #34, then #10, then 2026-10-01).** A
render interrupted mid-encode leaves a **corrupt `work/video_16x9.mp4` ("moov atom
not found")**. A render that is a child of a Claude session dies when the desktop
app is suspended or quit (#10, 2026-06-22; two renders on 2026-10-01). The queue
runs every job under launchd, outside any session, so that no longer happens. So:
- **Check progress with `bin/explainer2 queue`** (running, waiting and recent jobs,
  the engine lock holder, tickets waiting on the lock, live claims) and
  `bin/explainer2 queue log <job-id>` for a job's log. `bin/explainer2 wait <job-id
  | project_dir>` blocks cheaply until it finishes (exit 75 = still running: issue it
  again). Never write a polling loop; global CLAUDE.md rules apply.
- A job shown as waiting, or `render-lock: engine busy … queued, waiting` in its
  log, is the queue **working** — not a hang, and not a question for the operator.
- **Killing a render: `bin/explainer2 queue cancel <job-id>`** for a queued or
  running job. For a render started outside the queue,
  `python3 tools/kill_render.py <project_dir> --fix` (it also finds `shorts`
  renders). Never a bare `kill <pid>` (2026-08-10): a render is a tree — `npm exec
  remotion render` → `node` → the whole `chrome-headless-shell` fleet — and
  killing the parent reaps only the parent; on 2026-08-10 the remotion tree kept
  rendering, reparented to init, under a lockfile whose recorded pid was dead.
- If a render died: delete the corrupt `work/video_16x9.mp4`, then re-queue
  `bin/explainer2 render <project_dir>` (narrate/align/deck are cached; the render
  redoes). Verify the final file with `ffprobe` (duration present, no moov error)
  before Package; after any deck fix re-cut affected Shorts.

**Inside every job: the engine lock (2026-06-21).** The queue runs one job at a
time, and each job also takes a machine-global `fcntl.flock` on
`/tmp/explainer-render.lock` (`renderlock.py`) around the memory-heavy
capture+encode. v1 `explainer-system` (CVG), waveform-studio and daily_beats take
the same lock, so a queued job also serializes against them (that collision
SIGTERM'd #10 mid-render). flock auto-releases when the holder dies (even SIGKILL),
so a crashed render never deadlocks anything. The LOCKFILE path MUST stay identical
across every copy of `renderlock.py`, or they won't see each other. The lock is
cooperative, so after taking it `renderlock.py` also waits for any **foreign video
encode**: an `ffmpeg` command line naming a video ENCODER (`h264_videotoolbox`,
`libx264`, …) outside its own session (added 2026-08-05 after #55 rendered
alongside two unlocked encodes and shipped a corrupt bitstream). It deliberately
does NOT match `chrome-headless-shell`: the 2026-06-21 guard that did
false-positived on idle MCP browsers and deadlocked renders — never reintroduce
that one.

**HARD RULE — never run a raw heavy ffmpeg (2026-06-23).** A hand-rolled `ffmpeg`
you run yourself (a B-roll motion splice, the SV-clip splice, any post-mux
re-encode) bypasses the lock and lives in your session. A bare-ffmpeg B-roll splice
on 2026-06-23 overlapped Founder Tip Tuesday's scheduled render, blew the 16 GB
budget, and got OOM-killed mid-write; a harness-backgrounded splice was killed when
the app was suspended. Submit it to the queue instead:
```
bin/explainer2 submit --label splice --cwd <project_dir> -- ffmpeg -y -i <in.mp4> … <out.mp4>
```
It runs under launchd holding the engine lock, so it neither encodes alongside a
render nor dies with the app. A multi-step splice can be a `.py` that you submit
the same way (`-- python3 <splice.py>`); if it calls `renderlock.run_locked`
itself, that passes through. A stream copy (`-c copy`) that encodes nothing is
the only ffmpeg that may run inline.

### 7b. Ad-lib drift check (REQUIRED before Package — operator-recorded videos)
The operator records with flexibility: they cut, add, and rephrase live, and that
freedom is intentional. But captions are generated from the recorded script
**snapshot**, so any live deviation leaves captions showing words that weren't
said (or missing words that were).

**The booth now does this check live (2026-07-03 — the standalone stage is
retired as a mandatory step).** Every take gets a whisper drift badge in the
booth, and clicking Finish writes `work/adlib_report.json` from those results —
same schema as the old stage, plus an `"unchecked"` list for any cards whose
in-booth check didn't complete (Finish landed first, deferred behind a render, or
a worker error). Transcripts persist per take in `work/drift_transcripts.json`
(keyed by stem, the wav's mtime and its size), so a relaunched booth restores every
unchanged take's verdict from its stored transcript, recomputed against the card's
current text, and re-checks only a re-recorded card (2026-11-03).

**Re-record markers and "Approve take" (2026-11-25).** A card that needs the mic again
gets a red border and a `↻ needs re-record: <why>` chip. It is marked for one of three reasons:
a request (`work/rerecord_request.json`, written when the recording watcher reopens
the booth for a publish block or by `launch_booth.py --rerecord`, cleared by any newer take),
a take stamped against older card text (never a card conformed to its take, `adlib_applied`,
which the render's script guard exempts too; 2026-11-27), or a drift check that found the card's words missing. Focus Mode opens on the
first marked card. Any flagged card offers an **Approve take** checkbox: the operator's
ruling that this exact take says the card. It is stored in `work/take_approvals.json`
(keyed to the take's mtime and size, so a new take starts unapproved), stamps the current
text for the script guard, and makes the adlib check report the card `approved`, never
`rerecord`. Tests: `tools/test_booth_rerecord_marks.py`.

The studio render fills the gaps itself: phase 1 starts with `adlib --unchecked`
inside its queue job, before anything renders. A card still `unchecked` after that
means whisper could not read it, and `work/RESUME.md` names it. So before packaging:
**read `work/adlib_report.json`**; only if it's missing or still has `unchecked`
entries, run the fallback:
```
bin/explainer2 adlib <project_dir> --unchecked   # only the takes with no verdict; keeps the other rows (queued, hard rule 7)
bin/explainer2 adlib <project_dir>               # LAST RESORT — re-transcribes everything, rewrites the whole report, drops the Shorts cards' rows (queued)
```
A flag stays until the take changes, because Finish recomputes it from the stored
transcript: relaunching the booth and clicking Finish no longer clears it. To accept a
flagged take, the operator has to say so; then edit the report by hand, setting that
row's `status` to `adlib` and removing its id from `rerecord`. A later Finish flags it
again.

Either way, review per segment (`drift`, `script_text`, `asr_text`; a row filled in
after Finish carries `script_text` only if the take has a text stamp) and
separate **recognizer noise** from **real drift**:
- **Noise — IGNORE.** Spelled-out numbers transcribed as digits ("seventy-five
  billion" → "$75 billion"), "A.I."/"I.P.O." losing their dots, contractions,
  and proper-noun mishears ("Anthropic" → "And Tropic"). The script is correct;
  do not touch it. (Whole-segment drift of even ~10% is usually all noise.)
- **Real drift — FIX.** A contiguous phrase in the script the operator plainly
  didn't say (a cut), or a genuine rephrase. To find these past the noise, diff
  *content words* (drop numbers/proper nouns/short function words) script-vs-asr.

**Do NOT use `--apply`.** It rewrites every flagged segment to the raw ASR text,
which would replace your correct spelled-out numbers and proper nouns with digits
and mishears. Fix real drift **by hand**: edit that segment's `text` in
`script.json`, then **re-run `narrate` + `align`** — editing `script.json` alone
is not enough, because captions/align read the snapshot in `work/segments.json`,
which only `narrate` regenerates. Captions are a sidecar file; the deck video does
NOT need re-rendering for a caption-only fix — **unless the fixed segment is used
in a Short, in which case re-cut that Short.**

### 8. Package

**RUN THE `humaner` SKILL FIRST, and write ALL reader-facing text inside that one
invocation** (operator directive, restated 2026-08-04). It is a hard requirement with no
exceptions, and never an approximation from memory of CRAFT/VOICE/LINT. The point is not
dodging AI detectors; it is writing better text.

What must go through it: **`article.md`, `linkedin.md`, the `meta.json` `description`, the
`meta.json` `pinned_comment`**, the spoken script, shorts hook/outro lines, and thumbnail
headline words. What need not: tags, chapter titles, slugs, internal notes.

The `description` is the one that gets missed, because `meta.json` looks like metadata. It
is prose on a public page. On #54 the article and linkedin got the pass and the description
and pinned comment did not, purely because meta.json was authored first. **Order fixes it:
invoke the skill, then write every reader-facing artifact in that pass.**

Write the title (blueprint-playbook §7) and description/chapters (§8) into `meta.json` (the
manifest merges it). **Thumbnails: read `references/thumbnail-playbook.md`, then
build the two 1280×720 cards (a = live, b = promo reuse) into `package/thumbnails/`: Magnific base (§2d) →
the headline overlay as ONE editable Magnific design with a page per card (§2e, since 2026-11-28) →
`tools/thumb_design.py fetch` per page. Give the operator the design's link. The HTML card →
`tools/html2png.py` is the fallback.** **Then one vertical 1080×1920 thumbnail per cut Short (thumbnail-playbook
§10, adopted 2026-10-02):** regenerate thumb A's scene tall in Magnific as
`package/thumbnails/shorts/base_9x16.png`, write each cut's `thumbnail_text` +
`thumbnail_sub` in `shorts/plan.json` inside the same humaner pass, and render with
`tools/shorts_thumbnail.py <dir> --render` through `explainer2 submit` (myenv python). It fails
on text over the face or outside the safe zone; then read its `sheet.jpg`. The API cannot set a
Short's thumbnail, so each card goes on in Studio, with AI use set to No in the same visit. For a
Short posted through the promote routine the post queue does this itself after the upload
(`make_money/post_queue/shorts_card.py`, 2026-10-28; thumbnail-playbook §10). To post a cut Short to YouTube directly, give its cut dir
(`shorts/<slug>/`) a `package/meta.json`: title from `shorts/plan.json`, a short humaner-passed
description ending in the full video's link, `"video": "video/explainer_9x16.mp4"`,
`"playlist": null`, and no `thumbnails` key. Then run `bin/explainer2 publish <cut dir> --fire
--privacy unlisted`; a `short` project without a thumbnail gets a note, not a blocking warning
(2026-10-18, Product Leadership module 12).

> **Two keys `publish` actually reads, and neither is the obvious one (2026-08-05).**
> `meta.json` MUST carry:
> ```json
> "category_id": "28",
> "thumbnails": { "a": "thumbnails/thumb_a.png", "b": "thumbnails/thumb_b.png" }
> ```
> `publish.py` reads `meta["category_id"]` and `meta["thumbnails"]["a"]`. It does **not**
> read `"category": "Science & Technology"` — that string is decorative, and a meta.json
> carrying only it uploads into the default category with no custom thumbnail. **#55
> shipped exactly that way**: `thumb_a.png` was built, validated and never sent, and the
> `warnings` array came back empty because the missing-thumbnail check only fired when a
> thumbnail was *declared and absent*, not when none was declared. Paths are relative to
> `package/`. `category_id` is **28 = Science & Technology**, the channel-wide setting as
> of the 2026-08-05 sweep. `publish` now warns on the no-key case, but the warning is a
> backstop — write the keys.
**GATE: present the package. Wait for the operator.**

**ORDER IS LOAD-BEARING: Package must be COMPLETE before `publish` runs.** `publish.py`
attaches `package/thumbnails/thumb_a.png` to the upload itself (see `_thumb_for_upload`) —
nobody does it by hand. It can only attach a file that exists at upload time, so:

> render → shorts → **package (meta + thumbnails, Shorts thumbnails included + linkedin)** →
> `validate --pre-upload` → `publish --fire --privacy unlisted` → **article (research essay,
> §8b) → `validate` → `substack --fire`**
>
> The article moved AFTER the upload on 2026-11-12 (operator): it is now an in-depth
> research essay that links the live video, and the Substack draft is its review gate.
> `validate --pre-upload` skips `article.md`; the full `validate` runs once it exists.

Publishing first strands the video with no thumbnail and the dry-run reports
`thumbnail_A: null`. That happened on #54 (2026-08-04). If a package deliverable looks
impossible to produce, **re-read its playbook before reordering the pipeline around it** —
the reorder there was caused by wrongly believing the thumbnail base had to come from the
operator (see thumbnail-playbook §2d).

**Shorts (their own medium — read `references/shorts-playbook.md`).** Shorts are
NOT clips of the long-form: each cut reuses the long-form body audio but gets a
**separately-recorded native hook + outro** (short-form best practices). So the
`shorts/plan.json` (3 cuts, each with `segments` + a `hook`/`hook_headline` + an
`outro`, `ending: "loop"` by default) is authored **at the Script stage**, so the
booth records the hooks in the SAME session: the booth (launched via
`launch_booth.py`, §6) surfaces them as extra cards (saved to
`voiceover/short_<slug>_{hook,outro}.wav`), then
`bin/explainer2 shorts <project_dir>` (queued, hard rule 7; one cut with
`--only <slug>`) assembles hook → body → spoken outro per cut — rendered through
the **Remotion motion engine by default** (kinetic hook, synced captions, animated beats;
motion-playbook.md), with `--engine deck` for the legacy deck look. A cut with no
hook/outro falls back to the legacy lift + silent end-card.

**A Short reuses the long-form's slides, so a wide document `figure` needs a portrait
twin (2026-09-25).** A 2.8:1 docshot renders as a ~640×230 strip in 9:16, and #69's
'ten-lives' and 'the-checkbox' Shorts showed court text nobody could read on a phone,
zooms included. Before cutting Shorts, every `figure` on a slide the plan lifts that
carries text (a PDF excerpt, a web grab) gets `image_9x16` (≈1:1 to 4:5, from
`tools/docshot_portrait.py`), plus `marks_9x16` and `moves_9x16` measured off THAT image.
`shorts` swaps them in and never carries landscape marks onto the portrait image.
Fields, the width rule and the fallbacks: deck-playbook §4b. Then frame-check each Short
at 800 px previews (hard rule 9) and read `shorts: ... WARNING` lines in the output: a
dropped landscape mark or move is reported there.

### 8b. Article (generation plane — the research essay, AFTER the upload)
Runs once `publish --fire` has given the video its URL (operator directive 2026-11-12).
Read `references/article-playbook.md` IN FULL, then research and write
`package/article.md`: an **in-depth research essay, 3,000–4,500 words, that answers the
video's question further than the video could** (primary sources, the strongest
counter-argument, what the video compressed), not new topics. New facts are welcome
only through the playbook's §1b research pass: verified, written to the research wiki
with provenance, linked inline, listed under `## Sources`, and **every cited web page
snapshotted with `tools/ref_snapshot.py`** (validate enforces it). Then `validate` and
`bin/explainer2 substack <dir>` → `--fire` (§8d step 2b); the Substack draft is the
article's review gate. (This replaces the "same facts as the video, 1,800–2,500 words"
companion.) **HumanER first (added 2026-07-26; this article type is exactly
what got flagged 100% AI on 2026-07-25):** before drafting, read
`~/.claude/skills/humaner/SKILL.md` + `CONSTRAINTS.md` (section 1.10 written register)
+ the Substack dial in `FORMATS.md`, and draft in voice from the start — watch
the seven architecture tells (max one landed line, no coined frameworks or
callbacks, uneven paragraph rhythm, a parked digression, hedged recalled
numbers, verified stories only, no manufactured intimacy). **Then run the
`humaner` skill's LINT.md pass as the mandatory lint — the actual pass, not a
from-memory self-check — and apply its edits except where they conflict with
the voice profile; CONSTRAINTS.md wins conflicts.** Set `humanized: true` in the
front matter once done. No render gate — the operator reviews it as the Substack draft.

### 8c. Social share copy (generation plane — `package/linkedin.md`)
Every produced video gets a `package/linkedin.md`: ready-to-paste intros the
operator pastes by hand when sharing the video on LinkedIn (or anywhere). The
tool never posts — this is copy for a human to use.

Write **three** distinct hook-first options, each a different angle on the same
video (e.g. the core idea / a contrarian hook / "the proof, not the pep talk").
Rules:
- **Hook-first.** The first line is all that shows before "see more," so lead
  with the sharpest line, not setup.
- **Short.** A few short paragraphs per option, then the video URL, then **3 to 5
  hashtags** (operator directive 2026-08-03, raised from ~3; trim for other
  platforms). The count is set here, not by HumanER: hashtags are packaging, and
  HumanER dropped its hashtag counts on 2026-09-27 to stay a writing skill.
- **ALL THREE options carry the URL.** Each one is a standalone paste, so each
  needs the link inside it. Do not write "link in the comments" and do not put
  the URL only in the header: the header line is a convenience for the operator,
  not part of what gets pasted.
- **The live URL goes in inline.** If the video isn't public yet, leave a clear
  `<URL>` placeholder and note it; backfill the real link once it's live.
- **Operator voice, not hustle-bro.** Measured, honest, the adult-in-the-room
  take (see the talk-time library + the article). No fabricated claims, no
  numbers the video didn't earn.
- **Draft via the HumanER LinkedIn dial** (`~/.claude/skills/humaner/FORMATS.md`;
  clean register, affirm-then-deposit is for comments — posts open on the hook),
  **then run the `humaner` skill's LINT.md pass** (no em dashes, no clichés, no AI
  tells) — CONSTRAINTS.md wins conflicts.
End with a one-line *Voice note* describing the register, for the operator's
reference. No render gate — it's text, reviewed in place. (Mirror the format of
an existing `package/linkedin.md`, e.g. video #07's.)

### 8d. Package completeness — `validate` enforces it
A complete package is generation-plane deliverables, none produced by a
media stage (so nothing else guarantees they exist — that's how #16 shipped
without `linkedin.md`, 2026-07-04). For a deep dive or masterclass episode
that's FOUR: `package/meta.json` · `package/article.md` · `package/linkedin.md`
· `package/thumbnails/thumb_a.png` + `thumb_b.png` (a = live, b = promo reuse), plus, once
the Shorts are cut, `package/thumbnails/shorts/<slug>.jpg` for each (projects dated
2026-10-02 or later; earlier ones get an advisory). The set is
per-content-type (promo drops the article; standalone short needs meta only —
`contenttypes.py` is the registry and validate reads it).
**Run `bin/explainer2 validate <project_dir> --pre-upload` at the end of Package,
before `publish --fire`** (the article doesn't exist yet; the flag skips it), **and the
full `validate` once the article is written, before `substack --fire` and before any
promo.** It checks the manifest handoff AND the package files (and, from 2026-11-12, a
reference snapshot for every source the article links), and fails with the specific
missing path. (It is engine-correct: the
remotion default produces no `deck/index.html`, and validate no longer requires
one.) Treat a non-`ok` validate as a blocker — do not present the package gate
or start an upload until it returns `{"ok": true}`.

Upload-flow checklist (operator-approved Chrome tag-team on the iMac Chrome;
the operator drags the video + both thumbnail PNGs, you drive the form; the
tool itself never posts): every deep dive gets (1) title/description/tags from
meta.json. The upload form PRE-FILLS channel-default tags that include
cross-channel contamination from the operator's OTHER ventures (climate /
energy / medtech: "methane reduction", "climate tech", "waste to energy",
"robotics for good", "surgical robotics", "AI in clean tech", and the like).
**This channel has nothing to do with climate or medtech — ALWAYS strip those
off-topic defaults, every upload** (operator directive 2026-06-20). Keep only
on-topic founder/business tags, add the video's meta.json tags, and stay under
the 500-char cap; (2) AI-disclosure answered honestly (operator voice + licensed stock +
motion graphics = No); (3) an end screen (subscribe + video) over the payoff
slide — "Import from latest video" is the fast, series-consistent path;
(4) **added to the "Deep Dives" playlist — standing operator rule, 2026-06-12**;
(5) **thumb_a only. A/B Test & Compare is RETIRED** (operator, 2026-07-26,
re-confirmed 2026-08-20): the channel's per-video volume never reaches
significance, so it buys friction and not information. thumb_b is still built,
as a PROMO asset the operator uses by hand for social and the newsletter. The
2026-06-19 "always A/B, never ask" rule this replaces stayed live here for four
weeks after the decision, because the retirement was recorded in the thumbnail
playbook and nowhere else; (6) visibility is the operator's call — never set
Public / schedule-Public without an explicit go.
- **Title/description gotcha:** YouTube REJECTS angle brackets (`<` / `>`) in
  the title and description (error "Angled brackets aren't allowed"). Write
  "over $2B" / "40 percent-plus", not ">$2B" / "40%+", in `meta.json` and when
  typing the form.
- **Retitling a published video (2026-12-19):** `bin/explainer2 publish <dir>
  --set-title "<new title>" --reason "<why>"` shows old → new and the live view count;
  add `--fire` only once the operator has approved that exact title. It changes the title
  alone, logs the change to `channel/learn/retitles.json` and keeps the old title in
  `meta.json` `title_history`. For a video outside an explainer2 project (the Dailies),
  use `--video-id <id> --channel <key>` instead of `<dir>`; it is logged only. The tool
  refuses a video whose channel isn't the target. Retitles go to the operator as an
  old → new list first, never one at a time unasked. Record:
  `make_money/routine_changes/2026-12-19-retitle-pilot.md`.
- **Close-out checklist — do ALL of it the moment the video goes live, in the
  same sitting (operator directive 2026-06-21: "when a project is closed out, all
  of that information is updated, so we never have to backfill again"). Skipping
  any of these is what causes drift and painful reconstruction later:**
  1. `package/meta.json` → set `youtube_url` to the real `youtu.be/...` link.
  2. `package/linkedin.md` → replace the `<URL>` placeholder with the live link.
  2b. **Research essay, then the Substack draft (operator requests 2026-11-11 and
     2026-11-12), deep dives and masterclass episodes.** This is the last part of Package,
     not an afterthought: write the article now (§8b), run the full `validate`, then
     `bin/explainer2 substack <project_dir>` (dry-run: shows the title, subtitle, tags and
     where the embed lands, and lists the publication's tags), then the same with `--fire`.
     It reads the video from meta.json `youtube_url` and the tags from the article's
     `substack_tags` front matter (article-playbook §3), puts the YouTube embed right before
     the first subheading, reads the draft back to verify, and records `substack_draft_id` +
     `substack_draft_url` in meta.json. Give the operator the draft URL; **the operator
     publishes it, never this pipeline** (no code path calls Substack's publish). A second
     `--fire` refuses while meta.json records a draft (`--redraft` overrides). It talks to
     Substack through the `substack` MCP server's config in `~/.claude.json`, so a
     Substack sign-in problem shows up there.
  2c. **Content database** (`channel/content.db`, operator request 2026-11-11): `publish
     --fire` and `substack --fire` refresh it themselves. The operator publishes Substack
     drafts on his own schedule, often from another computer, so a launchd agent
     (`com.brg.substack-index`, 21:30 nightly, zero LLM calls; 2026-11-28) runs
     `bin/explainer2 content substack --write`: it matches the publication's posts to
     videos and series episodes (by the YouTube id they embed, then by exact title) and
     records `substack_url` + `substack_published_at` in meta.json, then re-syncs. Run it by
     hand only when a publish must show up before tonight's run.
     `bin/explainer2 content status` lists every video with where it is posted. The
     database is an index rebuilt from the project dirs; meta.json stays the record, so a
     fact the index should know (a LinkedIn post: `linkedin_url`, `linkedin_posted`) goes
     into meta.json, then `content sync`.
  3. **`channel/CATALOG.md` — the master local record. MOVE the row out of the
     queue into Published / Made and fill ALL four columns:** the **final
     published title** (it usually differs from the blueprint working title — use
     exactly what's on YouTube), the project dir, the **`youtu.be/...` URL**, and
     the **posted date** (read it off the Studio content page; don't guess).
     Never leave `(fill)` once you have the value.
  4. **Regenerate the promotions ledger:** `bin/explainer2 promote report
     --projects-dir <projects>`. This rewrites `promotions.json` + `PROMOTIONS.md`
     so the just-produced video flips from *(not promotable)* to promotable — it
     now has cut Shorts AND a resolvable URL (the two promotability conditions,
     §9). Skip this and the ledger stays stale and the back-catalogue promoter
     (§9) silently skips the video. (The *(not promotable)* tag is correct only
     for scaffolded-but-unproduced dirs.)
  5. Record in PLAYBOOK §7, then commit all of the above together (including the
     regenerated `promotions.json` + `PROMOTIONS.md`).
  Rule of thumb: a folder with both `package/` and `video/` is *produced*; once
  it's uploaded it is *published* and MUST live in Published / Made, never the
  queue. If CATALOG and `projects/` ever disagree, `projects/` is ground truth —
  reconcile. Launch distribution of a NEW video's Shorts is a SEPARATE
  human-in-the-loop step (the blotato-crosspost skill / `bin/explainer2 shorts`
  then Blotato). Re-sharing the back catalogue later is §9 below.

### 9. Promote (re-share already-published Shorts — `bin/explainer2 promote`)

Keep the back catalogue circulating: on demand, pick a produced+published video
and re-share ONE of its Shorts with fresh wording, tracked in a global ledger so
nothing is over- or under-promoted. It is fine — the point — to re-share a Short
more than once as the library grows; each re-share gets reworded so it never
reads as a duplicate.

This is the ONE place the tool posts to social directly (PRD N1 declared
exception, 2026-06-20). The caption rewrite (step 2) is a Claude step, so a
human/Claude must always be in the loop — never wire `promote post --fire` into
a dumb cron that reposts without fresh captions. A **scheduled Claude routine is
sanctioned** (decision 2026-06-22): the `explainer2-promote-daily` task fires
8:00 AM ET, and because a scheduled run *is* a Claude instance, it writes fresh
per-platform captions each morning — honoring the in-the-loop rule while keeping
the back catalogue circulating hands-off. Run by hand any time too.

Flow:
1. `bin/explainer2 promote select` → picks the next video + Short. Rotation:
   never-promoted videos first, then least-recently-promoted; within the video,
   the least-recently-posted Short. Override with `--video <slug>` / `--short`.
   Returns the mp4 path, resolved video URL, target platforms, and
   `prior_captions` (the do-not-repeat list).
2. YOU (generation plane) write FRESH captions **inside a `humaner` skill
   invocation** (Skill tool; it owns voice, cadence, and the AI-tell lint — don't
   re-derive them). Per-platform, distinct from `prior_captions` (reword, don't
   shuffle; Reddit/X punish near-dupes). Set `url_comment` for X/Bluesky/Threads —
   it posts as a reply-comment on X and Threads, and inlines into the Bluesky text,
   which is link-only (no media, 300 chars including the URL). Put the URL in the YT
   description and inline in the IG and Facebook captions (neither can
   auto-comment). Write a plan JSON:
   `{video_slug, short_slug, video_url, short_mp4,
   posts:[{platform, caption, url_comment?, extra?}]}` (no `scheduled` field —
   the local post queue owns all timing; `extra` carries
   platform-specific fields — `mediaType:"reel"` for IG and Facebook;
   `title`/`privacyStatus`/`shouldNotifySubscribers`/`isMadeForKids` for YouTube.
   Facebook posts to the FWF Page; its `pageId` is resolved from the routing table,
   so you don't set it in the plan).
3. `bin/explainer2 promote post --plan plan.json` → **dry-run by default**: prints
   the queue spec it would enqueue. Review it (this is the confirm step).
4. `... promote post --plan plan.json --fire` → uploads the mp4 once and hands the
   spec to the LOCAL post queue (`postq.py enqueue` — the dispatcher places the
   posts and `reconcile.py` records live URLs later; nothing publishes at fire
   time), and logs each platform to the ledger so the rotation advances. Direct
   Blotato submission survives only in `post-direct`, the broken-run escape hatch —
   never the normal path (queue cutover 2026-08-08).
5. `bin/explainer2 promote status` / `report` → library promotion state and
   regenerates `PROMOTIONS.md`. Ledger of record: `<projects>/../promotions.json`.

Notes: Blotato key from `BLOTATO_API_KEY` env, else the blotato MCP config —
never hardcode it. **Account and Page ids are never written here or in the plan.**
They resolve from brand `fwf` in the post queue's routing table,
`make_money/post_queue/targets.json`, which is the only place they are allowed to
live — `promote.py` kept its own copy until 2026-08-26 and it went stale. If a post
401s or is held for a disconnected account, fix the row in `targets.json`. A video
must have a
resolvable URL (meta `youtube_url`, else a youtu.be link in meta/PLAYBOOK) AND
cut Shorts to be promotable — `status` flags what isn't (e.g. backfill a missing
`youtube_url`).

## Failure behavior

Any stage fails → report the failed stage, its error, and what you tried. Do
not silently fall back to a different toolchain. Do not switch voices, models,
or services to route around a failure without asking.
