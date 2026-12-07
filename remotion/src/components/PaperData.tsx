import React from 'react';
import {AbsoluteFill, Img, interpolate, spring, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';
import {BRAND} from '../brand';
import {useInk, PAPER_SHADOW} from '../ink';
import {useWorld, CameraMove, PLANE, Plane, PaperTable, PaperCard, PaperProps, usePaperLayout, resolveCamera, usePlace, popupStyle, placeStyle, flick, usePaperPush} from './PaperWorld';
import {PaperSheet, litBoxShadow} from './PaperNote';
import {useTypeScale, useHeadingFamily, PHONE_TYPE} from '../type';
import {figColorize} from './Media';

// Papercraft Motion — data & structure family (papercraft-motion-spec.md §7).
// Charts are physical objects: stairs pop up step by step and a paper pawn
// climbs them; compares are two trays; flows are cards along a paper path.

// W now comes from the world context (per component, below) so each paper
// channel keeps its own ground; see PaperWorld.WorldProvider (2026-07-26).

// `height` is the type scale (the MIN dimension since the portrait pass — frame height in
// landscape, so nothing moves there); `top` is a real vertical position and stays in frame
// units, pulled up a little in portrait where the frame is much taller than it is wide.
// Phone type (2026-11-01): a kicker with no title under it IS the slide's headline, so it is
// set as one; above a title it stays a small green eyebrow, at a size a phone can read.
const darkHex = (hex: string) => {
  const n = parseInt((hex || '#fff').replace('#', '').slice(0, 6), 16);
  return 0.2126 * ((n >> 16) & 255) + 0.7152 * ((n >> 8) & 255) + 0.0722 * (n & 255) < 90;
};
const Kicker: React.FC<{text?: string; height: number; hasTitle?: boolean}> = ({text, height, hasTitle}) => {
  const W = useWorld();
  const {portrait} = usePaperLayout();
  const {height: frameH} = useVideoConfig();
  const {on: phone, ts} = useTypeScale();
  const headFamily = useHeadingFamily();
  if (text && phone) {
    return hasTitle ? (
      <div style={{position: 'absolute', top: frameH * (portrait ? 0.07 : 0.07), left: 0, right: 0, textAlign: 'center',
                   fontFamily: BRAND.font, fontWeight: 800, fontSize: ts('eyebrow', 0), letterSpacing: 4,
                   textTransform: 'uppercase', color: W.kicker ?? W.accentSoft}}>{text}</div>
    ) : (
      // A lone kicker sits on the PAGE, not on a card. W.ink is card ink, which on a dark-page
      // world (papercraft-matrix) was dark green on the dark page (2026-11-02 proof, s09); the
      // page's own light ink there is hookInk. A dark TABLE world (wte-guide, brg: navy ground,
      // navy card ink) takes its paper colour for the same reason. Light worlds keep W.ink.
      <div style={{position: 'absolute', top: frameH * 0.06, left: '6%', right: '6%', textAlign: 'center',
                   fontFamily: headFamily, fontWeight: 900, fontSize: ts('heading', 0), lineHeight: 1.08,
                   letterSpacing: -0.5, textWrap: 'balance' as any,
                   color: W.page ? W.hookInk : W.surface !== 'page' && darkHex(W.ground) ? W.paper : W.ink}}>{text}</div>
    );
  }
  return text ? (
    <div style={{position: 'absolute', top: frameH * (portrait ? 0.08 : 0.12), left: 0, right: 0, textAlign: 'center',
                 fontFamily: BRAND.font, fontWeight: 800, fontSize: ts('eyebrow', height * 0.026), letterSpacing: 5,
                 textTransform: 'uppercase', color: W.kicker ?? W.accentSoft}}>{text}</div>
  ) : null;
};

// ---------------------------------------------------------------------------
// PaperStairs — trend/chart as a physical staircase. Steps popup in sequence
// (anchored so the LAST step lands on cueFrames.land when given); the pawn
// element climbs them; the end label places on a tag at the top step.
// fields: {kicker, points:[num], endLabel, kind, cueFrames:{land?}}
export const PaperStairs: React.FC<{fields: any; durationInFrames: number}> = ({fields, durationInFrames}) => {
  const W = useWorld();
  const frame = useCurrentFrame();
  const {fps, width, height: frameH} = useVideoConfig();
  // Type/step metrics track the min dimension; the staircase's own floor and height are
  // frame-vertical, so they get portrait numbers that keep it clear of the caption band.
  const {portrait, M: height} = usePaperLayout();
  const {ts} = useTypeScale();
  const lit = Boolean(W.lit);
  const raw: number[] = (fields.points || []).map((p: any) => (typeof p === 'number' ? p : p?.value ?? 0));
  const pts = raw.slice(0, 8);
  const n = Math.max(2, pts.length);
  const lo = Math.min(...pts), hi = Math.max(...pts);
  const norm = (v: number) => (hi === lo ? 0.5 : (v - lo) / (hi - lo));
  const cf = fields.cueFrames || {};
  const lastAt = cf.land ?? Math.round(durationInFrames * 0.5);
  // spread the build across the story (start ~12% in), still landing the last
  // step exactly on the cue — a late cue must not compress the whole staircase
  // into one slam at the end
  const GAP = Math.max(7, Math.round((lastAt - durationInFrames * 0.12) / Math.max(1, n - 1)));
  const stepAt = (i: number) => lastAt - (n - 1 - i) * GAP;

  const areaW = width * (portrait ? 0.84 : 0.6), stepW = areaW / n;
  // Portrait: floor at 0.66 (clear of the caption band) and a shorter rise, so the whole
  // staircase plus its end tag fits between the kicker and the captions.
  const baseY = frameH * (portrait ? 0.66 : 0.78), maxH = frameH * (portrait ? 0.3 : 0.4);
  const topY = (i: number) => baseY - (frameH * (portrait ? 0.07 : 0.09) + norm(pts[i]) * maxH);
  const x = (i: number) => width * (portrait ? 0.08 : 0.2) + i * stepW;

  // the pawn climbs: piecewise ease to each newly-popped step top (tiny hop arc)
  let px = x(0) + stepW / 2, py = topY(0);
  for (let i = 1; i < n; i++) {
    const t = interpolate(frame, [stepAt(i) + 4, stepAt(i) + 13], [0, 1], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
    px += (x(i) + stepW / 2 - px) * t;
    py += (topY(i) - py) * t - Math.sin(Math.PI * t) * height * 0.045;
  }
  const pawnW = width * (portrait ? 0.07 : 0.045);
  const pawnIn = usePlace(stepAt(0) + 2);

  return (
    <AbsoluteFill style={{overflow: 'hidden'}}>
      <PaperTable seed={fields.endLabel || 'stairs'} tightenAt={lastAt} mood={fields.kind === 'bad' ? 'hard' : 'soft'} />
      <PaperProps items={fields.props} />
      <Kicker text={fields.kicker} height={height} />
      {pts.map((_, i) => {
        const st = popupStyle(frame, fps, stepAt(i));
        return (
          // real paper columns (phase 3). Each step gets its own substrate id so a staircase
          // is not the same sheet of paper repeated across every riser.
          <div key={i} style={{position: 'absolute', left: x(i), top: topY(i), width: stepW * 0.94,
                               height: baseY - topY(i), borderRadius: lit ? 3 : 8,
                               boxShadow: lit ? litBoxShadow(height, 0.9) : `0 ${height * 0.014}px ${height * 0.03}px ${W.shadow}`, ...st}}>
            <PaperSheet id={`stair:${i}`} radius={lit ? 3 : 8} edge={9} tint={W.paper} />
          </div>
        );
      })}
      {/* the climber (zIndex above the end tag so it never hides beneath it) */}
      <div style={{position: 'absolute', zIndex: 2, left: px - pawnW / 2, top: py - pawnW * 1.9, width: pawnW, ...pawnIn.object}}>
        <Img src={staticFile('papercraft/elements/el_pawn.png')} style={{width: '100%', display: 'block',
             filter: `drop-shadow(0 ${height * 0.01}px ${height * 0.018}px ${W.shadow})`}} />
      </div>
      {fields.endLabel ? (
        <div style={{position: 'absolute', left: Math.min(x(n - 1) + stepW * 0.1, width * (portrait ? 0.5 : 0.78)), top: topY(n - 1) - height * 0.26,
                     ...placeStyle(frame, fps, height, lastAt + 8)}}>
          <PaperCard id={`stairlbl:${fields.end_label ?? ''}`} family="card_tag" style={{display: 'inline-block', padding: `${height * 0.012}px ${width * 0.016}px`, borderRadius: 10, transform: 'rotate(1.4deg)'}}>
            <div style={{fontFamily: BRAND.font, fontWeight: 800, fontSize: ts('body', height * 0.03), color: W.accent, whiteSpace: 'nowrap'}}>{fields.endLabel}</div>
          </PaperCard>
        </div>
      ) : null}
    </AbsoluteFill>
  );
};

// ---------------------------------------------------------------------------
// PaperCompare — two paper trays popup left then right; the "bad" side sits in
// harder shadow with a plum header strip (the palette carries the judgment).
// fields: {kicker, title?, accent?, left:{title,value,kind}, right:{title,value,kind}, cueFrames:{l?,r?}}
export const PaperCompare: React.FC<{fields: any; durationInFrames?: number}> = ({fields, durationInFrames = 300}) => {
  const push = usePaperPush(durationInFrames);
  const W = useWorld();
  const ink = useInk();
  const frame = useCurrentFrame();
  const {fps, width} = useVideoConfig();
  const titleIn = spring({frame, fps, config: {damping: 18, stiffness: 90}});  // Figure's kIntro
  // Portrait stacks the two trays top/bottom — the same collision CvgCompare fixed: two
  // columns in a 1080-wide frame are too narrow to hold a tray's own words.
  const {portrait, M: height, reserve} = usePaperLayout();
  const cf = fields.cueFrames || {};
  const lAt = cf.l ?? 8, rAt = cf.r ?? 20;
  // The "bad" header paints W.paper on W.sheet. That reads only while `sheet` is DARK,
  // which it is in every world here except the LIGHT ones: PAPER_PLG has sheet #efe7dc
  // and paper #fdfaf5, so the band came out near-white on pale cream and the header
  // simply vanished. Module 4 rendered six compares with unreadable left titles
  // ("DOES IT WORK?", "OUTPUT", "FEATURE TEAM") before anyone saw a frame.
  // Choose the pair from the sheet's own luminance: dark worlds are byte-identical,
  // light worlds get an ink band instead, which still carries the judgment.
  // Same reasoning the `kicker` token already documents — on a light ground, one value
  // cannot do both jobs.
  const lum = (hex: string) => {
    const h = (hex || '').replace('#', '');
    if (h.length < 3) return 0;
    const full = h.length === 3 ? h.split('').map((c) => c + c).join('') : h;
    const n = parseInt(full.slice(0, 6), 16);
    return (0.2126 * ((n >> 16) & 255) + 0.7152 * ((n >> 8) & 255) + 0.0722 * (n & 255)) / 255;
  };
  const lightSheet = lum(W.sheet) > 0.55;
  const {on: phone, ts, fill} = useTypeScale();
  const headFamily = useHeadingFamily();
  const lit = Boolean(W.lit);
  // Fill the band (operator 2026-11-14): trays take 0.44 of the width each on a phone and the
  // value takes the largest size that wraps inside its tray; the shorter of the two values does
  // not get bigger than the longer one, so a pair reads as a pair.
  const trayW = width * (portrait ? 0.78 : phone ? 0.44 : 0.36);
  const valBoxW = trayW - 2 * width * 0.018;
  // 0.26H let a two-line value push the tray into the caption band (#85 s04 proof); 0.2H holds.
  const valBoxH = height * (fields.title ? 0.2 : 0.27);
  const valPx = Math.min(...[fields.left, fields.right].map((d: any) =>
    fill(String(d?.value ?? ''), valBoxW, valBoxH, height * 0.042, {max: 0.1, min: 'label'})));
  // a title here sits on the table, not on a card: on a dark table (wte-guide) ink.body vanished
  const onDark = phone && W.surface !== 'page' && !W.page && darkHex(W.ground);
  const tray = (d: any, at: number) => {
    const bad = d?.kind === 'bad';
    const st = popupStyle(frame, fps, at);
    const band = bad ? (lightSheet ? W.ink : W.sheet) : W.accentSoft;
    return (
      <div style={{flex: portrait ? '0 0 auto' : 1, position: 'relative',
                   width: portrait ? trayW : undefined, maxWidth: portrait ? undefined : trayW}}>
        {lit ? null : (
        <div style={{position: 'absolute', left: '50%', bottom: -height * 0.018, width: '86%', height: height * 0.036,
                     transform: 'translateX(-50%)', background: W.shadow, borderRadius: '50%',
                     filter: `blur(${bad ? 12 : 8}px)`, opacity: frame >= at ? (bad ? 1 : 0.75) : 0}} />)}
        {/* the tray body is real paper (phase 2); the flat W.paper fill and the fake
            borderBottom "thickness" are what made it read as a UI panel next to the
            generated art. The header band still paints over the paper, which is correct —
            it is ink on the card, not a second material. */}
        <div style={{...st, position: 'relative', borderRadius: lit ? 6 : 18, overflow: lit ? 'visible' : 'hidden',
                     boxShadow: lit ? litBoxShadow(height, bad ? 1.5 : 1)
                       : `0 ${height * (bad ? 0.026 : 0.016)}px ${height * (bad ? 0.05 : 0.034)}px ${W.shadow}`}}>
          <PaperSheet id={`tray:${d?.title ?? ''}`} radius={lit ? 6 : 18} tint={W.paper} />
          {lit ? (
            // lit: the header is a tinted paper label stuck across the card, not a CSS band
            <div style={{position: 'relative', margin: `${height * 0.022}px auto 0`, width: 'fit-content', maxWidth: '88%',
                         padding: `${height * 0.012}px ${height * 0.03}px`, textAlign: 'center',
                         transform: `rotate(${bad ? 1.2 : -1.2}deg)`, boxShadow: litBoxShadow(height, 0.35),
                         fontFamily: BRAND.font, fontWeight: 800, fontSize: ts('body', height * 0.026), letterSpacing: 2,
                         textTransform: 'uppercase', color: bad ? W.paper : W.ink}}>
              <PaperSheet id={`band:${d?.title ?? ''}`} family="card_tag" radius={4} edge={7} tint={band} />
              <span style={{position: 'relative'}}>{d?.title}</span>
            </div>
          ) : (
          <div style={{position: 'relative', background: band,
                       padding: `${height * 0.014}px 0`, textAlign: 'center',
                       fontFamily: BRAND.font, fontWeight: 800, fontSize: ts('sub', height * 0.026), letterSpacing: 3,
                       textTransform: 'uppercase', color: bad ? W.paper : W.ink}}>{d?.title}</div>
          )}
          <div style={{position: 'relative', padding: `${height * 0.03}px ${width * 0.018}px`, fontFamily: BRAND.font, fontWeight: 900,
                       fontSize: valPx, lineHeight: 1.12, color: W.ink, textAlign: 'center',
                       mixBlendMode: lit ? 'multiply' : undefined}}>{d?.value}</div>
        </div>
      </div>
    );
  };
  return (
    <AbsoluteFill style={{overflow: 'hidden'}}>
      <PaperTable seed={(fields.left?.title || '') + 'vs'} />
      <PaperProps items={fields.props} />
      <Kicker text={fields.kicker} height={height} hasTitle={Boolean(fields.title)} />
      <AbsoluteFill style={{alignItems: 'center', justifyContent: 'center', paddingBottom: reserve, ...push}}>
        {fields.title ? (
          // The header line (2026-09-26; the type map dropped it until then). Styled as
          // Figure's persistent title in Media.tsx, so a compare and a figure on the same page
          // read as one voice: same weight, size, leading, shadow, accent colouring and
          // entrance spring, and the same 0.075 clearance below it (Figure's clears its
          // mount's tape; here it gives the trays the same air). `height` is this family's
          // type scale, which in landscape IS the frame height Figure sizes from, so a
          // landscape title matches Figure's to the pixel; portrait tracks M like every other
          // paper size. The measure is Figure's too: its scene pads 6% a side, and the title
          // pads another 4% of what is left.
          <div style={{textAlign: 'center', maxWidth: width * 0.88 * 0.92, fontFamily: phone ? headFamily : BRAND.font, color: onDark ? W.paper : ink.body,
                       fontWeight: 900, fontSize: ts('heading', height * 0.042), lineHeight: phone ? 1.08 : 1.16, opacity: titleIn,
                       letterSpacing: phone ? -0.5 : undefined,
                       marginBottom: height * (phone ? 0.06 : 0.075), textShadow: ink.paper ? PAPER_SHADOW : '0 3px 18px rgba(0,0,0,.6)'}}>
            {figColorize(fields.title, fields.accent, [], onDark ? W.accentSoft : ink.accent)}
          </div>
        ) : null}
        <div style={{display: 'flex', flexDirection: portrait ? 'column' : 'row',
                     gap: portrait ? height * 0.05 : width * 0.05, width: '100%',
                     justifyContent: 'center', alignItems: portrait ? 'center' : 'stretch'}}>
          {tray(fields.left, lAt)}
          {tray(fields.right, rAt)}
        </div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};

// ---------------------------------------------------------------------------
// PaperSteps — a flow as popup cards along a violet paper path; each card pops
// AS its step is spoken (itemTimes), the path strip extends to meet it, and the
// camera steps laterally with the active card.
// fields: {kicker, steps:[string|{title}], itemTimes?}
export const PaperSteps: React.FC<{fields: any; durationInFrames: number}> = ({fields, durationInFrames}) => {
  const push = usePaperPush(durationInFrames);
  const W = useWorld();
  const frame = useCurrentFrame();
  const {fps, width, height: frameH} = useVideoConfig();
  // Portrait runs the flow DOWN the frame instead of across it (CvgSteps' fix): a row of
  // cards in a 1080-wide frame gives each step a column narrower than its own label.
  const {portrait, M: height, reserve} = usePaperLayout();
  const {on: phone, ts, fill} = useTypeScale();
  const lit = Boolean(W.lit);
  const steps: string[] = (fields.steps || []).map((s: any) => (typeof s === 'string' ? s : s?.title || ''));
  const n = Math.max(1, steps.length);
  const itemTimes: (number | null)[] = fields.itemTimes || [];
  const per = durationInFrames / (n + 1);
  const at = (i: number) => (itemTimes[i] != null ? (itemTimes[i] as number) : Math.round((i + 0.5) * per));

  // Phone worlds use a little more of the width (0.9, gaps 0.016W) and lift the 0.29W cap for
  // short flows; off a phone world the row is exactly what it was (0.86, 0.02W, 0.24W).
  const areaW = width * (phone && !portrait ? 0.9 : 0.86);
  const gapX = width * (phone && !portrait ? 0.016 : 0.02);
  const cardW = portrait ? width * 0.72 : Math.min(width * (W.phoneType ? 0.4 : 0.24), areaW / n - gapX);
  const cx = (i: number) => (portrait ? width * 0.5 : (width - areaW) / 2 + (areaW / n) * (i + 0.5));
  // vertical lane for the portrait stack: below the kicker, above the caption reserve
  // (5% clear of the reserve: a long last card reached the two-line caption pill, 2026-11-05 proof)
  const areaTop = frameH * 0.17, areaH = frameH - areaTop - reserve - frameH * 0.05;
  const cy = (i: number) => areaTop + (areaH / n) * (i + 0.5);

  // FILL THE BAND (visual review 2026-11-29, again 12-06 on pmg-guide and nemock-deep-dive).
  // The step text was set at `body`, or `sub` (44 px, under the floor) once any step passed
  // 45 characters, and the row was pinned at 0.29H, so the cards read near source-line size
  // with the lower half of the band empty paper. On a phone world the text now takes the
  // largest size, up to the `label` role, at which every step wraps inside its card and the
  // tallest card still fits the band (one size for the whole row, so it reads as a set; never
  // under the label floor). The cards share the tallest card's height and the row is centred
  // in the band between the heading and the captions; portrait centres each card in its lane.
  const padY = height * 0.022, padX = width * 0.012;
  const numPx = ts('label', height * 0.05), numGap = height * 0.01, LH = 1.18;
  const estLines = (text: string, px: number, boxW: number) => {   // fill()'s own wrap estimate
    let k = 1, w = 0;
    for (const word of String(text || '').split(/\s+/).filter(Boolean)) {
      const ww = word.length * 0.58 * px;
      if (w === 0) w = ww;
      else if (w + 0.3 * px + ww <= boxW) w += 0.3 * px + ww;
      else { k += 1; w = ww; }
    }
    return k;
  };
  // landscape band: under the lone-kicker heading (Kicker: top 0.06H, 0.88W measure), above the
  // two-line caption block (bottom 0.16H + 2.9 caption lines = 0.72H at 1080), 0.02H clear
  const headPx = ts('heading', 0);
  const bandTop = frameH * 0.06 + (fields.kicker ? estLines(fields.kicker, headPx, width * 0.88) * headPx * 1.08 : 0) + frameH * 0.05;
  const bandH = frameH * 0.7 - bandTop;
  const laneH = areaH / n - height * 0.05;   // portrait: one card's lane, leaving the strip's gap
  const textW = cardW - 2 * padX;
  const textH = (portrait ? laneH : bandH) - 2 * padY - numPx - numGap;
  const stepPx = phone
    ? Math.min(...steps.map((s) => fill(s, textW, textH, 0, {max: PHONE_TYPE.label.size, min: 'label', lh: LH})))
    : ts(steps.some((t: any) => String(t).length > 45) ? 'sub' : 'body', height * 0.028);
  const cardH = Math.min(portrait ? laneH : bandH,
    2 * padY + numPx + numGap + Math.max(...steps.map((s) => estLines(s, stepPx, textW))) * stepPx * LH);
  const rowTop = bandTop + Math.max(0, (bandH - cardH) / 2);
  const cardTop = (i: number) => (portrait ? (phone ? cy(i) - cardH / 2 : cy(i) - height * 0.06)
                                           : phone ? rowTop : frameH * 0.42);

  // The lateral step is DECORATION, not necessity: cardW is solved so the whole row
  // fits on screen with an equal margin each side, so every card is already visible and
  // the camera is only nodding toward the one being spoken. It must therefore never
  // travel far enough to push the outermost card off the frame — and on the stage plane
  // (factor 1.0) a pan of d costs exactly d*width of frame, on top of what the zoom and
  // usePaperPush have already eaten from the margin.
  //
  // #55 shipped a fixed 0.3 coefficient. On a four-card row that spends 0.097 of a 0.048
  // budget, and BOTH four-card steps slides rendered with card 1 clipped mid-word at the
  // left edge ("hich problems we"). It went unnoticed because the clip only appears once
  // the LAST card lands — the mid-scene frame a spot check catches looks perfect.
  // Budget it from the geometry instead, so it stays safe for any n.
  // Budget against the spring's PEAK, not where it settles. CAM is {damping 13,
  // stiffness 190}, a damping ratio of ~0.47, so it is underdamped and sails about 19%
  // past its target before coming back. A budget spent to the settle point is overspent
  // by a fifth at the moment the eye is most likely to be watching the card move.
  const CAM_ZOOM = 1.05, PUSH_MAX = 1.025;   // usePaperPush's default, compounding inside the plane
  const OVERSHOOT = 1.19;                    // exp(-pi*z/sqrt(1-z^2)) for z = 13/(2*sqrt(190))
  const zoomPeak = 1 + (CAM_ZOOM - 1) * OVERSHOOT;
  const margin = (cx(0) - cardW / 2) / width;                       // equal on both sides by construction
  // Spend 60% of what is free, not all of it: a card whose edge lands exactly on the
  // frame edge is not clipped, but it reads as though it is about to be, which is the
  // same design smell in a nicer suit.
  const SPEND = 0.6;
  const budget = Math.max(0, 0.5 - (0.5 - margin) * PUSH_MAX * zoomPeak) * SPEND;
  const spread = Math.max(...steps.map((_, i) => Math.abs(cx(i) / width - 0.5)), 1e-6);
  const panK = Math.min(0.3, budget / (spread * OVERSHOOT));
  const moves: CameraMove[] = n > 3 && !portrait
    ? steps.slice(1).map((_, i) => ({at: at(i + 1), to: {x: 0.5 + (cx(i + 1) / width - 0.5) * panK, zoom: CAM_ZOOM}}))
    : [];
  const cam = resolveCamera(frame, fps, moves);

  return (
    <AbsoluteFill style={{overflow: 'hidden'}}>
      <Plane cam={cam} factor={PLANE.table}><PaperTable seed={steps[0] || 'steps'} /></Plane>
      {/* props sit OUTSIDE the camera planes: they stand at the frame's corners, so they
          must not ride the lateral camera step that tracks the active flow card */}
      <PaperProps items={fields.props} />
      <Plane cam={cam} factor={PLANE.stage}>
        <AbsoluteFill style={{...push}}>
        <Kicker text={fields.kicker} height={height} />
        {steps.map((s, i) => {
          const st = popupStyle(frame, fps, at(i));
          const stripT = i > 0 ? interpolate(frame, [at(i) - 5, at(i) + 2], [0, 1], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'}) : 0;
          return (
            <React.Fragment key={i}>
              {i > 0 ? (
                // the connector between stages is a laid paper strip, not a drawn bar —
                // horizontal between columns at 16:9, vertical between rows in portrait
                <div style={portrait
                  // sits in the GAP between two stacked cards, centred on the midpoint —
                  // a strip spanning card-centre to card-centre paints across their labels
                  ? {position: 'absolute', left: cx(i) - height * 0.007,
                     top: (cy(i - 1) + cy(i)) / 2 - height * 0.025, width: height * 0.014,
                     height: height * 0.05, borderRadius: 6,
                     transform: `scaleY(${stripT})`, transformOrigin: 'center top',
                     boxShadow: `0 ${height * 0.006}px ${height * 0.014}px ${W.shadow}`}
                  // 16:9 spans card-centre to card-centre, so it MUST sit behind the cards
                  // (zIndex 0 against the card's 1). The portrait branch above solved the
                  // same problem by sitting in the gap; this branch kept the full span and
                  // painted straight across the labels — on a two-line card the strip ran
                  // through the second line ("and for them", "solving them"), and four of
                  // module 1's five cards lost half a line to it. Behind the cards the strip
                  // still shows in every gap, so nothing about the look changes except that
                  // the type is legible.
                  : {position: 'absolute', left: cx(i - 1), top: phone ? rowTop + cardH / 2 - height * 0.007 : frameH * 0.545, width: cx(i) - cx(i - 1),
                     height: height * 0.014, borderRadius: 6, zIndex: 0,
                     transform: `scaleX(${stripT})`, transformOrigin: 'left center',
                     boxShadow: lit ? litBoxShadow(height, 0.3) : `0 ${height * 0.006}px ${height * 0.014}px ${W.shadow}`}}>
                  <PaperSheet id={`strip:${i}`} family="card_tag" radius={6} edge={5} tint={W.sheetAlt} />
                </div>
              ) : null}
              <div style={{position: 'absolute', left: cx(i) - cardW / 2, zIndex: 1, top: cardTop(i), width: cardW}}>
                <div style={{position: 'absolute', left: '50%', bottom: -height * 0.014, width: '82%', height: height * 0.028,
                             transform: 'translateX(-50%)', background: W.shadow, borderRadius: '50%', filter: 'blur(7px)',
                             opacity: frame >= at(i) && !lit ? 1 : 0}} />
                <div style={{...st, position: 'relative', borderRadius: lit ? 5 : 16,
                             boxShadow: lit && frame >= at(i) ? litBoxShadow(height) : undefined,
                             padding: `${padY}px ${padX}px`, textAlign: 'center',
                             // phone: every card the row's height, its words centred in it
                             ...(phone ? {minHeight: cardH - 2 * padY, display: 'flex', flexDirection: 'column', justifyContent: 'center'} : {})}}>
                  <PaperSheet id={`flowcard:${i}:${s}`} radius={lit ? 5 : 16} tint={W.paper} />
                  <div style={{position: 'relative', fontFamily: BRAND.font, fontWeight: 900, fontSize: numPx, color: W.accent, lineHeight: 1}}>{i + 1}</div>
                  <div style={{position: 'relative', fontFamily: BRAND.font, fontWeight: 800, fontSize: stepPx, color: W.ink,
                               lineHeight: LH, marginTop: numGap}}>{s}</div>
                </div>
              </div>
            </React.Fragment>
          );
        })}
        </AbsoluteFill>
      </Plane>
    </AbsoluteFill>
  );
};

// ---------------------------------------------------------------------------
// PaperList — items place one by one AS they're said: lilac number chip + a
// cream strip per item. fields: {kicker, title, items[], itemTimes?}
export const PaperList: React.FC<{fields: any; durationInFrames: number}> = ({fields, durationInFrames}) => {
  const push = usePaperPush(durationInFrames);
  const W = useWorld();
  const frame = useCurrentFrame();
  const {fps, width} = useVideoConfig();
  const {M: height, reserve} = usePaperLayout();
  const items: string[] = fields.items || [];
  const itemTimes: (number | null)[] = fields.itemTimes || [];
  const per = durationInFrames / Math.max(1, items.length + 1);
  const at = (i: number) => (itemTimes[i] != null ? (itemTimes[i] as number) : Math.round(i * per));
  const {on: phone, ts, floor} = useTypeScale();
  const lit = Boolean(W.lit);
  // phone: fill the band (operator 2026-11-14). The rows share the height above the captions,
  // and the longest item caps the size by width; long items still bottom out at the label floor
  // rather than run off the page. Was: label size (67 px) for every list, however few its rows.
  const maxLen = Math.max(...items.map((t) => String(t).length), 1);
  const listW = width * 0.8;
  const availH = height * (fields.title ? 0.5 : 0.6);
  const itemPx = phone
    ? Math.max(floor('label'), Math.round(Math.min(height * 0.1,
        availH / (Math.max(1, items.length) * 1.75),
        (listW * 0.86) / (maxLen * 0.56))))
    : height * 0.038;
  const chip = phone ? itemPx * 1.3 : height * 0.062;
  return (
    <AbsoluteFill style={{overflow: 'hidden'}}>
      <PaperTable seed={fields.title || fields.kicker || 'list'} />
      <PaperProps items={fields.props} />
      <Kicker text={fields.kicker} height={height} hasTitle={Boolean(fields.title)} />
      <AbsoluteFill style={{alignItems: 'center', justifyContent: 'center', paddingBottom: reserve, ...push}}>
        <div>
          {fields.title ? (
            <div style={{...placeStyle(frame, fps, height, 4), marginBottom: height * 0.024}}>
              <PaperCard id={`ctrlbl:${fields.label ?? ''}`} family="card_tag" style={{display: 'inline-block', padding: `${height * 0.012}px ${width * 0.02}px`, borderRadius: 12}}>
                <div style={{fontFamily: BRAND.font, fontWeight: 900, fontSize: ts('label', height * 0.036), color: W.ink}}>{fields.title}</div>
              </PaperCard>
            </div>
          ) : null}
          {items.map((it, i) => (
            <div key={i} style={{display: 'flex', alignItems: 'center', gap: width * 0.014,
                                 marginBottom: height * (phone ? 0.028 : 0.02), ...placeStyle(frame, fps, height, at(i))}}>
              <div style={{position: 'relative', width: chip, height: chip, borderRadius: 12,
                           display: 'flex', alignItems: 'center', justifyContent: 'center', flex: '0 0 auto',
                           boxShadow: lit ? litBoxShadow(height, 0.5) : `0 ${height * 0.008}px ${height * 0.016}px ${W.shadow}`,
                           transform: lit ? `rotate(${i % 2 ? 2 : -2.5}deg)` : undefined,
                           fontFamily: BRAND.font, fontWeight: 900, fontSize: phone ? itemPx : height * 0.034, color: W.ink}}>
                <PaperSheet id={`num:${i}`} family="card_tag" radius={12} edge={7} tint={W.accentSoft} />
                <span style={{position: 'relative'}}>{i + 1}</span>
              </div>
              <PaperCard id={`step:${i}`} style={{padding: `${height * 0.012}px ${width * 0.018}px`, borderRadius: lit ? 6 : 12,
                                 boxShadow: lit ? litBoxShadow(height, 0.8) : `0 ${height * 0.01}px ${height * 0.02}px ${W.shadow}`,
                                 maxWidth: phone ? listW - chip - width * 0.014 : undefined,
                                 transform: `rotate(${i % 2 ? 0.5 : -0.5}deg)`}}>
                <div style={{fontFamily: BRAND.font, fontWeight: 800, fontSize: itemPx, color: W.ink, lineHeight: 1.12,
                             mixBlendMode: lit ? 'multiply' : undefined}}>{it}</div>
              </PaperCard>
            </div>
          ))}
        </div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};

// ---------------------------------------------------------------------------
// PaperBookCTA — the close: the real book cover stands on the table (places with a
// settle + shadow), the offer card places beside it, warm soft light.
// fields: {kicker, headline, accent, subkicker, image (book cover, staged)}
export const PaperBookCTA: React.FC<{fields: any; durationInFrames?: number}> = ({fields, durationInFrames = 300}) => {
  const push = usePaperPush(durationInFrames);
  const W = useWorld();
  const frame = useCurrentFrame();
  const {width} = useVideoConfig();
  // Portrait stands the book ABOVE the offer card rather than beside it — side by side,
  // neither the cover nor the headline gets a usable width in a 1080-wide frame.
  const {portrait, M: height, reserve} = usePaperLayout();
  const book = usePlace(6);
  const card = usePlace(16);
  const {on: phone, ts, fill} = useTypeScale();
  const headFamily = useHeadingFamily();
  const lit = Boolean(W.lit);
  // With no book cover (the default since 2026-11-06) the offer card has the frame to itself,
  // so it fills the band (operator 2026-11-14): 0.8 of the width and the largest headline that
  // fits. Beside a cover it keeps its old 0.44 width and heading size.
  const solo = !fields.image;
  const cardW = width * (portrait ? 0.86 : solo ? 0.8 : 0.44);
  const ctaPx = solo ? fill(fields.headline || '', cardW - 2 * width * 0.028, height * 0.36, height * 0.058)
                     : ts('heading', height * 0.058);
  return (
    <AbsoluteFill style={{overflow: 'hidden'}}>
      <PaperTable seed={fields.headline || 'cta'} />
      <PaperProps items={fields.props} />
      <AbsoluteFill style={{flexDirection: portrait ? 'column' : 'row', alignItems: 'center', justifyContent: 'center',
                            ...push,
                            gap: portrait ? height * 0.04 : width * 0.05,
                            // A solo card centres in the band ABOVE the captions, the same reserve
                            // PaperStatement keeps: centred on the whole frame, its bottom edge sat
                            // on the caption pill (#85 s43 still, 2026-11-26).
                            padding: portrait ? `0 6% ${reserve}px`
                                     : solo && phone ? `0 6% ${height * 0.14}px` : '0 6%'}}>
        {fields.image ? (
          <div style={{position: 'relative', width: width * (portrait ? 0.42 : 0.24)}}>
            <div style={{position: 'absolute', left: '50%', bottom: -height * 0.022, width: '92%', height: height * 0.04,
                         transform: 'translateX(-50%)', background: W.shadow, borderRadius: '50%', filter: 'blur(11px)', opacity: lit ? 0 : book.shadowOpacity}} />
            <div style={book.object}>
              <Img src={staticFile(fields.image)} style={{width: '100%', display: 'block', borderRadius: lit ? 3 : 10,
                   boxShadow: lit ? litBoxShadow(height, 1.6) : `0 ${height * 0.02}px ${height * 0.05}px ${W.shadow}`, transform: 'rotate(-2deg)'}} />
            </div>
          </div>
        ) : null}
        <div style={{position: 'relative', maxWidth: cardW}}>
          <div style={{position: 'absolute', left: '50%', bottom: -height * 0.016, width: '88%', height: height * 0.03,
                       transform: 'translateX(-50%)', background: W.shadow, borderRadius: '50%', filter: 'blur(9px)', opacity: lit ? 0 : card.shadowOpacity}} />
          <PaperCard id={`ctacard:${fields.headline ?? ''}`} style={{...card.object, padding: `${height * 0.03}px ${width * 0.028}px`, borderRadius: 20}}>
            {fields.kicker ? (
              <div style={{fontFamily: BRAND.font, fontWeight: 800, fontSize: ts(solo ? 'body' : 'eyebrow', height * 0.022), letterSpacing: 4,
                           textTransform: 'uppercase', color: W.accent, marginBottom: height * 0.014}}>{fields.kicker}</div>
            ) : null}
            <div style={{fontFamily: headFamily, fontWeight: 900, fontSize: ctaPx, lineHeight: 1.08, color: W.ink}}>
              {fields.headline}
            </div>
            {fields.subkicker ? (
              <div style={{fontFamily: BRAND.font, fontWeight: 700, fontSize: ts(solo ? 'body' : 'sub', height * 0.028), color: W.accent,
                           marginTop: height * 0.02, lineHeight: 1.3}}>{fields.subkicker}</div>
            ) : null}
          </PaperCard>
        </div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
