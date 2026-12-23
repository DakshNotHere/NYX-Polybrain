"use strict";

/**
 * Seeded math, orthonormal frames, and 3D human brain morphometric sampling.
 *
 * Coordinate convention (right-handed, centered near the diencephalon/midline):
 *   +X = Right hemisphere (lateral)    -X = Left hemisphere (lateral)
 *   +Y = Superior (dorsal / crown)     -Y = Inferior (ventral / base & brainstem)
 *   +Z = Anterior (frontal pole)       -Z = Posterior (occipital pole & cerebellum)
 *
 * Approximate adult human brain ratios (AP : ML : SI = 165 : 140 : 92 mm):
 *   Cerebrum span:  Z in [-1.66, +1.66] (3.32)
 *                   X in [-1.42, +1.42] (2.84), split by longitudinal fissure
 *                   Y in [-0.56, +1.26] (1.82)
 *   Cerebellum:     posterior-inferior fossa, Z ~ [-1.58, -0.92], X ~ [-0.96, +0.96], Y ~ [-0.98, -0.26]
 *   Brainstem:      midbrain -> pons (bulge) -> medulla, descending slightly postero-inferiorly
 *                   from (0, -0.24, -0.14) to (0, -1.78, -0.60)
 */

export const TAU = Math.PI * 2;

export function createRng(seed = 1337) {
  let s = (seed >>> 0) || 1;
  const next = () => {
    s = (s + 0x6d2b79f5) >>> 0;
    let t = Math.imul(s ^ (s >>> 15), 1 | s);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  return {
    next,
    range: (a, b) => a + next() * (b - a),
    int: (a, b) => Math.floor(a + next() * (b - a + 1)),
    gauss: () => (next() + next() + next() - 1.5) / 1.5,
    chance: (p) => next() < p,
    pick: (arr) => arr[Math.floor(next() * arr.length)],
    dir: () => {
      const z = -1 + next() * 2;
      const a = next() * TAU;
      const r = Math.sqrt(Math.max(0, 1 - z * z));
      return new THREE.Vector3(r * Math.cos(a), r * Math.sin(a), z);
    },
  };
}

export function clamp(v, lo, hi) {
  return v < lo ? lo : v > hi ? hi : v;
}

export function lerp(a, b, t) {
  return a + (b - a) * t;
}

export function smoothstep(e0, e1, x) {
  const t = clamp((x - e0) / (e1 - e0), 0, 1);
  return t * t * (3 - 2 * t);
}

/**
 * Preserved from original NYX//CORE ortho() helper.
 */
export function ortho(axis) {
  const ax = axis.clone().normalize();
  const ref = Math.abs(ax.y) < 0.9 ? new THREE.Vector3(0, 1, 0) : new THREE.Vector3(1, 0, 0);
  const e1 = new THREE.Vector3().crossVectors(ax, ref).normalize();
  const e2 = new THREE.Vector3().crossVectors(ax, e1).normalize();
  return [e1, e2];
}

/**
 * Evaluate whether a 3D point lies inside an organic human cerebral hemisphere volume.
 * `side` is -1 (left) or +1 (right). Returns a soft density value (> 0 inside).
 */
export function cerebrumShellValue(p, side) {
  // Asymmetric longitudinal fissure: wider near poles and crown.
  const zN = p.z / 1.66;
  const fissure = 0.085 + 0.055 * smoothstep(0.55, 1.0, Math.abs(zN)) + 0.035 * smoothstep(0.3, 1.2, p.y);
  const absX = p.x * side;
  if (absX < fissure) return -1;

  // Base lateral offset of hemisphere center.
  const hx = (absX - 0.68) / 0.72;
  // Slightly blunt anterior frontal pole, slightly tapered posterior occipital pole.
  const apScale = p.z >= 0 ? 1.63 : 1.68;
  const hz = p.z / apScale;

  // Dorsal dome height peaks near parietal-central zone (z ~ -0.08),
  // curves slightly downward anteriorly and posteriorly.
  const crown = 1.22 - 0.19 * hz * hz - (p.z < 0 ? 0.16 * Math.pow(-hz, 2.2) : 0.06 * Math.pow(hz, 2.4));
  // Ventral floor: orbital frontal base is higher than temporal lobe base, occipital tentorium slopes up.
  let floor = -0.34;
  // Temporal lobe ventral bulge (mid-anterior lateral).
  const tempMask = Math.exp(-Math.pow((p.z - 0.08) / 0.66, 2)) * smoothstep(0.24, 0.95, absX);
  floor -= 0.30 * tempMask;
  // Occipital base lifts cleanly above the cerebellum tentorium.
  const occLift = smoothstep(-0.32, -1.32, p.z);
  floor += 0.36 * occLift;
  // Gentle upward curve under the frontal pole (orbital surface).
  const frontLift = smoothstep(0.65, 1.55, p.z);
  floor += 0.22 * frontLift;

  const yMid = 0.5 * (crown + floor);
  const yHalf = Math.max(0.22, 0.5 * (crown - floor));
  const hy = (p.y - yMid) / yHalf;

  // Slight parietal lateral widening & frontal/occipital narrowing.
  const widthMod = 1.0 + 0.08 * Math.exp(-Math.pow((p.z + 0.12) / 0.75, 2)) - 0.17 * smoothstep(0.55, 1.0, Math.abs(hz));
  const hxAdj = (absX - 0.67 * widthMod) / (0.72 * widthMod);

  // Subtle superquadric rounding for natural cortical contour (not a rigid sphere).
  const d =
    Math.pow(Math.abs(hxAdj), 2.15) +
    Math.pow(Math.abs(hy), 2.25) +
    Math.pow(Math.abs(hz), 2.05);

  // Shallow Sylvian / lateral indentation hinting at temporal separation.
  const sylvian =
    Math.exp(-Math.pow((p.y - (-0.02 + 0.16 * (0.35 - p.z))) / 0.13, 2)) *
    Math.exp(-Math.pow((p.z - 0.25) / 0.62, 2)) *
    smoothstep(0.7, 1.25, absX);

  // Subtle central/occipital gyral modulation so distribution isn't mathematically sterile.
  const ripple =
    0.045 *
    Math.sin(p.z * 5.2 + side * 0.7) *
    Math.cos(p.y * 5.8 - p.x * 3.4);

  return 1.0 - (d + 0.08 * sylvian + ripple);
}

/**
 * Sample organic 3D points strictly inside the cerebrum hemispheres,
 * biased toward outer cortical ribbons (surfaceBias in [0..1]) while staying porous & starry.
 */
export function sampleCerebralPoints(rng, count, { surfaceBias = 0.72, sideFilter = 0 } = {}) {
  const out = [];
  let guard = 0;
  while (out.length < count && guard < count * 40) {
    guard++;
    const side = sideFilter !== 0 ? sideFilter : rng.chance(0.5) ? 1 : -1;
    const p = new THREE.Vector3(
      side * rng.range(0.08, 1.44),
      rng.range(-0.68, 1.28),
      rng.range(-1.72, 1.68)
    );
    const val = cerebrumShellValue(p, side);
    if (val < 0 || val > 0.92) continue;
    // Prefer gentle proximity to outer cortical contour without forming a hard shell.
    const band = Math.exp(-Math.pow((val - 0.10) / 0.16, 2));
    const keepProb = lerp(1.0, 0.18 + 0.82 * band, surfaceBias);
    if (rng.next() > keepProb) continue;
    out.push({ pos: p, side, depth: val, region: "cerebrum" });
  }
  return out;
}

/**
 * Sample organic 3D points inside the bilobed cerebellum (posterior-inferior fossa),
 * including the subtle central vermis groove.
 */
export function sampleCerebellumPoints(rng, count, { surfaceBias = 0.68 } = {}) {
  const out = [];
  let guard = 0;
  while (out.length < count && guard < count * 35) {
    guard++;
    const side = rng.chance(0.5) ? 1 : -1;
    const x = side * rng.range(0.0, 1.02);
    const y = rng.range(-1.02, -0.22);
    const z = rng.range(-1.62, -0.86);
    const vermisPinch = 0.16 * Math.exp(-Math.pow(x / 0.18, 2));
    const lx = (Math.abs(x) - 0.44) / 0.56;
    const ly = (y - (-0.62)) / (0.37 - vermisPinch * 0.5);
    const lz = (z - (-1.22)) / (0.36 - vermisPinch * 0.35);
    const d = Math.pow(Math.abs(lx), 2.1) + Math.pow(Math.abs(ly), 2.1) + Math.pow(Math.abs(lz), 2.0);
    if (d > 1.0) continue;
    const val = 1.0 - d;
    const band = Math.exp(-Math.pow((val - 0.14) / 0.22, 2));
    if (rng.next() > lerp(1.0, 0.24 + 0.76 * band, surfaceBias)) continue;
    out.push({ pos: new THREE.Vector3(x, y, z), side, depth: val, region: "cerebellum" });
  }
  return out;
}

/**
 * Sample organic points along the brainstem: midbrain -> pons bulge -> tapering medulla.
 */
export function sampleBrainstemPoints(rng, count) {
  const out = [];
  for (let i = 0; i < count; i++) {
    const t = rng.next(); // 0 = superior midbrain, 1 = inferior medulla
    const y = lerp(-0.22, -1.24, t);
    // Gentle posterior tilt descending toward spinal axis.
    const zCenter = lerp(-0.18, -0.46, Math.pow(t, 1.05));
    // Distinct anterior pontine bulge around t = 0.34 (shorter & wider stalk).
    const pons = Math.exp(-Math.pow((t - 0.34) / 0.16, 2));
    const radiusX = lerp(0.30, 0.175, t) + 0.115 * pons;
    const radiusZ = lerp(0.26, 0.16, t) + 0.14 * pons;
    const zBulge = 0.08 * pons;
    const ang = rng.range(0, TAU);
    const rad = Math.pow(rng.next(), 0.42);
    const p = new THREE.Vector3(
      Math.cos(ang) * radiusX * rad,
      y,
      zCenter + zBulge + Math.sin(ang) * radiusZ * rad
    );
    out.push({ pos: p, t, region: "brainstem" });
  }
  return out;
}
