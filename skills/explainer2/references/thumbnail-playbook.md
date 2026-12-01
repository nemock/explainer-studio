# Thumbnail Playbook — the on-brand YouTube thumbnail (1280×720)

Follow as a procedure. Thumbnails are built at the **Package** step (SKILL §8).
The headline overlay is an **editable Magnific design** (§2e, since 2026-11-28) the
operator can adjust in the browser; the HTML card rendered headlessly to PNG (§2, §6) is
the fallback. Either way, **build the text as layers, never hand-paint a PNG**, so the
look is reproducible. This file freezes the quality bar so any model reproduces it
without guessing.

The output goes in `<project>/package/thumbnails/`: `thumb_a.{html,png}` and
`thumb_b.{html,png}` (a = the live thumbnail, b = a promo asset for social and the
newsletter; A/B testing retired, see §6), each pointing
at a cutout `headshot-a.png` / `headshot-b.png`. Each cut Short also gets a vertical
thumbnail in `package/thumbnails/shorts/` (§10, since 2026-10-02).

---

## 0. What "good" looks like (the contract)

The proven look (this is the reference — match it): a **dark, cool navy radial
gradient** that is lighter right behind the operator and falls to near-black at
the frame edges; the operator **cut out, large, anchored bottom-right**, with a
soft drop-shadow separating him and the bottom edge **faded out**; a **2-line
keyword headline in red bands** top-left; a **white sub-line with the payoff
words accented in green**. Readable at 120 px wide. No clutter, ≤ ~6 words in the
headline, one idea.

## 1. The cutout (selfie → transparent PNG)

The operator appears as a transparent-PNG cutout.

**The standing cutout set (operator, 2026-12-01): the dark mock-neck t-shirt.** Eleven poses
already keyed at full resolution in
`library/headshots/dave_dark_mock_neck_tshirt/cutouts/dave_mockneck_<pose>.png` (front,
skeptical, hands-up smile and surprised, turned glance, both profiles, lean smirk, selfie
smile). Use these before cutting anything new. The originals sit beside them as `IMG_*.jpeg`.

**Best knockout = Magnific `images_remove_background` (3 credits/image).** Bake-off on these
photos, 2026-12-01: it keeps individual gray hair strands with no halo on navy, red or white;
the local route (U2-Net + closed-form matting) stair-stepped the hair edge and left a gray
fringe. Its alpha is genuinely soft, so **do NOT run `clean_matte.py` on a Magnific cutout**:
its threshold step binarizes the alpha and erases the hair detail. Trim to the alpha bbox only.
Verify every cutout on navy, `#ff4d4d` and white at 1:1 on the hairline and fingers.

Other valid sources:

- **Operator supplies a transparent PNG** (preferred when they've already keyed
  it). Verify it's RGBA with real alpha. Phone tools (Photoshop Express) leave a
  faint light **fringe** at hair/shoulder edges — clean it (below).
- **Operator supplies a light-background selfie (jpg).** Run the local segmenter:
  `python tools/cutout.py <in.jpg> <out.png>` (rembg / U2-Net, on-device, no
  cloud). It keys the *person* out regardless of background colour — a clean,
  uniform backdrop (even a flat fill) gives the cleanest mask.

Then **de-fringe + soften** for compositing:
`python tools/clean_matte.py <in.png> <out.png> --threshold 110 --erode 2 --feather 2`
- `threshold` drops low-confidence (background-contaminated) edge pixels.
- `erode` shaves the contaminated rim. **For thin props (calipers, a pen, a phone
  held up) use `--erode 0` (or 1) at full resolution** so the prop isn't thinned.
- `feather` softens the edge so it reads soft at thumbnail scale, not knife-cut.
Keep the cutout **full-resolution**; the template scales it down crisply at 2×.

## 2. The brand template (canonical — copy this, change only the copy + cutout)

```html
<!doctype html><html><head><meta charset="utf-8"><style>
  * { margin:0; box-sizing:border-box; }
  body { width:1280px; height:720px; overflow:hidden; position:relative;
    background:radial-gradient(135% 120% at 74% 42%, #1a2750 0%, #0d1428 58%, #090d1c 100%);
    font-family:-apple-system,"Helvetica Neue",Arial,sans-serif; }
  .facewrap { position:absolute; right:-90px; bottom:0; height:660px;
    -webkit-mask-image:linear-gradient(to top, transparent 0%, black 16%);
    mask-image:linear-gradient(to top, transparent 0%, black 16%); }
  .face { height:100%; filter:drop-shadow(0 0 44px rgba(0,0,0,.5)); }
  .text { position:absolute; left:56px; top:104px; z-index:2; width:760px; }
  .band { display:inline-block; background:#ff4d4d; color:#fff; font-size:104px; font-weight:900;
    letter-spacing:-.02em; padding:8px 26px; border-radius:14px; line-height:1.04;
    box-shadow:0 16px 60px rgba(255,77,77,.4); }
  .band.b2 { margin-top:14px; }
  .sub { margin-top:42px; font-size:50px; font-weight:900; color:#f5f7ff; line-height:1.2;
    text-shadow:0 3px 18px rgba(0,0,0,.7); }
  .sub span { color:#3ddc84; }
</style></head><body>
  <div class="facewrap"><img class="face" src="headshot-a.png"></div>
  <div class="text">
    <div class="band">KEYWORD</div><br>
    <div class="band b2">SECOND LINE</div>
    <div class="sub">supporting line, <span>payoff words green</span></div>
  </div>
</body></html>
```

**Brand constants — do NOT change** (these are the channel signature): the red
band `#ff4d4d`, the green accent `#3ddc84`, white sub, 900-weight, the radial-
gradient *structure* (lighter hotspot behind the subject at ~`74% 42%`, falling
to near-black edges), the face `drop-shadow`, the bottom mask-fade, and the
left/top text block. **Adjustable per video:** the copy, which cutout, the
headline size if a word overflows, and — only under the rule in §5 — the
gradient's *inner hue*.

## 2c. The illustrative / composed path — NOW THE STANDARD (operator directive, hardened 2026-06-29)

**This is the default to hit every video, not an occasional treatment.** On
2026-06-29 the operator named the three strongest thumbnails the channel has made
and set them as the quality bar to *maintain consistently*:

- **#35 P.T. Barnum** — Dave in a tux, Barnum in the scene, old-timey center type.
- **#15 the $1-salary myth** — composed split, hero headline.
- **#20 Ford** — Dave-as-veteran + a robot in the cubicle, "350 HIRED BACK" + a red RECALLED stamp.

His words: these "look creative… far more dynamic," and are "approaching the kind
of thumbnail creativity" MrBeast-tier designers make. The old plain cutout
thumbnails "weren't bad," but the results show we can do better — so **up our game
and hold this level every time.** Do NOT quietly regress to the bare
cutout-on-navy template to save effort.

So the two paths are now ranked, not equal:

- **(a) The illustrative / composed thumbnail — the DEFAULT.** A real *scene with
  Dave in it*, era/topic-appropriate styling, a strong central brand headline, a
  story readable in one glance (a stamp, struck words, a clear visual contrast),
  text kept off Dave's face. Aim here first for every video.
- **(b) The cutout template** (§2 above) — the **fallback**, when a topic genuinely
  can't carry a scene. If you fall back to it, say why.

**The recipe that worked in all three:** a scene (not a floating cutout) + Dave in
it + topic-appropriate type + one bold headline with brand accents + a single
glanceable story device + face kept clear of text.

**The foil rule (operator-confirmed 2026-06-29).** The strongest two (#20 Ford,
#35 Barnum) both put a **second character in the scene with Dave** — the robot,
P.T. Barnum — not just Dave against a backdrop. When a topic has a natural *foil*
(a person, a machine, an object that embodies the tension), that two-character
scene is the richest base, and it's what to reach for first. So when proposing
concepts, actively look for the foil: who or what is on the *other side* of this
video's argument, and can Dave share the frame with it? Default the lead concept
to a Dave-plus-foil scene whenever the topic offers one; a solo-Dave scene is the
next best, and the plain cutout is the fallback.

**Workflow for path (b) — a tag-team:**
1. **Propose 2-3 concepts first.** For each video, before anything is generated,
   give the operator 2-3 thumbnail CONCEPT ideas: the scene, who/what is in it,
   the headline words, the font feel (era/topic-appropriate where it fits), and
   any logos/icons/pictures to graft in. The operator reacts and picks.
2. **The base image gets generated.** ⚠️ **SUPERSEDED as the default 2026-08-04 — go to
   §2d.** Claude now generates the base itself via Magnific on every video, and has done
   for over a month. The historical operator route below (Gemini "nano banana" or ChatGPT,
   used on Barnum, operator drops the result into `package/thumbnails/`) remains valid ONLY
   as a fallback when the Magnific MCP is unreachable.

   The old wording here said flatly "Claude does not generate the base scene." Read cold,
   after a restart, that sentence stops the package dead. It is what broke #54. If you find
   yourself concluding you cannot build a thumbnail, you have read this step instead of §2d.
3. **Claude composes on top of the base image:** add the brand headline (red
   bands / green accent, or an era-appropriate type treatment when the concept
   calls for it), and **graft in logos, icons, or small pictures** to make it
   informative and clickable. Same HTML-card → `html2png.py` mechanic as §2/§6,
   just over the operator's base image instead of the navy gradient. Keep it
   legible at 120px (§0 contract still holds).
4. **Still produce two** (§6) — a = live, b = promo reuse. Not a test pair.

When in doubt, ask the operator which path a given video should take; lean toward
the illustrative path for story-driven / special-edition deep dives.

## 2d. THE DEFAULT: Claude generates the base with Magnific image-gen

**Promoted from "optional" to the standard path 2026-08-04.** This has been the actual
workflow for well over a month and every recent video used it. The section previously read
"an optional capability… it is never required… fall back to the operator generating the
base," which is how a cold session (post-restart, no conversation history) concluded that
the operator supplies the base and that the package therefore could not be finished. That
happened on #54 and cost a wrong upload order. Do not re-demote this section.

**Claude builds the thumbnail end to end.** Concept → pick a selfie from `dave_selfies/` →
Magnific → bring the base down → overlay the headline in `thumb_*.html` → screenshot to PNG.
The operator does not paste prompts into an external tool and does not hand over a base.

Two ways to fix the likeness, and **the wardrobe decides which**:

- **Selfie-as-base (preferred, and required whenever wardrobe matters).** Upload a
  `dave_selfies/*_clean.png` and pass it as `references:[{type:"image", identifier}]`, with
  a prompt that says *"use the reference for the man's face AND his wardrobe."* Sequence:
  `creations_request_upload {mimeType:"image/png"}` → `python3 tools/imagegen.py put <selfie>
  "<proxyUploadUrl>"` → `creations_finalize_upload {path}` → `images_generate`.
- **Library character `self` (id 2046066)** fixes the face with no upload, but **defaults him
  into a polo shirt**, which is the wrong look (see below). Use it only when the outfit is
  irrelevant to the shot.

**Wardrobe rule (operator, 2026-12-01): the dark charcoal mock-neck t-shirt is the standard.**
New haircut, shot from many angles so the likeness holds. It replaces the 2026-08-04
sweatshirt/hoodie default; still never a polo ("a little bit old, a little stuffy"). Color
experiments are allowed, but the near-black charcoal is the default. Restyle only when the topic
earns it (the Barnum tux, #35).

**Likeness = six references at once, not one.** Pass the original mock-neck photos (with their
wall, not the cutouts) as `image` references, chosen for angle spread: `IMG_0202` front close,
`IMG_0136` front, `IMG_0172` three-quarter, `IMG_0180` profile, `IMG_0213` smirk, `IMG_0118`
smile. Model `imagen-nano-banana-2-flash`, 75 credits per image. Prompt opener that held:
*"The man in the reference photos. Keep his exact face, short swept-back gray hair,
salt-and-pepper beard, ears and skin tone; he wears the same dark charcoal mock-neck t-shirt."*
Then the pose and expression, then the lighting line below.

**Poses and expressions are free to change; the face is not.** Character study, 2026-12-01
(`library/headshots/dave_dark_mock_neck_tshirt/character_study/`): arms crossed, pointing,
facepalm, magnifier, shrug, chin-in-hand, big laugh, hands on cheeks, plus two scenes with a
foil. Every one scored as Dave on SFace at 0.56 to 0.82 (threshold 0.363), including against
his OLDER photos that were not references, so the model recognizes him rather than the copied
input. A hand over the face drags the score toward 0.56; that is occlusion, not drift. **Check
the wardrobe too:** the hands-on-cheeks study came back in long sleeves. Score every new base:
`/Users/davesaunders/myenv/bin/python3.12 tools/likeness_check.py <base.png>` (SFace vs the
mock-neck set AND vs the older set, both ≥ 0.363; exit 1 otherwise), then look at a face
close-up next to a real photo before it goes on a thumbnail.

**Lighting rule (operator, 2026-11-13): Dave's face is always well lit.** "These thumbnails are starting to get a
little bit too dark. I look like I'm standing in the shadows." The cause was the prompt: "moody low light, the left
third dark" darkens him along with the room. Ask for darkness only where the headline goes, and light on him:
*"his face evenly lit by a soft key light from the front, bright and clear; the background and the empty left third
dark."* Never write "moody", "low light", "dim", "in the shadows" or "dark scene" about the shot as a whole. A dark
or noir theme is still allowed for the room and props; it never extends to his face. **Measure before the headline
goes on:** `/Users/davesaunders/myenv/bin/python3.12 tools/face_light.py <base.png>` exits 1 under the floor (face
mean luma 100 of 255; well-lit bases measure 110-140). Regenerate a base that fails rather than brightening it in
CSS. Calibration, 2026-11-13: #82 thumb A 83, #63 86, #75 88, #40 93, #41 96, #80 97; #81 123, #83 138.

**Which face is his (2026-11-13).** `face_light.py` and `shorts_thumbnail.py` share one picker,
`face_light.dave_face`, which RECOGNIZES Dave: OpenCV's YuNet finds faces, SFace compares each to his
real photos (`dave_selfies/dave_*_clean.png` and the casual headshots), and the best match above 0.363
is him. Before this, "most confident" picked a shopper behind him on #84's crowd scene (reported him
too dark at 128), and "largest" tied him with a false hit, so the Shorts text check guarded the wrong
box; a size rule can't fix both, because a foil is sometimes bigger than he is (#45, #47, #81). The two
models are in `library/models/face/` (gitignored), from github.com/opencv/opencv_zoo:
`face_detection_yunet_2023mar.onnx` and `face_recognition_sface_2021dec.onnx`. If they're missing, or
nobody in a base matches, each tool falls back to its old rule. Verified across all 161 bases on disk:
12 picks changed, every one onto Dave; the rest unchanged.

**Why, and how far it goes (operator, same day):** moody is fine; a poorly lit Dave is not. "Stylistically, I think
it's interesting, but just from a click-through percentage standpoint... YouTube users are less likely to click on a
dark and brooding thumbnail unless they're specifically looking for that kind of genre (which I don't really
represent). Again, I think we can do Moody as long as I'm not poorly lit." **Fixing a dark base (learned 2026-11-13,
14 bases):** regenerate with the dark base as the `image` reference plus a lighting line in the prompt ("his face
evenly lit by a soft key light from the front, bright and clear; the room can stay moody"); that cleared the floor in
11 of 13 tries. `images_relight` with one front key light lifted three bases but darkened the rest of the frame and
left five still failing: use it only if a regeneration drifts the likeness. Where a wide scene keeps the face small
and two regenerations stay under the floor, a feathered face-only exposure lift on the image itself is acceptable
(`explainer-content/channel/shorts_cover_backfill/relight/dodge.py`, used once, #18); never brighten the whole
thumbnail. A video with a live Test & Compare thumbnail (the pre-2026-07-26 A/B era, e.g. #40) refuses both
`publish --set-thumbnail` (403) and a Studio upload until the test is ended, which is the operator's call.

Fallback only if the Magnific MCP is genuinely absent (tools not resolvable via ToolSearch):
the §2c operator-generated route still works. Full flow + guardrails:
[docs/magnific-imagegen-plan.md](../../../docs/magnific-imagegen-plan.md).

- **Model = `gpt-2` (GPT 2), the default** — best composition/likeness at **15 credits**
  per 16:9 image; validated to beat Nano Banana Pro (`imagen-nano-banana-2`, 75 credits)
  for our bases. Reserve Nano Banana Pro as a fallback only when GPT 2's likeness slips.
  Photoreal thumbnail bases ARE allowed (this is a thumbnail, not in-video; see the
  disclosure note in the plan doc).
- **Operator directive 2026-07-24 (#47): for a PHOTOREAL Dave thumbnail, Claude generating
  the base via Magnific is now the GO-TO** — generate a few 16:9 variations, pick an
  acceptable one (show the operator; he'll flag any bad likeness), then superimpose the
  headline. No longer wait on the operator to paste prompts into an external tool for these.
- **Standing photoreal-Dave reference = the library character `self` (id 2046066)** — a
  persistent Magnific character (salt-and-pepper beard, receding hairline). Pass
  `references:[{type:"character", identifier:"2046066"}]`; NO per-video selfie upload needed.
  (The `dave_selfies/*.png` upload flow below still works as a fallback / for a specific outfit.)
- **Model for photoreal likeness = Nano Banana 2 (`imagen-nano-banana-2-flash`)** — strong
  character consistency + photoreal (used #47, 2026-07-24: 4 variations, ~75cr each, likeness
  held). `gpt-2` remains the default for STYLIZED/infographic bases; reach for Nano Banana when
  the target is a photoreal scene with Dave in it. Put Dave on the RIGHT with a darker/cleaner
  LEFT third for the headline; a legibility `.scrim` behind the text covers any busy base.
- **Selfie-as-base** (fallback / specific outfit): upload a `dave_selfies/*.png`,
  then reference it. Sequence: `creations_request_upload {mimeType:"image/png"}` →
  `python3 tools/imagegen.py put <selfie> "<proxyUploadUrl>"` →
  `creations_finalize_upload {path}` (→ creation id) → `images_generate {prompt,
  mode:"gpt-2", aspectRatio:"16:9", count:1, references:[{type:"image", identifier:<id>}]}`
  → `creations_wait` → `python3 tools/imagegen.py fetch "<url>" <base.png> --project <dir>
  --model gpt-2 --prompt "…"`. A single reference holds the likeness well.
- **Wardrobe rule:** superseded 2026-12-01 by the dark mock-neck t-shirt (see the wardrobe
  rule above). The 2026-07-14 hoodie/sweatshirt motif is retired as the default. Restyle
  thematically only when the topic clearly earns it (the P.T. Barnum tux, #35).
- **Cost hygiene:** `simulate_cost {tool:"images_generate", arguments:{…}}` (free) before
  generating. (The operator's plan has large credit headroom, but keep the habit.)
- Then compose the brand headline on top exactly as §2c step 3 — the generated base
  replaces the operator-supplied `base.png`; everything downstream is unchanged. Both
  thumbnails still get built (§6): a = live, b = promo reuse.

## 2e. THE OVERLAY IS AN EDITABLE MAGNIFIC DESIGN (2026-11-28)

**The default for the headline overlay since 2026-11-28** (operator request, from the
2026-11-27 tool review: the template "could live as a Magnific design you adjust by hand in
the browser, instead of HTML templates only a session can edit"). The base is still
generated as §2d says; what changes is where the bands and sub-line live. The HTML card
(§2c step 3, §6) stays as the fallback when the Magnific MCP is unreachable, and for a
treatment the Designer can't draw.

**One design per video, two pages:** name it `Thumbnail #<NN> <slug>`; page 1 `thumb_a`
(live), page 2 `thumb_b` (promo), both 1280×720, background `#090d1c`. Give the operator its
`webUrl` with the thumbnails: he can retype the headline, nudge a band, or swap the base in
the browser, and the next export replaces the PNG.

**Procedure**
1. Upload each base: `creations_request_upload {mimeType:"image/png"}` →
   `python3 tools/imagegen.py put <base.png> "<proxyUploadUrl>"` →
   `creations_finalize_upload {path, fileName:"<NN>_<slug>_thumb-base_a.png"}`. A base
   generated in Magnific already has a creation id: use it, no upload.
2. `designs_create {name, pages:[{width:1280, height:720, background:"#090d1c", name:"thumb_a"}]}`.
3. `designs_add_blocks` with the recipe below, `preview:true`, and look at it.
4. Page 2: `designs_add_blocks [{type:"duplicate", target:<page 1 id>, name:"thumb_b"}]`, then
   `designs_patch_blocks` on the copies the result maps: the image's `creationIdentifier`,
   both band `text`s, and the sub-line's `text` **with its `spans` again** (a new text
   drops the old accent).
5. `designs_check` (fix what it reports), then `designs_export {format:"png", scale:2}`
   (2560×1440, the same as html2png's 2× cards; scale 1 is soft on YouTube).
6. Per page: `python3 tools/thumb_design.py fetch "<page url>" <project> --variant a
   --design <designIdentifier> --web-url "<webUrl>" --page 1` (and `b`, page 2). It refuses
   anything but a 2560×1440 PNG, keeps the replaced file as `thumb_<v>.prev.png`, and
   records the design in `package/thumbnails/design.json`; `thumb_design.py show
   <project>` prints the link later.
7. §7's checks on the fetched PNGs, as usual (preview JPEGs only).

**When the operator edits it:** `designs_export` again and step 6 again; if the video is
already up, `publish --set-thumbnail` sends the new A. Or he exports from the Designer
himself and drops the PNG into `package/thumbnails/` as `thumb_a.png`.

**The recipe (page 1; copy it, change the copy, the base and the green words):**

```json
[
 {"type":"image","name":"Base image (swap per video)","creationIdentifier":"<BASE>",
  "x":0,"y":0,"width":1280,"height":720,"fit":"cover","focus":{"x":1,"y":0.5}},
 {"type":"shape","name":"Scrim (legibility behind the headline)","shape":"rect",
  "x":0,"y":0,"width":1280,"height":720,
  "gradient":{"type":"linear","angle":0,"stops":[{"color":"#040814E0","position":0},
   {"color":"#04081499","position":0.32},{"color":"#04081400","position":0.62}]}},
 {"type":"text","ref":"band1","name":"Band 1 (red keyword)","text":"<BAND 1>",
  "x":70,"y":78,"width":600,"frameMode":"autoWidth",
  "fontFamily":"Inter","fontWeight":900,"fontSize":84,"letterSpacing":-0.02,"lineHeight":1.04,
  "color":"#ffffff","textBackground":{"color":"#ff4d4d","paddingX":22,"paddingY":6,"cornerRadius":14},
  "effects":[{"type":"shadow","color":"#ff4d4d66","offsetX":0,"offsetY":16,"blur":60}]},
 {"type":"text","ref":"band2","name":"Band 2 (red keyword)","text":"<BAND 2>",
  "width":600,"frameMode":"autoWidth",
  "fontFamily":"Inter","fontWeight":900,"fontSize":84,"letterSpacing":-0.02,"lineHeight":1.04,
  "color":"#ffffff","textBackground":{"color":"#ff4d4d","paddingX":22,"paddingY":6,"cornerRadius":14},
  "effects":[{"type":"shadow","color":"#ff4d4d66","offsetX":0,"offsetY":16,"blur":60}],
  "layout":{"below":"band1","gap":26,"align":"start"}},
 {"type":"text","name":"Sub-line (payoff words green)","text":"<SUB LINE 1>\n<SUB LINE 2>",
  "x":48,"y":337,"width":600,
  "fontFamily":"Inter","fontWeight":900,"fontSize":62,"lineHeight":1.15,"color":"#f5f7ff",
  "spans":[{"text":"<GREEN WORDS>","color":"#3ddc84"}],
  "effects":[{"type":"shadow","color":"#000000F2","offsetX":0,"offsetY":3,"blur":18}]}
]
```

This reproduces the #85 HTML card (red boxes at 48 px / 96 px, sub at 48 px), verified
side by side at full size and at 120 px on 2026-11-28. **Brand constants** (§2) map to it
one to one: band `#ff4d4d`, accent `#3ddc84`, sub `#f5f7ff`, weight 900. A §5b brand
override patches the same fields. Inter Black stands in for the HTML's system font.
Headline size follows §6's composed-scene note (smaller over a busy scene; #85 ran 84/62).

**Gotchas found building it:**
- **A text block needs `width` even when it hugs its content.** Use
  `frameMode:"autoWidth"` for the bands.
- **Don't chain the sub-line with `layout below`.** It forces the sub-line onto the band
  *text's* left edge (70 px), not the red box's (48 px), and ignores `x`. The bands are one
  line each and never change height, so absolute `y:337` is safe.
- **Band 1 sits at `x:70, y:78`, not 48/96.** The text box is placed by its letters; the
  red background extends 22 px left and about 18 px up from them.
- **The red glow is fainter than the HTML's `box-shadow`.** That is acceptable: it was
  never legible at 120 px.

A non-standard treatment fits here too: era type from the font catalog
(`designs_fonts`), a stamp as a rotated text with a border, logos as image blocks. Use the
HTML card only when the design genuinely can't draw it, and say why.

## 3. Copy rules

- Headline = the blueprint's **§7 thumbnail direction** distilled to a **2–4 word
  keyword line, ≤ 2 lines** in red bands. It restates the title's promise, it
  does not repeat the full title. Spell punchy: "MEASURE / ANYTHING", "FIRST /
  10 CUSTOMERS".
- Sub-line = one short clause; accent the **payoff words in green** (`<span>`).
- Headline and the title must promise the same thing.
- If a word is too long for one band, drop `font-size` to 92–96 px; never wrap a
  word.

## 4. Cutout placement

Right side, `bottom:0`, ~`660px` tall, `right:-90px` (bleeds off the right edge),
bottom 16 % faded. The face/expression and any held prop should sit in the upper
two-thirds (the bottom fades). Pick the cutout whose gesture reads at small size.

## 5. Outfit-vs-background rule (when the operator blends in)

The template already separates the subject three ways — the **drop-shadow glow**,
the **lighter navy hotspot behind him**, and the **bottom fade** — so most outfits
read fine (a mid/cool navy shirt still separates). But when the operator's
**dominant garment is dark navy/black/charcoal** it can merge with the navy bg.
Diagnose by rendering once and looking; if the torso dissolves, separate it —
**in this order, stopping at the first that works**:

1. **Strengthen the existing separation** (cheapest, fully on-brand): raise the
   drop-shadow to `drop-shadow(0 0 60px rgba(0,0,0,.65))`, and/or lift the inner
   gradient stop slightly brighter (e.g. `#22305f`) so the hotspot behind him
   reads more.
2. **Shift the inner gradient HUE within the brand range** (still on-brand): keep
   the gradient structure, the outer stops (`#0d1428` → `#090d1c`), and the red/
   green copy colours fixed — change only the **inner hotspot colour** to another
   **dark, cool, jewel tone** that contrasts the outfit:

   | Outfit problem | Inner-hotspot swap (replace `#1a2750`) | Reads as |
   |---|---|---|
   | navy / blue shirt | deep teal `#123a4a` | same family, cooler |
   | black / charcoal | indigo `#28204f` | same family, richer |
   | dark green | slate-plum `#2a1f46` | same family, warmer-cool |

   **Hard limits:** the inner hotspot must stay **dark** (luminance ≲ 30 %) and
   **cool** (blue/teal/indigo/plum). NEVER go light, and NEVER go warm
   (orange/tan/red) — warm clashes with the red bands and the skin tone and
   breaks brand continuity.
3. **Last resort — a subtle rim light:** add a thin bright edge behind the
   subject (`drop-shadow(0 0 0 ...)` stacked, or a blurred light ellipse div
   behind `.facewrap`). Use sparingly; it's the least "brand-default" option.

Record which adjustment (if any) was used in the project's PLAYBOOK §5 so the
series stays consistent.

## 5b. Per-brand color override (multi-brand studios)

The red/green/navy signature in §0/§2 is the **default channel's** brand — it
is not universal across every brand this studio produces for. Before building
a thumbnail, **check the project's `--brand` config** (`project.json.brand`,
sourced from the brand's `brand.json`) for a `thumbnail` block. If one exists,
it overrides the template's default colors for that brand's whole run:

- `accent_hex` replaces the green `.sub span` accent (`#3ddc84` default).
- `inner_hotspot_hex` replaces the gradient's inner hotspot (`#1a2750`
  default) — still subject to §5's hard limits (dark, cool; never light or
  warm) even when brand-driven.
- `bands_hex` replaces the red `.band` color (`#ff4d4d` default) — often left
  at the default even when the accent changes, since the red bands read as a
  cross-studio structural device more than a brand-identity color.

**Example — BRG (Base Reality Group), decided 2026-07-02 for its whole
10-video fractional-CPO series:** `accent_hex: #7b5bff` (BRG's own brand
accent), `inner_hotspot_hex: #28204f` (the indigo option already vetted in
§5's outfit-swap table), `bands_hex` unchanged. See
`~/.claude/explainer-brands/BRG/brand.json`. Apply this to every thumbnail in
that series without re-asking; it's a standing series decision, not a
per-video judgment call.

If a brand has no `thumbnail` block, use the §0/§2 defaults.

## 6. Render

```
python tools/html2png.py <project>/package/thumbnails/thumb_a.html \
  <project>/package/thumbnails/thumb_a.png --width 1280 --height 720
```
This is a render (headless Chromium), so it takes the machine-wide engine lock itself
(2026-10-01) and runs inline in a few seconds. Run A, then B, as two sequential
commands, never as parallel tool calls (SKILL hard rule 7). If `bin/explainer2 queue`
shows a job running, the lock is held and the card would wait for it inside your
session, so submit it instead:
`bin/explainer2 submit --label thumb --cwd /Volumes/Casima/claudeCode/explainer2 -- /Users/davesaunders/myenv/bin/python tools/html2png.py <project>/package/thumbnails/thumb_a.html <project>/package/thumbnails/thumb_a.png --width 1280 --height 720`.
**Name the `~/myenv` interpreter, never bare `python3`, in a submitted job (2026-10-02, #71):** the
queue runs the command outside your shell, where `python3` is a Python without Playwright, so both
#71 cards failed with `ModuleNotFoundError: No module named 'playwright'` after waiting out a render.
(2× device scale is built in for crisp text.)

**A/B Test & Compare is RETIRED (operator directive, 2026-07-26).** Dave: "we
really don't get enough data to do an A/B test. They're always inconclusive. It's
just not worth the effort of uploading." The channel's per-video volume never
reaches significance, so the extra step buys friction, not information.

**The current rule: ship ONE best thumbnail and ONE best title.** Still build
**two** thumbnails, but the second is for **promotional reuse** (social, the
newsletter, LinkedIn), not for testing — design it to stand alone in those
contexts rather than as a near-twin of A. Name them plainly: `thumb_a` = the live
thumbnail, `thumb_b` = promo.

**BOTH thumbnails put Dave in the base image — the promo variant is not exempt
(operator directive 2026-08-12, #56).** A thumb_b built as pure papercraft
data-viz with no Dave was rejected on sight: "We always produce a thumbnail with
me in the base image. The thumbnail is a photorealistic representation of me as
part of the narrative scene." So B gets its own photoreal Dave-in-scene base
(different narrative angle from A, per §6's differ-at-a-glance rule), never an
illustration standing alone. Same session, a second sizing ruling: **band
headlines over a composed scene run ~70px/58px, not the §2 template's
96px** — the template sizes assume the empty navy gradient, and at 96px over a
scene the headline crowds the subject ("the headline is too large"). `publish` sets thumbnail A over the API and nothing
further is needed in Studio; the old "Ineligible until Public" two-step below is
now moot and kept only as historical context.

**SUPERSEDED — the whole Test & Compare flow below is retired.** It is kept as the
record of what the two-step upload used to require (operator directive 2026-06-26:
Test & Compare reads "Ineligible" until the video is Public, every single time).
None of it runs now. Attach thumb_a at upload and stop; do not open Test & Compare,
and do not hold thumb_b back for it.

Thumb_b still gets built, and it still **must differ in a way a viewer notices** —
not to beat variant A in a test, but because it has to stand alone in a feed or a
newsletter where the video's title is not next to it. The
high-leverage variable is the **hook**: give B a different headline *angle*
(claim vs. curiosity vs. negation — e.g. A "MEASURE ANYTHING" / B "NO DATA?
DECIDE ANYWAY"), paired with a different pose/expression. **Two near-identical
poses under the SAME headline is NOT a valid test** — at sidebar size it reads
as one thumbnail, which defeats the experiment. Keep the cutout files as
`headshot-a.png` / `headshot-b.png` beside the HTML.

## 7. Self-QA checklist

Run every visual check below on a downscaled preview, not the 1280×720
original: `python3 tools/frame_preview.py <thumb.png>` then Read the JPEG it
prints (SKILL hard rule 9 — full-res Reads bloat the session transcript). An
800 px preview is MORE honest for the squint test anyway.

- [ ] 1280×720; reads at 120 px wide (squint test: headline + face legible).
- [ ] ≤ 6 headline words, ≤ 2 bands; headline promise == title promise.
- [ ] Payoff words accented green; brand red/green/navy intact.
- [ ] Cutout edge clean (no light fringe, no tan/background halo); thin props not
      thinned by erosion.
- [ ] Subject separates from the bg — if not, applied §5 (and noted it in PLAYBOOK).
- [ ] Dave's face is well lit: `tools/face_light.py` on the base exits 0 (face luma ≥ 100; §2d lighting rule).
- [ ] Two thumbnails rendered: a (live) and b (promo reuse).
- [ ] Built as a Magnific design (§2e): `thumb_design.py show <project>` prints its link,
      and the operator has the `webUrl`. If you used the HTML card instead, say why.
- [ ] One vertical thumbnail per cut Short, `shorts_thumbnail.py` exit 0, `sheet.jpg`
      looked at (§10).
- [ ] For a multi-video series: same cutout treatment + layout across the set;
      only copy (and, if needed, the §5 hue) varies.

## 8. Generating with Remotion (preferred path, 2026-06-24)

The brand template above is now also a Remotion **`<Still>`** — `remotion/src/Thumbnail.tsx`,
registered in `Root.tsx` as id `Thumbnail` (1280×720). It replicates this exact look
(navy radial + cool inner hotspot, bottom-right cutout with drop-shadow + bottom fade,
red keyword bands, white sub with green accent) but is **prop-driven**, so it reuses the
same `brand.ts` as the video and the thumbnail is a visual sibling of the render.

- Props: `{bands[], sub, accent[], cutout, mirror, innerHot, bandSize}`.
- Render each through the render queue (SKILL hard rule 7), one command per card, never two in one message: `bin/explainer2 submit --label thumb --cwd /Volumes/Casima/claudeCode/explainer2/remotion -- npx remotion still src/index.ts Thumbnail <out.png> --props=<variant.json> --public-dir=<thumbnails dir>` (absolute paths for `<out.png>`, `<variant.json>` and the public dir; the cutout PNG lives in that public dir, referenced by `staticFile`). Exit 0 = done; exit 75 = still queued or running: run the `bin/explainer2 wait <job-id>` it printed. To check the result, Read a `tools/frame_preview.py` preview of it, never the full-res PNG (SKILL hard rule 9).
- The matting preprocess is unchanged: `cutout.py` (only if the selfie isn't already keyed — **check the alpha first; an operator-supplied transparent PNG is preferred, don't re-segment it**) then `clean_matte.py`.
- **Always trim the cutout to its alpha bbox** — `clean_matte.py --trim` is now the default. A wide transparent PNG with the subject mid-canvas otherwise renders dead-centre under the headline (caught on #12); trimming lets the template anchor the subject to the right.
- The HTML + `html2png.py` path (§2/§6) remains a valid fallback.

## 9. Best-practice guidelines (researched 2026-06-24 — useful, NOT hard rules)

Operator steer: treat these as guidelines for improving our work, not laws.
- **One clear focal point.** Subject anchored to one side; headline owns the opposite zone (don't let text cover the subject).
- **Bigger subject / face** reads better at sidebar size — lean larger. A strong story-prop (the hard hat + saw on #12) can carry the frame when a face alone won't.
- **High contrast** subject-vs-bg and text-vs-bg; the §5 teal/indigo hotspots earn their keep.
- **Fewer words win.** Our two-band + green-sub is the channel signature; keep each line tight and legible.
- **b must differ from a at a glance** — different hook *angle* (claim vs curiosity vs negation) plus a pose change (mirror works); near-identical pairs aren't a real test.
- **Squint test at ~120 px** before shipping.

## 10. Shorts thumbnails: one vertical card per cut (adopted 2026-10-02)

Every deep dive and masterclass module cuts three Shorts, and until now each one went up
with whatever frame YouTube picked. Each cut now gets its own **1080×1920** thumbnail. All
three share one base, the main thumbnail's scene regenerated tall so Dave looks the same,
and each carries its own headline. Operator, 2026-10-02: the same picture of him, rebuilt
vertical rather than cropped, with "the title text on the thumbnail [changed] to emphasize
whatever the particular point is of that short."

**Why not crop thumb A.** A 9:16 slice of a 16:9 card is 405 px wide at 720 tall and loses
Dave, the prop or both. **Why not outpaint it.** Magnific's `images_expand` (ideogram; flux
is gone) was tried on #71 and painted a fake app interface around the photo. Regenerating is
what worked.

Run it at Package, after thumb A is final, and only once the Shorts are cut:

1. **The vertical base (one per video, about 180 credits).** Crop `base_a.png` around Dave
   and the second character, upload the crop (`creations_request_upload`, then
   `tools/imagegen.py put`, then `creations_finalize_upload`), and generate with **gpt-2,
   9:16, 2k**, the crop as an `image` reference. The prompt asks for the same man, face,
   expression and sweatshirt, the same props and room. He and the props sit in the lower
   55% of the frame with his head near the middle, and the upper 40% is plain wall with
   nothing in it. No text, no logos, no interface. Fetch it with `tools/imagegen.py fetch …
   --project <dir> --tool images_generate --model gpt-2` to
   `package/thumbnails/shorts/base_9x16.png`. Run `tools/face_light.py` on it (the §2d lighting rule holds here too;
   the tall prompt asks for his face lit, darkness only in the empty upper wall). Look at a preview: if the face drifted from
   the main thumbnail, regenerate. Never ship a likeness that isn't him.
2. **The headlines**, written inside the Package `humaner` invocation, into each cut of
   `shorts/plan.json`:
   - `"thumbnail_text"`: the band, 1 to 4 words. Over about 11 characters it splits into
     two bands.
   - `"thumbnail_sub"`: one clause; wrap the payoff words in `*asterisks*` for the accent
     color.

   The thumbnail sits beside the Short's title, so it **adds what the title doesn't say**:
   the concrete number, name or claim the title only gestures at. #71: "AI Picks the Rhyme
   Before It Writes the Line" became RABBIT FIRST / "They set out to show it didn't plan
   ahead." A band that repeats the title, or a sub that restates "that's not what it did",
   wastes the card. The `hook_headline` is on screen in the first second of the Short
   itself, so don't reuse it.
3. **Render** through the queue, with the myenv interpreter (§6):
   `bin/explainer2 submit --label shorts-thumbs --cwd /Volumes/Casima/claudeCode/explainer2 -- /Users/davesaunders/myenv/bin/python tools/shorts_thumbnail.py <project> --render`.
   It writes `package/thumbnails/shorts/<slug>.{html,jpg}`, `qa.json` and `sheet.jpg`.
4. **QA, mechanical then visual.** The script exits non-zero and names the cut when any
   of these fail:
   - a text box overlaps Dave's face (OpenCV finds it on the base, padded);
   - a text box leaves the safe zone (54 px sides, 96 px top, nothing below 75% of the
     height, where the Shorts shelf lays the title and view count over the image);
   - the band shrinks under 110 px or the sub under 60 px, the smallest that reads in the
     channel's Shorts grid at about 210 px wide.

   gpt-2 often puts the head at 20-35% of the height despite the prompt. The renderer then
   slides the photo down until the head starts at 42% (at most 30% of the height). It fills
   the uncovered strip with the photo's own top color under the scrim, so two bands and a
   sub fit without regenerating. A band still too wide is usually a single long word
   ("ORGANIZATIONS"): reword it. `--slugs a,b` renders only the named cuts, for a backfill
   of the Shorts already on YouTube.

   Fix the copy (shorter) and re-render; never hand-move text. Then Read `sheet.jpg`, the
   three side by side at 360 px each: every headline legible, the three cards
   distinguishable, nothing awkward in the line breaks.

**Each cut looks different on purpose.** In plan order the text aligns left, center,
right, and on a deep dive the band is red, then green, then white. The set reads as one
video's Shorts while each card stays identifiable in a grid. **The colors follow the
series, not the video:** `STYLES` in the script is keyed by `project.json` `theme`. The
deep-dive themes get the §2 palette on a dark scrim. `plg-guide` gets the Product
Leadership card: rust bands every time, a navy lowercase sub, and a cream scrim
(`Product_Leadership_Operators_Guide/CLAUDE.md`). An unknown theme falls back to the
deep-dive colors with a WARNING. When a new series gets its own long-form card, add its
entry before cutting its Shorts. The base prompt changes with the series too: a cream
office for Product Leadership, with the upper 40% plain cream wall.

**Upload: a Studio step, by hand (2026-10-02).** The YouTube Data API cannot set a Short's
thumbnail. `thumbnails.set` on four live @nemock Shorts returned ok but wrote only the 16:9
renditions (`hqdefault.jpg` and the rest, used in search and on the watch page). The Shorts
tab kept serving a video frame (`oar2.jpg`), and Studio showed the thumbnail blank. Dave
then uploaded one card in Studio (Short → Details → Thumbnail → Upload file). That writes
the Shorts slot, `sardefault.jpg`, and the Shorts tab served the card at once. The channel
has the feature; the API path does not reach it.

So: after a Short goes up, upload `package/thumbnails/shorts/<slug>.jpg` in Studio, and in
the same visit set **AI use → No** (Show more → AI use), then Save. Both are per-Short
Studio steps; Dave asked for both on every Short (2026-10-02).

**Automatic for promoted Shorts (2026-10-28).** `explainer2 promote` puts the card's path in
the YouTube row's `target.shorts_card_local`. After the dispatcher uploads the Short it queues
the card for `make_money/post_queue/shorts_card.py`, which starts a headless
`claude -p --chrome` session (Sonnet) to run the steps below in Dave's Chrome, then checks
`sardefault.jpg` itself and alerts Dave after three failed tries. Its instructions are
`shorts_card_prompt.md` beside it; change the steps there and here together. A Short already
live without its card: `python3 shorts_card.py add --video-id <id> --card <jpg>`, then
`python3 shorts_card.py run`. A cut posted with `explainer2 publish <cut dir>` still gets the
steps below by hand.

**Doing it through Chrome** (the claude-in-chrome tools, one Short at a time, on the open
Studio tab):
1. Navigate to `studio.youtube.com/video/<id>/edit`.
2. Wait about 3 s, click `ytcp-button#toggle-button` (Show more), and confirm
   `#title-textarea #textbox` is the right Short.
3. `find` the Thumbnail section's `input type=file`, and `file_upload` the card to it.
4. Set AI use. The AI-use radios sit inside shadow roots, so `querySelector` and the
   accessibility-ref click both miss them. Walk the shadow roots for the
   `TP-YT-PAPER-RADIO-BUTTON` whose `aria-label` is "No, AI wasn't used", then call
   `.click()` on it and check that `aria-checked` is "true".
5. Click the inner `button` of `ytcp-button#save`, then wait for the "Changes saved" toast,
   also found by walking the shadow roots. The save button's `disabled` attribute is not a
   reliable signal.

Afterwards confirm the result from outside: `i.ytimg.com/vi/<id>/sardefault.jpg` returns 200
(it is 404 until a card is on). The API set stays off (`SET_SHORTS_THUMBNAILS = False`); it is
separate from `shorts_card_local` above. That mechanism stays in place for the day the API takes
it, but switch it on only if `i.ytimg.com/vi/<id>/sardefault.jpg` returns 200 with the card
after an API set. **Never verify a Short's thumbnail by `hqdefault.jpg`.** It updates even
when the Short's own thumbnail does not.

A Short's video id is the `post_url` of its `youtube` row in the post queue
(`make_money/post_queue/postq.db`, `media_local` naming the cut's mp4). Every promote run
uploads a fresh copy, so a Short promoted twice has two ids, and each one needs the card.

`validate` requires a thumbnail for every cut Short on projects dated 2026-10-02 or later,
and only advises on earlier ones.
