// Papercraft Motion — world tokens (papercraft-motion-spec.md §1, 2026-07-25).
// The approved BRG/FWF papercraft STILL style (cut-paper dioramas on a dark
// ground) brought into motion. One component set, parameterized per channel;
// selection is by theme (nemock-deep-dive -> FWF world). Never a global default.

export type PaperWorldTokens = {
  ground: string;      // the table: deep ink/navy field
  groundDeep: string;  // vignette edge
  sheet: string;       // big paper sheets laid on the table
  sheetAlt: string;
  paper: string;       // cream object/card paper
  paperShade: string;  // object side / fold shading (paper thickness)
  ink: string;         // text printed on cream
  accent: string;
  accentSoft: string;
  shadow: string;      // object drop shadows on the ground
  // PaperHook's full-bleed cold-open sheet + headline ink. These predate the
  // per-channel world tokens and were hardcoded in the component to FWF's values;
  // they live here now so a new channel can own them WITHOUT repainting the
  // channels already rendering with the originals (2026-07-29).
  hookSheet: string;
  hookInk: string;
  // Key-light colours as bare "r,g,b" triples; PaperTable composes the alpha. Optional,
  // and both default to the original hardcoded values, so every world that predates this
  // renders byte-identically. They exist because a LIGHT ground needs a warm falloff:
  // the original near-black surround (10,3,20) is invisible on a dark table and reads as
  // grey dirt on cream (2026-08-07).
  lightTint?: string;
  lightSurround?: string;
  // The DE-EMPHASIS colour: what a `kind: 'bad'` half or punch word is drawn in, as
  // against `accent`/`ink` for a normal one. Circumvent.tsx has referenced W.neutral since
  // it was written, but the token was never declared, so it resolved to undefined on every
  // world — which silently dropped `background` entirely and rendered the bad half's
  // underline bar INVISIBLE (spotted 2026-08-12). Optional; the components fall back to a
  // half-strength ink, which matches the intent already expressed one line away as
  // `opacity: kind === 'bad' ? 0.62 : 1`. "Bad" here means muted, not alarmed.
  neutral?: string;
  // 'table' (default) = this world composes its own desk: a ground, three laid sheets, a
  // vignette to groundDeep, and a key light. That reads as depth on a dark table and as a
  // lit stage on a light one — tan corners and a blown hotspot, with the Figure and
  // Schematic slides still on flat cream beside it. Two backdrops in one video, which is
  // what kept brg-deep-dive off the papercraft map (2026-08-01).
  // 'page' = draw NO table. Video.tsx already paints PaperBackground behind every paper
  // scene, so the scene simply composes on that one shared cream surface. Not a tuned
  // second backdrop — the same backdrop (2026-08-12).
  surface?: 'table' | 'page';
  // Where this world's decorative elements live. Defaults to the shared
  // papercraft/elements/, which was generated in FWF's purple — so on any other world a
  // PaperPunch kind:'bad' placed a PURPLE warning triangle on the page (caught on
  // plg-guide, 2026-08-12). Same class of leak as a hardcoded accent colour, except the
  // colour is baked into a PNG. A world that needs its own palette points here instead.
  elementDir?: string;
  // Kicker TEXT colour. Defaults to accentSoft, which is what every dark world has always
  // used. It needs its own token because accentSoft does double duty — kicker text AND
  // chip/band fills — and on a LIGHT ground one value cannot do both: a fill light enough
  // for navy text on it is far too pale to read as text on cream (2026-08-07).
  kicker?: string;
  // SUB-LINE text colour on the Cvg* scenes and end card. Defaults to `accent`; set it where
  // the accent is too pale to read at sub-line size on the world's own scrim (2026-12-24).
  sub?: string;
  // Visual upgrade (2026-11-01), both opt-in so an unproven world renders byte-identically:
  //   phoneType — the type scale in type.ts (phone-legible floors; a real slide heading in
  //               place of the lone uppercase kicker; content sized to the space)
  //   lit       — paper keeps its own fibre and shading, takes a light falloff across each
  //               sheet and two shadows (contact + cast) from one light (litShadow)
  phoneType?: boolean;
  lit?: boolean;
  // The shared PAGE (PaperBackground) for a world whose page is not cream. Optional, and
  // only papercraft-matrix sets it (2026-10-23): every world without it keeps the original
  // cream page byte-identically. `base` is the page colour the fibre texture overlays,
  // `light`/`surround` are the key-light and vignette as bare "r,g,b" triples, and `rain`
  // is an optional transparent overlay hung from the top edge (the world's signature).
  page?: {base: string; light: string; surround: string; rain?: string};
};

// FWF / davesaunders.net (the nemock-deep-dive channel). Also the world of every theme with no
// entry in WORLD_BY_THEME (paperWorldFor's fallback): `midnight`, `cut-bond`, a theme added
// tomorrow. So phoneType and lit are on HERE, and the scale is the default rather than something
// each show has to opt into (operator 2026-11-05: "update everything moving forward"). Opt-in is
// how the daily spent four days on 23-28 px type after the upgrade shipped.
export const PAPER_FWF: PaperWorldTokens = {
  phoneType: true,
  lit: true,
  ground: '#2A1142',
  groundDeep: '#1D0B30',
  sheet: '#36185B',
  sheetAlt: '#5A3494',
  paper: '#FAF6EF',
  paperShade: '#E9E0D2',
  ink: '#2A1142',
  accent: '#5A3494',
  accentSoft: '#C7B6E6',
  shadow: 'rgba(15,5,30,.45)',
  hookSheet: '#f4ecd6',
  hookInk: '#2c1e4e',
};

// BRG marketing/promo world — the teal site accent (pairs with the `brg-paper` theme,
// which the Plan to Market cohort promo renders with).
export const PAPER_BRG: PaperWorldTokens = {
  phoneType: true, lit: true,  // operator 2026-11-05: every paper show
  ground: '#1B2B4B',
  groundDeep: '#12203A',
  sheet: '#24365C',
  sheetAlt: '#0A5A5E',
  paper: '#F5F0EB',
  paperShade: '#E5DCCE',
  ink: '#1B2B4B',
  accent: '#0D7377',
  accentSoft: '#7FC9C4',
  shadow: 'rgba(6,14,30,.45)',
  hookSheet: '#f4ecd6',
  hookInk: '#2c1e4e',
};

// BRG DEEP-DIVE world (2026-07-26) — the fractional-CPO/product series. Same BRG navy
// ground + cream paper, but the accent is BRG INDIGO (#7b5bff), matching the series'
// thumbnails and the PAPER_BRG_DEEP ink. Kept separate from PAPER_BRG so the cohort
// promo's teal world is untouched (operator directive: add a palette, never repaint a
// palette that is already in use).
export const PAPER_BRG_DEEP: PaperWorldTokens = {
  phoneType: true, lit: true,  // operator 2026-11-05: every paper show
  ground: '#1B2B4B',
  groundDeep: '#12203A',
  sheet: '#24365C',
  sheetAlt: '#3B2E7A',
  paper: '#F5F0EB',
  paperShade: '#E5DCCE',
  ink: '#1B2B4B',
  accent: '#7B5BFF',
  accentSoft: '#C3B4FF',
  shadow: 'rgba(6,14,30,.45)',
  hookSheet: '#f4ecd6',
  hookInk: '#2c1e4e',
};

// WASTE-TO-FUEL Operator's Guide world (2026-07-29) — the process-safety series.
// BRG navy ground + cream paper + the teal site accent, and unlike its siblings it
// also carries the BRG palette into the cold-open hook sheet (the older worlds keep
// FWF's warm cream + purple ink there, because they are already rendering with it).
export const PAPER_WTE: PaperWorldTokens = {
  phoneType: true, lit: true,  // operator 2026-11-05: every paper show
  ground: '#1B2B4B',
  groundDeep: '#12203A',
  sheet: '#24365C',
  sheetAlt: '#0A5A5E',
  paper: '#F5F0EB',
  paperShade: '#E5DCCE',
  ink: '#1B2B4B',
  accent: '#0D7377',
  accentSoft: '#7FC9C4',
  shadow: 'rgba(6,14,30,.45)',
  hookSheet: '#F5F0EB',
  hookInk: '#1B2B4B',
};

// CIRCUMVENT GLOBAL world (2026-07-30) — the only paper world grounded in green rather
// than navy or purple. Kraft cream sheet (#F2EDE0) over a deep forest ground, harvest-gold
// accent. See "Circumvent Marketing/PALETTE.md" for why the accent is gold and not a second
// green: this brand sells to agricultural producers and energy buyers, and green-on-green
// reads as environmental advocacy to that audience.
export const PAPER_CIRCUMVENT: PaperWorldTokens = {
  phoneType: true, lit: true,  // operator 2026-11-05: every show, type that uses the space
  ground: '#14361F',
  groundDeep: '#0D2415',
  sheet: '#1F4A2F',
  sheetAlt: '#2F7D4F',
  paper: '#F2EDE0',
  paperShade: '#E2D8C2',
  ink: '#1C3A29',
  accent: '#C89B3C',
  accentSoft: '#E3C687',
  shadow: 'rgba(12,28,18,.45)',
  hookSheet: '#F2EDE0',
  hookInk: '#1C3A29',
};

// ---- The six personal-show worlds (video brand system, locked 2026-08-06 —
// make_money/routine_changes/2026-08-06-video-brand-system-palettes-locked.md).
// All render through the Cvg scene family (full-bleed sets, cutouts, type on a light
// paper scrim), so each world's `paper`/`ink` pair is the scrim + type, and the show's
// hue lives in ground/sheet/accent + its generated papercraft-<show> asset library.
// Per the standing rule these are NEW entries; no shipping world was repainted.

// Daily founder tip (theme `fwf`) — the book cover's violet.
export const PAPER_SHOW_FWF: PaperWorldTokens = {
  phoneType: true, lit: true,  // operator 2026-11-05: every show, type that uses the space
  ground: '#2A1142', groundDeep: '#1D0B30', sheet: '#36185B', sheetAlt: '#757BBD',
  paper: '#F3EFFA', paperShade: '#DFD8EE', ink: '#2A1142',
  accent: '#757BBD', accentSoft: '#C7CCEA', shadow: 'rgba(15,5,30,.45)',
  sub: '#5A3494',  // PAPER_FWF's violet: about 5.4:1 on the scene scrim, where the accent is 2.4:1
  hookSheet: '#F3EFFA', hookInk: '#2A1142',
};

// Monday MedTech (`mmt-tangerine`) — tangerine stock, clinical aqua.
export const PAPER_MMT: PaperWorldTokens = {
  phoneType: true, lit: true,  // operator 2026-11-05: every show, type that uses the space
  ground: '#7A2F09', groundDeep: '#5A2206', sheet: '#C25012', sheetAlt: '#F2B279',
  paper: '#FFF2E5', paperShade: '#F0DCC6', ink: '#5F2508',
  accent: '#0F7E75', accentSoft: '#7FD9CF', shadow: 'rgba(40,15,4,.45)',
  hookSheet: '#FFF2E5', hookInk: '#5F2508',
};

// Founder Tip Tuesday (`ftt-study`) — the midnight-blue study, brass and parchment.
export const PAPER_FTT: PaperWorldTokens = {
  phoneType: true, lit: true,  // operator 2026-11-05: every show, type that uses the space
  ground: '#14253E', groundDeep: '#0D1930', sheet: '#1D3557', sheetAlt: '#C9A24A',
  paper: '#F0E8D2', paperShade: '#DFD3B6', ink: '#1D3557',
  accent: '#A8822F', accentSoft: '#E2CC92', shadow: 'rgba(8,16,32,.45)',
  hookSheet: '#F0E8D2', hookInk: '#1D3557',
};

// Who Signs The Check (`wsc-goldenrod`) — goldenrod folder, ledger-green ink.
export const PAPER_WSC: PaperWorldTokens = {
  phoneType: true, lit: true,  // operator 2026-11-05: every show, type that uses the space
  ground: '#7A5E10', groundDeep: '#5C460B', sheet: '#F2C94C', sheetAlt: '#B3271D',
  paper: '#FBF3DC', paperShade: '#EBDDB4', ink: '#1F3D2E',
  accent: '#A4551E', accentSoft: '#D9A06B', shadow: 'rgba(60,45,8,.45)',
  hookSheet: '#F2C94C', hookInk: '#1F3D2E',
};

// The Teardown (`ttd-indigo`) — electric-indigo blueprint, safety-orange annotations.
export const PAPER_TTD: PaperWorldTokens = {
  phoneType: true, lit: true,  // operator 2026-11-05: every show, type that uses the space
  ground: '#1D2170', groundDeep: '#141650', sheet: '#2E33A0', sheetAlt: '#9BA8F5',
  paper: '#EDF0FF', paperShade: '#D8DDF2', ink: '#1D2170',
  accent: '#E2661F', accentSoft: '#F9B98E', shadow: 'rgba(10,12,45,.5)',
  hookSheet: '#EDF0FF', hookInk: '#1D2170',
};

// Under the Hood (`uth-circuit`, 2026-11-27): circuit-board teal, parchment, copper.
export const PAPER_UTH: PaperWorldTokens = {
  phoneType: true, lit: true,  // every show, type that uses the space
  ground: '#0B2E2F', groundDeep: '#072122', sheet: '#0F3D3E', sheetAlt: '#C8743A',
  paper: '#EDE6D6', paperShade: '#DCD2BC', ink: '#0F3D3E',
  accent: '#B5622A', accentSoft: '#E6B48F', shadow: 'rgba(4,20,20,.45)',
  hookSheet: '#EDE6D6', hookInk: '#0F3D3E',
};

// Failure Modes Friday (`fmf-alarm`) — brick red, caution yellow (deepened on paper).
export const PAPER_FMF: PaperWorldTokens = {
  phoneType: true, lit: true,  // operator 2026-11-05: every show, type that uses the space
  ground: '#6E1111', groundDeep: '#4E0C0C', sheet: '#9E1B1B', sheetAlt: '#C9CDD2',
  paper: '#FBEFE8', paperShade: '#EDD9CE', ink: '#5A1010',
  accent: '#A87E00', accentSoft: '#F5C518', shadow: 'rgba(45,8,8,.5)',
  hookSheet: '#FBEFE8', hookInk: '#5A1010',
};

// nemock-deep-dive — Dave's deep dives. THE CREAM WORLD (2026-08-07).
//
// Every other paper channel was given its own world and this one never was, so it fell
// through to PAPER_FWF and rendered its Paper* scenes on FWF's violet table — while the
// channel's own locked spec (skills/explainer2/references/paper-world/STYLE.md) says the
// base sheet is cream #f4ecd6 with navy ink and ONE green accent, and while its Magnific
// scene art is generated on exactly that cream. The result was a half-and-half deck: the
// Paper* text/data scenes dark violet, the Figure/Schematic/StatGrid scenes cream. This
// is the missing world, not a repaint — PAPER_FWF is untouched and the `fwf` show keeps
// its violet (papercraft-motion-migration.md §5's "plan one video fully papercraft").
//
// Here the PAGE is the table: ground is the same cream the art is drawn on, so a figure
// sits on the sheet rather than on a panel floating over it. Cards are brighter than the
// page so they still lift off it, and the vignette/shadow run warm kraft rather than ink.
export const PAPER_NEMOCK: PaperWorldTokens = {
  ground: '#f4ecd6',
  groundDeep: '#e3d4b0',
  sheet: '#eee1c2',
  sheetAlt: '#e7d8b6',
  paper: '#fdfaf3',
  paperShade: '#e0d3b8',
  ink: '#2c1e4e',
  accent: '#3ddc84',
  accentSoft: '#a9e7c6',
  shadow: 'rgba(120,92,40,.30)',
  hookSheet: '#f4ecd6',
  hookInk: '#2c1e4e',
  lightTint: '255,252,240',
  lightSurround: '150,120,70',
  // Exactly the green the CLASSIC components already use on this channel (ink.tsx ->
  // BRAND.green). The whole point of this world is that a Paper* kicker and a Schematic
  // kicker are the same colour on the same page.
  kicker: '#3ddc84',
  // First world on the upgrade (operator 2026-11-01: deep dives first, other paper worlds
  // opt in by theme once proven).
  phoneType: true,
  lit: true,
};

// PLG — The Operator's Guide to Product Leadership (2026-08-12). A LIGHT-ground world,
// built on PAPER_NEMOCK rather than on any of the dark tables, for the reason that world
// documents: a Paper* kicker and a Schematic kicker have to be the same colour on the same
// page. Module 1 shipped with 30 of 56 slides on the classic map — bare type and CSS shapes
// on the cream background — because plg-guide was never routed to the papercraft map and
// had no world here, so paperWorldFor() fell back to FWF's purple table.
//
// The ground is #f5f0eb, matching Video.tsx's cream for this theme and STYLE.md §1 exactly,
// so a Paper* scene and a Figure mount sit on one continuous surface. lightTint/
// lightSurround are the warm-falloff tokens (2026-08-07) that make a light table possible
// at all; the original near-black surround reads as grey dirt on cream, which is what kept
// brg-deep-dive off this map back on 2026-08-01.
export const PAPER_PLG: PaperWorldTokens = {
  phoneType: true, lit: true,  // operator 2026-11-05: every paper show
  ground: '#f5f0eb',
  groundDeep: '#e6ddd0',
  sheet: '#efe7dc',
  sheetAlt: '#e8dfd2',
  paper: '#fdfaf5',      // card stock a touch brighter than the table, so cards lift off it
  paperShade: '#e2d8ca',
  ink: '#1b2b4b',
  accent: '#a8481f',
  accentSoft: '#d9a58c',
  shadow: 'rgba(120,92,40,.30)',
  hookSheet: '#f5f0eb',
  hookInk: '#1b2b4b',
  lightTint: '255,252,240',
  lightSurround: '150,120,70',
  surface: 'page',
  elementDir: 'papercraft-plg/elements',
  // The same rust the classic components already use here (ink.tsx PAPER_PLG.accent).
  kicker: '#a8481f',
};

// PMG — The Product Manager's Guide to Getting Sh*t Done (2026-10-19). PLG's light table,
// with the plum accent. Its own elementDir: the warning triangle there is PLG's rust one
// recoloured plum, so no rust leaks onto a plum page.
export const PAPER_PMG: PaperWorldTokens = {
  ...PAPER_PLG,
  accent: '#7a2e5c',
  accentSoft: '#c99ab5',
  elementDir: 'papercraft-pmg/elements',
  kicker: '#7a2e5c',
};

// 3D PAPERCRAFT MATRIX — The Product Manager's Guide to Cybersecurity in Medical Devices
// (2026-10-23). The house papercraft with a Matrix feel, built in paper: a near-black green
// page, forest-green cardstock, sage text cards with deep green ink, ONE phosphor-green
// accent (the studio green, so it matches every green the engine already draws), and hanging
// perforated paper tape as code rain. A PAGE world like PLG/PMG (the page is the table), but
// the page is DARK, so it sets the `page` token that PaperBackground reads. Locked spec:
// skills/explainer2/references/paper-world-matrix/STYLE.md.
export const PAPER_MATRIX: PaperWorldTokens = {
  ground: '#06120c',
  groundDeep: '#020604',
  sheet: '#0f3a24',
  sheetAlt: '#145032',
  paper: '#c9d4c2',      // sage card stock: the pump body's paper in the anchor
  paperShade: '#a9b8a2',
  ink: '#0b2418',
  // The accent PRINTED ON CARDS. Phosphor #3ddc84 on the sage stock is under 2:1, so on
  // paper the accent is a deep green (~3.8:1, bold display type). The phosphor green stays
  // the world's accent everywhere type sits on the dark page: `kicker` below and ink.tsx.
  accent: '#14743f',
  accentSoft: '#a8eec6',
  shadow: 'rgba(0,0,0,.55)',
  hookSheet: '#06120c',
  hookInk: '#e6f5e9',
  lightTint: '160,255,200',
  lightSurround: '2,6,4',
  surface: 'page',
  elementDir: 'papercraft-matrix/elements',
  kicker: '#3ddc84',
  page: {base: '#06120c', light: '120,255,180', surround: '1,4,2',
         rain: 'papercraft-matrix/elements/tape_rain.webp'},
  // Opted into the 2026-11-01 visual upgrade on 2026-11-02 (Dave, from episode 2 of the
  // series on).
  phoneType: true,
  lit: true,
};

// Theme -> world. Every paper channel owns its ground; anything unmapped keeps FWF (and with it
// the phone type scale: an unmapped theme can no longer mean old sizes).
const WORLD_BY_THEME: Record<string, PaperWorldTokens> = {
  'papercraft-matrix': PAPER_MATRIX,
  'nemock-deep-dive': PAPER_NEMOCK,
  'plg-guide': PAPER_PLG,
  'pmg-guide': PAPER_PMG,
  'brg-deep-dive': PAPER_BRG_DEEP,
  'brg-paper': PAPER_BRG,
  'wte-guide': PAPER_WTE,
  'circumvent': PAPER_CIRCUMVENT,
  'fwf': PAPER_SHOW_FWF,
  'mmt-tangerine': PAPER_MMT,
  'ftt-study': PAPER_FTT,
  'wsc-goldenrod': PAPER_WSC,
  'ttd-indigo': PAPER_TTD,
  'fmf-alarm': PAPER_FMF,
  'uth-circuit': PAPER_UTH,
};
export const paperWorldFor = (theme?: string): PaperWorldTokens =>
  (theme && WORLD_BY_THEME[theme]) || PAPER_FWF;

// House timing (spec §3): snap-and-settle, stop-motion energy. Springs only.
export const SNAP = {damping: 13, stiffness: 200} as const;   // place
export const HINGE = {damping: 12, stiffness: 170} as const;  // popup
export const CAM = {damping: 13, stiffness: 190} as const;    // camera steps
