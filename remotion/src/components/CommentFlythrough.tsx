import React from 'react';
import {AbsoluteFill, Img, interpolate, spring, staticFile, useCurrentFrame, useVideoConfig, Easing} from 'remotion';
import {litBoxShadow} from './PaperNote';

// COMMENT FLY-THROUGH (2026-12-11, #88 Theranos; operator request: "dozens and dozens" of
// public comments, each zooming toward the viewer and fading as the next arrives).
//
// A wall of screenshot cards flies at the camera out of the page's vanishing point. Each card
// is born small near the centre, grows on a perspective curve (scale = 1/z as z runs toward
// the lens), drifts outward along its own seeded ray, and fades before it reaches full size,
// so no card lingers long enough to need reading. Spawns accelerate. Then, on the `hero` cue,
// the stream stops and one image (a hero post, or any art) settles front and centre above the
// caption band and holds.
//
// Deterministic: every value is a function of the frame and a seeded hash of the card index.
// No CSS animation, no Math.random.
//
// fields:
//   cards: string[]        screenshot paths (staged by the engine like `image`)
//   hero?: string          image that lands and holds (optional)
//   heroMaxW?: number      hero width cap, fraction of frame width (default 0.66)
//   cueFrames?.hero        frame (scene-relative) the hero lands; default 55% of the scene
//   seed?: string          reshuffles order and rays (use a different seed for a reprise)
//   rate?: [number, number] spawn interval in frames, first and last (default [4, 2])
//   life?: number          frames each card lives (default 60)
//   heroCard?: boolean     mount the hero on a white card (screenshots) vs bare art (default true)

const hash = (s: string): number => {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  // murmur3 fmix32: bare FNV gives keys that differ in their last character nearly equal
  // values, so consecutive cards shared one ray and stacked on a line (#88 mid-flight check).
  h ^= h >>> 16; h = Math.imul(h, 0x85ebca6b);
  h ^= h >>> 13; h = Math.imul(h, 0xc2b2ae35);
  h ^= h >>> 16;
  return (h >>> 0) / 4294967295;
};

export const CommentFlythrough: React.FC<{fields: any; durationInFrames?: number}> = ({fields, durationInFrames}) => {
  const frame = useCurrentFrame();
  const {fps, width, height} = useVideoConfig();
  const dur = durationInFrames ?? fps * 10;
  const U = Math.min(width, height);
  const portrait = height > width;
  const cards: string[] = (fields.cards || []).filter(Boolean);
  const seed: string = fields.seed || 'wall';
  const hero: string | undefined = fields.hero || undefined;
  const heroAt: number = fields.cueFrames?.hero ?? Math.round(dur * 0.55);
  // Dense by default (#88 mid-flight check: [13, 4] left one card on screen at a time).
  const [r0, r1] = fields.rate || [4, 2];
  const life: number = fields.life || 60;
  // Stop spawning so the last card has finished fading as the hero lands.
  const stopAt = hero ? Math.max(0, heroAt - Math.round(life * 0.55)) : dur;

  // Spawn schedule: interval eases from r0 to r1 over the run (accelerating stream).
  // Order is a seeded shuffle of the pool, cycled if the run outlasts it.
  const order = cards.map((c, i) => ({c, k: hash(`${seed}:o:${i}`)})).sort((a, b) => a.k - b.k).map((o) => o.c);
  const spawns: {t: number; i: number}[] = [];
  if (order.length) {
    // Pre-warm: the stream is already in flight on the scene's first frame.
    let t = -Math.round(life * 0.7);
    let n = 0;
    while (t < stopAt && n < 400) {
      spawns.push({t, i: n});
      const p = Math.min(1, Math.max(0, t) / Math.max(1, stopAt));
      t += r0 + (r1 - r0) * Easing.inOut(Easing.quad)(p);
      n++;
    }
  }

  // vanishing point a little above centre, on the caption-free band
  const vx = width * 0.5;
  const vy = height * (portrait ? 0.4 : 0.42);
  const cardW = width * (portrait ? 0.56 : 0.3);

  const flying = spawns
    .filter((s) => frame >= s.t && frame < s.t + life)
    .map((s) => {
      const src = order[s.i % order.length];
      const a = (frame - s.t) / life;                       // 0..1 through this card's life
      const z = interpolate(a, [0, 1], [4.2, 0.55]);         // distance to the lens
      const scale = 1 / z;                                   // perspective growth
      const ang = hash(`${seed}:a:${s.i}`) * Math.PI * 2;    // its own ray out of the vanishing point
      const rad = 0.18 + hash(`${seed}:r:${s.i}`) * 0.55;    // how far off-axis that ray sits
      const dx = Math.cos(ang) * rad * width * 0.62 * scale;
      const dy = Math.sin(ang) * rad * height * 0.5 * scale;
      const rot = (hash(`${seed}:t:${s.i}`) - 0.5) * 10;
      const opacity = interpolate(a, [0, 0.08, 0.66, 0.92], [0, 1, 1, 0], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
      return {key: `${s.i}`, src, scale, dx, dy, rot, opacity, z};
    })
    // nearer cards (smaller z) draw on top
    .sort((p, q) => q.z - p.z);

  // hero lands on its cue and holds
  const heroIn = hero ? spring({frame: frame - heroAt, fps, config: {damping: 16, stiffness: 120}}) : 0;
  const heroScale = interpolate(heroIn, [0, 1], [0.55, 1]);
  const heroRot = interpolate(heroIn, [0, 1], [-3, -0.6]);
  const heroMaxW = width * (fields.heroMaxW ?? (portrait ? 0.86 : 0.66));
  const heroMaxH = height * (portrait ? 0.5 : 0.56);
  const heroCard = fields.heroCard !== false;

  return (
    <AbsoluteFill style={{overflow: 'hidden'}}>
      {flying.map((p) => (
        <div key={p.key} style={{
          position: 'absolute', left: vx + p.dx - cardW / 2, top: vy + p.dy,
          width: cardW, transform: `translateY(-50%) scale(${p.scale.toFixed(4)}) rotate(${p.rot.toFixed(2)}deg)`,
          opacity: p.opacity, background: '#ffffff', borderRadius: 6, padding: cardW * 0.025,
          boxShadow: litBoxShadow(U, 1.2),
        }}>
          <Img src={staticFile(p.src)} style={{width: '100%', display: 'block'}} />
        </div>
      ))}
      {hero && frame >= heroAt ? (
        <AbsoluteFill>
          <div style={{
            position: 'absolute', left: vx, top: vy, maxWidth: heroMaxW,
            transform: `translate(-50%, -50%) scale(${heroScale.toFixed(4)}) rotate(${heroRot.toFixed(2)}deg)`,
            opacity: heroIn, background: heroCard ? '#ffffff' : 'transparent', borderRadius: heroCard ? 6 : 0,
            padding: heroCard ? U * 0.022 : 0, boxShadow: heroCard ? litBoxShadow(U, 1.4) : 'none',
          }}>
            {/* explicit width, not maxWidth: an absolutely placed box shrink-wraps to the
                image's natural size, so a cap alone never enlarged a small capture (#88). */}
            <Img src={staticFile(hero)} style={{width: heroMaxW - (heroCard ? U * 0.044 : 0), height: 'auto', maxHeight: heroMaxH, display: 'block', objectFit: 'contain'}} />
          </div>
        </AbsoluteFill>
      ) : null}
    </AbsoluteFill>
  );
};
