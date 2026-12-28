# Visual system — type scale, lit paper, layout, visual QA (paper worlds)

**This file owns** how big type is, how paper is lit, how a slide uses its space, and how a
rendered video is checked at the size it is watched. motion-playbook (what moves, and why),
deck-playbook (what to author) and the papercraft specs point here instead of restating it.

Origin: the 2026-11-01 visual upgrade (decision doc
`make_money/routine_changes/2026-11-01-visual-upgrade-phone-type-lit-paper.md`). #79 was the
channel's most-viewed video, and on a phone its headlines were unreadable over a mostly empty
frame, and its post-its still read as rendered boxes.

---

## 0. Which worlds this applies to

**Every theme, by default** (operator 2026-11-05: "update everything moving forward"). Two world
tokens in `remotion/src/brands/papercraft.ts`:

| token | what it turns on |
|---|---|
| `phoneType` | the type scale below, the slide heading, content sized to the space, 44 px captions |
| `lit` | lit paper: real fibre, a light falloff across each sheet, two shadows from one light |

Both are set on `PAPER_FWF`, the world `paperWorldFor` falls back to, so a theme with no map entry
(`midnight`, `cut-bond`, one added tomorrow) is on the scale without anyone deciding it.
`tools/test_type_floor.py` fails on any theme in `themes.py` that does not resolve to `phoneType`,
and on any bare size under the floor in any component. Opt-in by theme is how the daily stayed on
23-28 px for four days after the upgrade shipped, with every gate green.

**Continuous improvement: forward only.** An engine improvement reaches each show at its next
render, with no per-show step. **Published videos stay as they are:** never re-render one just to
pick up a visual change. One consequence is expected and fine: a series can change look between
episodes (PM Guide changes at module 6), and a re-render forced by a fix to a published video
picks up the current look. Every render leaves `work/phone_sheet.png` and puts its flagged slides
in the QA warnings (§5), so what to improve next comes from what actually shipped.

**Each theme has its own render path; a change has to reach all of them.** Four separate component
sets: Paper* (deep dives, guides), `Cvg*` (the daily, the weeklies, Circumvent; §4a), the classic
components (`TextScenes`, `StepFlow`, `CTA`; `brg-deep-dive`, `midnight`) and `Chem.tsx` (Cut & Bond's
element Shorts, which size off frame WIDTH). When a visual rule changes, look at a real frame from
each, and say plainly which did not get it.

`papercraft-matrix` is a dark-page world: a lone kicker sits on the page, so `PaperData`'s
heading takes the page's light ink there (`world.page ? hookInk : ink`), found on the proof.
Prove any change on stills of the shows it touches first (§6). Branding stays theme-keyed
(colour, sting, CTA, wordmark); legibility is not branding, so it is not.

## 1. The phone test (the rule everything else serves)

A 16:9 video on a phone held upright is **about 390 pt wide**. A 1080 frame shrinks by ~0.2.
Small type reads from about 9–10 pt on a phone, which is **about 48 px in a 1080 frame**.
Anything a viewer must read is at least that. #79 shipped kickers at 32 px (6.5 pt), note
sub-lines at 22 px (4.5 pt) and captions at 28 px.

The floor is the minimum, not the target. **Our own text and elements fill the band above the
captions** (operator 2026-11-14, #85: "when we render our own text and elements, we are
underutilizing the visual space available on the screen"). A slide the engine draws itself (a
statement, quote, hook without art, reframe, compare, list, statgrid, closing card) sizes its
words to the space it has, through `fill()` (§2), up to about 0.15 of the short side (162 px). A
screenshot or document crop is the exception: it is as small as its source makes it, and that is
accepted. The fill check (§5) still flags a wall of type as readily as an empty frame.

## 2. The type scale (`remotion/src/type.ts`)

Sizes are **roles**, fractions of the frame's SHORT side (so 16:9 and 9:16 share a scale).
`size` is the natural size, `min` the phone floor that fitted text never goes under.

| role | use | size → px at 1080 | floor |
|---|---|---|---|
| `display` | the one big term/line a slide is about (define term, reframe "after") | 0.096 → 104 | 0.072 |
| `heading` | the slide's headline (see §2a) | 0.080 → 86 | 0.064 |
| `label` | the main words on an object: note, card, tray value, list item | 0.062 → 67 | 0.048 |
| `body` | a sentence set as reading text: a definition, a stat label | 0.047 → 51 | 0.042 |
| `sub` | an object's second line, an edge label, a tray header | 0.041 → 44 | 0.038 |
| `eyebrow` | the small caps line ABOVE a heading | 0.040 → 43 | 0.038 |
| `annotation` | hand-drawn mark labels | 0.040 → 43 | 0.038 |
| `caption` | a figure's caption line | 0.044 → 48 | 0.040 |

Burned-in captions: 44 px in 16:9, 61 px in 9:16 (engine `captionFontSize`).

**Fitting to the space (2026-11-14):** `const {fill} = useTypeScale();` then
`fill(text, boxW, boxH, legacyPx, {max, min})` returns the LARGEST size, up to `max` of the short
side (default 0.15), at which `text` word-wraps inside the box, never under `min`'s floor (default
`heading`). The wrap is estimated (0.58 em per glyph, generous for 800-900 weights so it errs toward
fitting). PaperStatement, PaperHook (no image), PaperCompare, PaperBookCTA (no cover) use it;
PaperReframe and PaperList size by the same rule inline (width cap from the longest line, height
shared between rows). The length tiers in `headline()` stay for a label over art.

**In a component:** `const {ts, floor} = useTypeScale();` then
`fontSize: ts('label', height * 0.03)`. The second argument is the component's old literal, kept
as the record of what the role used to be. Never add a bare `height * 0.0NN` or `width * 0.0NN`
under 0.044: `tools/test_type_floor.py` fails on any.

### 2a. Kicker → heading

The deck's `kicker` has two jobs:
- **alone** (no `title`/`headline` on the slide): it IS the headline. Set in ink, `heading`
  size, sentence case as authored, balanced wrap. (#79: "Three-SAT", "Two bets".)
- **above a title**: it stays an uppercase green eyebrow, at `eyebrow` size.

Author kickers knowing this: a lone kicker should read as a headline ("Two bets"), not a
label ("SECTION 2").

### 2b. Heading face

Headings can take a display face via project.json:
`"heading_font": {"family": "Fraunces", "file": "fonts/fraunces-latin.woff2"}` (file under the
render's public dir). Absent → the system sans. Trialed 2026-11-01: Fraunces, Bricolage
Grotesque, Archivo (all OFL); **no face chosen yet** — the operator's call. Body, labels and
captions always stay in `BRAND.font`.

## 3. Lit paper (`PaperNote.tsx` → LIT PAPER)

The substrate library (papercraft-substrate-plan.md) put real generated paper under every
card and note. On screen it still read as boxes because the tint step lifted brightness
(washing out the paper's own light and grain), background removal stripped the cast shadow
and each component added one flat CSS blur, and nothing lit the object itself. On `lit`
worlds:

1. **Tint after a contrast lift**, not a brightness wash: `grayscale(1) contrast(1.32)
   brightness(1.07)` then the multiply tint. Fibre survives.
2. **A light falloff across every sheet** from the world's one light (upper left,
   papercraft-motion-spec §6): a soft-light gradient masked to the paper's own edge, pre-
   mirrored for flipped takes so the light never jumps.
3. **Two shadows from that light**: a tight contact shadow and a soft cast shadow.
   `litShadowFilter(U, lift)` for cut-out shapes, `litBoxShadow(U, lift)` for rectangles.
   `lift` > 1 for objects higher off the table (a figure mount, the number card).
   No other shadow values on a lit world; the old blurred-ellipse contact shadows switch off.
4. **Ink printed into the paper** (`mix-blend-mode: multiply` on text over paper).
5. **Cut-paper corners**: radius ≤ 6 px, never a 20–26 px UI radius.
6. **No CSS surfaces left**: compare headers are tinted paper labels, counter chips are card
   stock, the table's laid sheets are card stock, the footage window is a mounted print.

## 4. Layout: use the space

- **Schematic** (`Schematic.tsx` LAYOUT): notes widen up to 1.3× (squares do not), and the diagram
  spreads into the band between the heading and the captions, x and y independently, keeping the
  author's relative placement. Then a SEARCH, largest type first, takes the first arrangement where
  no two notes touch and no word overflows its note, narrowing notes or giving up forced squares
  (all of them together, since they are usually peers) before giving up type. Never shrink a note
  in place to clear a collision: the text wraps taller and collides more (PLG module 12's stack).
  Only when nothing at the floor fits do the last tiers go under it, because notes printed over each
  other are worse than notes a little small. **Author around it:** at most four stacked notes
  with sub-lines; five (ISO module 12) belongs on two slides. Both aspects run this search.
- **9:16:** size off the SHORT side, never `height * k`, which is nearly twice as big there. Items
  that sit side by side in 16:9 stack (`StatGrid`, `StepFlow`); a track or a lone word never runs
  wider than the frame (`StatCounter`, `PunchWord`).
- **Figure**, 16:9: the art takes what the heading (at its floor, 69 px) leaves of the band above
  the captions, 0.24–0.46 of frame height. An authored `caption` sits BESIDE the art, in the empty
  side of the frame; under the art it printed beneath the burned-in caption pill, and PLG carries one
  on most figures. **Tape never covers content** (operator 2026-11-01): the corner tape reaches
  ~0.066H in along the corner's diagonal, so the art's corner must sit further in than that: side
  border + top border > 0.066H. A lit mount uses 0.06H at the sides and 0.03H top and bottom.
- **Statement, quote and hook without art**: a card 0.88 (hook 0.9) of the frame wide, the headline
  at the largest `fill()` size for that card (2026-11-14; until then length tiers of 86 / 67 / 58 /
  51 px, which left a short line at 86 px in a half-width card). A hook over art keeps the tiers.
- **Compare**: trays 0.44 of the width each; both values at the size that fits the longer one.
  **List / statgrid**: rows share the band height, capped by the longest item's width, floor 52 px.
  **Closing card without a cover**: 0.8 of the width, headline by `fill()`.
- **A heading on a dark table** (`wte-guide`, BRG: navy ground, navy card ink) takes the paper colour.
- **Compare/list/counter/statement**: wider measures (0.41–0.74 of frame width) so bigger type
  wraps instead of overflowing; a long list item steps down to the `label` floor, never under.

## 4a. The daily, weekly and Circumvent family (`Circumvent.tsx`, `Cvg*`)

A separate component set from the Paper* one: type printed on a full-bleed set rather than on
cards. Same roles, through `useCvgType()`. Earlier fixes here kept landscape "pixel-identical",
so when these shows went 16:9-only (2026-10-02) they landed on the old sizes. On a phone-type
world, in landscape:

- **Punch:** the kicker says what the number IS ("seconds to book an Uber"), so it takes the
  `label` role (67 px) in ink, not an eyebrow under a 281 px number.
- **Scene:** wider block (78% of frame), larger length-aware tiers, and a scrim that runs as low
  as the larger block does, so ink never lands on the set.
- **Lone kicker** (compare, steps, list with no headline): 56 px in ink; above a headline it is
  the 43 px eyebrow.
- **Compare:** short values use the room (`4` at 162 px, not 78); long ones step down.
- **Steps:** each label sits on its own paper tag (dark ink on a dark set was unreadable, and
  labels crossed the art), and the authored `headline` is drawn. Label size is `fill()`: the
  largest, up to `label` (67 px), at which every step wraps inside its tag and a 0.3H box; under
  the 52 px floor only when nothing fits there, never under `sub` (2026-12-06). A long step in a
  narrow column still lands near 50 px, which is column width, not sizing: author shorter steps.
- **List:** the largest item size at which the whole list fits above the captions, floor 52 px.
  Items stay in the left half of the frame (0.50W), clear of the set's art, and wrap into even
  lines (2026-12-24).
- **Compare and list headline** (2026-12-27): an authored `headline` is drawn as the heading, with
  the kicker above it as the eyebrow, in both aspects. If the kicker already contains the headline's
  words it is not drawn twice, and the kicker keeps its lone size. On a list the heading stays inside
  0.52 of the width, because an accent kicker past that lands on the set. **Author it to say what the
  kicker does not** ("About 30% less gas"), or leave it out.
- **Sub-line colour:** the world's `sub` token when the accent is too pale to read there (`fwf`),
  otherwise the accent (2026-12-24).

Portrait keeps its own tiers, tuned against 4:5, with kickers and sub-lines on the scale.

## 5. Visual QA

Run in this order; all through the render queue where they render (CLAUDE.md rule 9).

1. **`bin/explainer2 deckcheck <dir>`** — content checks, before the booth (unchanged).
2. **Annotations on a schematic name their node**: `{"kind": "circle", "target": "r", "cue": …}`
   (circle, box, underline, strike). The schematic draws it around the node's laid-out box,
   inside the camera, so it lands wherever layout puts the note; a strike crosses each wrapped
   line of the label. Frame coordinates cannot survive the type scale: on #79 the s13 and s29
   strikes landed on the wrong words until anchored. An old `at`/`from`-`to` mark sitting on a
   node is snapped to it, with a spec warning asking for `target`. A bad
   id, or `target` off a schematic, is refused (`BLOCKED-MARKS.md`).
3. **`python3 tools/preview_stills.py <dir>`** — every slide as the engine draws it, before the
   booth (stand-in timing) and before any re-render (real timing), with the phone test on the
   same stills and full-resolution crops of every slide that carries marks, annotations or
   `pageText` (2026-11-10). Read the crops for marks; the sheets are for layout. Writes
   `work/preview/preview_check.json`, which `tools/rerender.py` asks for.
   **`python3 tools/mark_stills.py <dir>`** stays the figure-`marks` check in isolation, with no
   captions over the subject (unchanged).
4. **The phone sheet: every render makes one** (`qa` stage, `src/explainer2/phonesheet.py`,
   since 2026-11-05). One frame per slide at the size it has on a phone, tiled to
   `work/phone_sheet.png`; flagged slides appear in the QA warnings. It never blocks. A session
   Reads its preview at 100% (`tools/frame_preview.py`): if you cannot read a slide there, a viewer
   cannot. `python3 tools/phone_sheet.py <dir>` re-runs it on demand. The **fill check** is advisory:
   `SPARSE` (< 8% of the band is edge-dense, or the content box < 25%) or `CROWDED` (≥ 24%
   edge-dense; not on figures, whose detailed art reads as dense). Calibrated on #79 only: shipped "Two bets" 4.9% → re-rendered 12.1%; the crowded
   s17 re-render 24.4%. Portrait and dark themes are not calibrated: read their flags as prompts
   to look.
5. **`python3 tools/test_type_floor.py`** — after any component change.

## 6. Proving a change

Re-render chosen slides of a shipped project with the new engine, never into the project:
copy its deck + timing to a scratch dir, build the spec, render stills at the frame the
shipped framecheck used (92% through each slide), tile before/after and phone sheets. The
2026-11-01 tool is `work/visual-upgrade/proof_stills.py` (gitignored scratch, run through
`explainer2 submit`). Sample every slide TYPE the change touches, and the last frame of
anything that builds.

## 7. Not done yet (as of 2026-11-01)

- **New object families** (Magnific; quote credits first, operator approves): ruled index
  cards, kraft tags, folders, pins and clips, and a relight pass on the existing notes/cards.
- A strike across a short second label line runs the note's width (line widths are estimated).
