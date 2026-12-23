"use strict";

/**
 * Refactored LOW graphics profile components extracted from the original NYX//CORE engine,
 * elevated with GPU ignition wavefronts, subtle crimson-ember-ruby color depth,
 * helical & cortical-flow generators, and restrained volumetric atmosphere sprites.
 *
 * Baseline constants preserved from NYX//CORE:
 *   GFX[0] = ["LOW", 28000, 1.05]   ptSize = 4.8
 */

import { TAU, ortho } from "./math.js";

export const LOW_PROFILE = {
  name: "LOW",
  baseSegments: 28000,
  baseGain: 1.08,
  basePointSize: 4.8,
};

/**
 * Richer NYX crimson palette with warm ember highlights & deep velvet oxblood shadows.
 */
export const CRIMSON_PALETTE = {
  deep: [112, 8, 22],       // uC1: dark velvet wine-crimson
  highlight: [242, 46, 52], // uC2: vivid arterial scarlet
  core: [255, 112, 62],     // uCol: warm molten ember-crimson accent
};

export const PALETTE_PRESETS = {
  crimson: {
    label: "Crimson",
    swatch: "#e82a38",
    gain: 1.02,
    deep: [108, 6, 18],
    highlight: [242, 42, 50],
    core: [255, 122, 58],
    uiAccent: "#f04856",
    uiLine: "rgba(212, 48, 62, 0.28)",
    uiLineHot: "rgba(242, 74, 88, 0.68)",
    tints: {
      user: [255, 212, 196], conversational: [255, 74, 52], coordinator: [255, 128, 52],
      reasoning: [230, 34, 62], reflection: [206, 36, 98], research: [188, 28, 78],
      planning: [242, 68, 42], memory: [178, 24, 64], intentions: [224, 52, 34], scheduler: [212, 38, 28],
    },
  },
  amber: {
    label: "Amber",
    swatch: "#ff9b24",
    gain: 0.90,
    deep: [118, 42, 6],
    highlight: [255, 138, 24],
    core: [255, 218, 96],
    uiAccent: "#ffab28",
    uiLine: "rgba(255, 150, 40, 0.28)",
    uiLineHot: "rgba(255, 184, 72, 0.72)",
    tints: {
      user: [255, 238, 196], conversational: [255, 168, 48], coordinator: [255, 218, 96],
      reasoning: [248, 116, 24], reflection: [232, 90, 38], research: [218, 128, 32],
      planning: [255, 142, 32], memory: [198, 78, 24], intentions: [240, 102, 22], scheduler: [224, 84, 24],
    },
  },
  cyan: {
    label: "Cyan",
    swatch: "#3cd6ff",
    gain: 0.70,
    deep: [6, 38, 78],
    highlight: [36, 192, 244],
    core: [146, 238, 255],
    uiAccent: "#56dcff",
    uiLine: "rgba(56, 188, 230, 0.28)",
    uiLineHot: "rgba(104, 224, 255, 0.72)",
    tints: {
      user: [220, 246, 255], conversational: [62, 212, 255], coordinator: [152, 238, 255],
      reasoning: [38, 164, 255], reflection: [86, 132, 255], research: [52, 198, 214],
      planning: [36, 184, 234], memory: [62, 118, 218], intentions: [42, 174, 206], scheduler: [30, 148, 206],
    },
  },
  violet: {
    label: "Violet",
    swatch: "#b964ff",
    gain: 0.94,
    deep: [58, 14, 98],
    highlight: [192, 86, 255],
    core: [255, 166, 232],
    uiAccent: "#ca7cff",
    uiLine: "rgba(176, 88, 236, 0.28)",
    uiLineHot: "rgba(210, 132, 255, 0.72)",
    tints: {
      user: [246, 222, 255], conversational: [226, 118, 255], coordinator: [255, 176, 236],
      reasoning: [168, 86, 255], reflection: [224, 88, 204], research: [148, 92, 242],
      planning: [204, 98, 246], memory: [138, 62, 214], intentions: [196, 78, 196], scheduler: [168, 66, 228],
    },
  },
  emerald: {
    label: "Emerald",
    swatch: "#32e39a",
    gain: 0.78,
    deep: [6, 60, 44],
    highlight: [36, 214, 140],
    core: [172, 255, 212],
    uiAccent: "#45e8a6",
    uiLine: "rgba(48, 204, 142, 0.28)",
    uiLineHot: "rgba(92, 236, 176, 0.72)",
    tints: {
      user: [222, 255, 238], conversational: [72, 236, 164], coordinator: [176, 255, 214],
      reasoning: [38, 198, 154], reflection: [48, 184, 184], research: [68, 212, 132],
      planning: [92, 222, 128], memory: [32, 162, 132], intentions: [48, 192, 120], scheduler: [34, 176, 114],
    },
  },
  silver: {
    label: "Silver",
    swatch: "#d6deec",
    gain: 0.68,
    deep: [38, 44, 56],
    highlight: [184, 198, 222],
    core: [255, 252, 246],
    uiAccent: "#dce4f0",
    uiLine: "rgba(182, 194, 214, 0.26)",
    uiLineHot: "rgba(228, 236, 248, 0.68)",
    tints: {
      user: [255, 255, 255], conversational: [218, 226, 240], coordinator: [255, 250, 240],
      reasoning: [180, 196, 220], reflection: [204, 198, 218], research: [168, 186, 208],
      planning: [196, 204, 220], memory: [160, 172, 192], intentions: [188, 196, 208], scheduler: [174, 184, 198],
    },
  },
};

/* ---------- CUSTOM GLSL SHADERS (LOW engine + GPU ignition wave) ---------- */

export const NYX_VERTEX_SHADER = /* glsl */ `
attribute vec3 aCenter, aDir, aAxis;
attribute float aSpeed, aEnd, aLen, aSeed, aBr;
uniform float uT, uTime, uEn, uPulse, uSize, uPt, uGain, uDim;
uniform float uDepthNear, uDepthFar;
uniform vec3 uWaveOrigin;
uniform float uWaveRadius, uWaveWidth, uWaveAmp;
varying float vB, vD, vS, vWave;

vec3 rot(vec3 v, vec3 k, float a) {
  float c = cos(a), s = sin(a);
  return v * c + cross(k, v) * s + k * dot(k, v) * (1. - c);
}

void main() {
  float a = aSpeed * uT;
  vec3 rel = position - aCenter;
  vec3 p = rot(rel, aAxis, a);
  vec3 d = rot(aDir, aAxis, a);
  float r0 = length(rel);
  float breath = 1. + uPulse * .055 + .022 * uEn * sin(uTime * 2.2 + aSeed * 6.28318);
  p = aCenter + p * breath;
  p += d * aLen * aEnd * (1. + uEn * .58 + uPulse * .36);

  vec4 worldPos = modelMatrix * vec4(p, 1.);
  float wd = length(worldPos.xyz - uWaveOrigin) - uWaveRadius;
  float wave = exp(-(wd * wd) / max(0.01, uWaveWidth * uWaveWidth)) * uWaveAmp;
  worldPos.xyz += normalize(worldPos.xyz - uWaveOrigin + vec3(0.0001)) * wave * 0.022;

  vec4 mv = viewMatrix * worldPos;
  gl_Position = projectionMatrix * mv;

  float fl = .68 + .32 * sin(uTime * (1.8 + aSeed * 6.5) + aSeed * 60.);
  float coreProtect = r0 < .16 ? 0.90 : smoothstep(.14, .45, r0) * .72 + .28;
  vB = aBr * fl * (0.30 + uEn * .66 + uPulse * .78 + wave * 1.15) * uGain * coreProtect * uDim;
  vS = aSeed;
  vWave = wave;

  vD = .14 + .86 * smoothstep(uDepthFar, uDepthNear, mv.z);
  float dist = max(0.8, -mv.z);
  gl_PointSize = uSize * (.54 + aBr * .66 + wave * .45) * clamp(5.2 / dist, .45, 2.5);
}
`;

export const NYX_FRAGMENT_SHADER = /* glsl */ `
precision mediump float;
uniform vec3 uCol, uC1, uC2, uTint;
uniform float uPt;
varying float vB, vD, vS, vWave;

void main() {
  float m = 1.;
  if (uPt > .5) {
    float r = length(gl_PointCoord - .5) * 2.;
    if (r > 1.) discard;
    m = exp(-r * r * 8.0) * 1.0 + exp(-r * r * 2.4) * .22;
  }
  vec3 deepCol = mix(uC1, uTint, 0.35);
  vec3 midCol = mix(uC2, uTint, 0.25);
  vec3 b = mix(deepCol, midCol, clamp(vB * .78 + vS * .24, 0., 1.));
  vec3 ember = mix(b, uCol, clamp((vB - 0.72) * 0.45 + vWave * 0.60, 0., 0.85));
  vec3 hot = mix(ember, vec3(1., .96, .91), clamp((vB - 1.24) * .42 + vWave * 0.32, 0., 1.));
  gl_FragColor = vec4(hot * vB * vD * m, 1.);
}
`;

export const STAR_VERTEX_SHADER = /* glsl */ `
attribute float aSize, aBr, aSeed, aHero;
uniform float uTime, uEn, uPulse, uGain, uDim, uDepthNear, uDepthFar, uBaseSize;
uniform float uWaveResponse, uWaveMotion;
uniform vec3 uWaveOrigin;
uniform float uWaveRadius, uWaveWidth, uWaveAmp;
varying float vB, vD, vS, vHero, vWave;

void main() {
  float drift = 0.011 * sin(uTime * (0.45 + aSeed * 0.85) + aSeed * 31.4);
  vec3 p = position * (1. + drift + uPulse * .026);
  vec4 worldPos = modelMatrix * vec4(p, 1.);

  float wd = length(worldPos.xyz - uWaveOrigin) - uWaveRadius;
  float rawWave = exp(-(wd * wd) / max(0.01, uWaveWidth * uWaveWidth)) * uWaveAmp;
  // Gentle physical pulse ripple without forcing brightness flare when uWaveResponse = 0.
  worldPos.xyz += normalize(worldPos.xyz - uWaveOrigin + vec3(0.0001)) * rawWave * uWaveMotion;
  float wave = rawWave * uWaveResponse;

  vec4 mv = viewMatrix * worldPos;
  gl_Position = projectionMatrix * mv;

  float tw = .72 + .28 * sin(uTime * (1.4 + aSeed * 5.2) + aSeed * 77.0);
  vB = aBr * tw * (0.48 + uEn * .86 + uPulse * 1.05 + wave * 1.45) * uGain * uDim;
  vD = .14 + .86 * smoothstep(uDepthFar, uDepthNear, mv.z);
  vS = aSeed;
  vHero = aHero;
  vWave = wave;
  float dist = max(0.8, -mv.z);
  gl_PointSize = uBaseSize * aSize * (1. + wave * .55 + rawWave * uWaveMotion * 2.0) * clamp(6.2 / dist, .45, 4.2);
}
`;

export const STAR_FRAGMENT_SHADER = /* glsl */ `
precision mediump float;
uniform vec3 uCol, uC1, uC2, uTint;
uniform float uWhiteMix;
varying float vB, vD, vS, vHero, vWave;

void main() {
  vec2 uv = gl_PointCoord - .5;
  float r = length(uv) * 2.;
  if (r > 1.) discard;
  float core = exp(-r * r * 14.0);
  float halo = exp(-r * r * 2.8) * .32;
  float spikeAmp = vHero > .5 ? 0.56 : clamp(vWave * 0.40, 0., 0.35);
  float spike = (exp(-abs(uv.y) * 26.) * exp(-abs(uv.x) * 4.2)
               + exp(-abs(uv.x) * 26.) * exp(-abs(uv.y) * 4.2)) * spikeAmp;
  float m = core * 1.08 + halo + spike;

  vec3 base = mix(mix(uC1, uTint, 0.35), mix(uC2, uTint, 0.22), clamp(vB * .76 + vS * .28, 0., 1.));
  vec3 warm = mix(base, uCol, clamp(vS * 0.20 + vWave * 0.48, 0., 0.62));
  float whiteFactor = clamp((vB - .86) * .50 + core * vHero * .42 + vWave * .30, 0., 1.) * uWhiteMix;
  vec3 starCol = mix(warm, vec3(1., .97, .94), whiteFactor);
  gl_FragColor = vec4(starCol * vB * vD * m, 1.);
}
`;

export const PATH_VERTEX_SHADER = /* glsl */ `
attribute float aT;
uniform float uTime, uPulsePos, uPulseWidth, uPulseAmp, uDepthNear, uDepthFar, uFlowSpeed, uPhase;
varying float vT, vP, vD, vFlow;

void main() {
  vec4 mv = modelViewMatrix * vec4(position, 1.);
  gl_Position = projectionMatrix * mv;
  vT = aT;
  float dist = abs(aT - uPulsePos);
  vP = exp(-(dist * dist) / max(0.0001, uPulseWidth * uPulseWidth)) * uPulseAmp;
  vFlow = 0.5 + 0.5 * sin((aT * 18.0 - uTime * uFlowSpeed) + uPhase);
  vD = .16 + .84 * smoothstep(uDepthFar, uDepthNear, mv.z);
}
`;

export const PATH_FRAGMENT_SHADER = /* glsl */ `
precision mediump float;
uniform vec3 uC1, uC2, uCol;
uniform float uBaseAlpha, uDim, uReveal, uActivity;
varying float vT, vP, vD, vFlow;

void main() {
  float ends = smoothstep(0.0, 0.08, vT) * smoothstep(1.0, 0.92, vT);
  float shimmer = uActivity * (0.18 + 0.34 * vFlow * vFlow);
  float base = (uBaseAlpha * (0.45 + 0.55 * ends) + shimmer * ends) * uReveal;
  float total = (base + vP) * vD * uDim;
  if (total < 0.003) discard;
  vec3 col = mix(uC1, uC2, clamp(base * 2.2 + vP * 0.72, 0., 1.));
  col = mix(col, uCol, clamp(vP * 0.55 + uActivity * vFlow * 0.25, 0., 0.85));
  col = mix(col, vec3(1., .96, .92), clamp((vP - 0.52) * 0.85, 0., 1.));
  gl_FragColor = vec4(col * total, 1.);
}
`;

export const FLOW_VERTEX_SHADER = /* glsl */ `
attribute float aT, aSeed;
uniform float uTime, uDepthNear, uDepthFar, uEn;
uniform vec3 uWaveOrigin;
uniform float uWaveRadius, uWaveWidth, uWaveAmp, uWaveResponse, uWaveMotion;
varying float vT, vD, vGlow;

void main() {
  vec4 worldPos = modelMatrix * vec4(position, 1.);
  float wd = length(worldPos.xyz - uWaveOrigin) - uWaveRadius;
  float rawWave = exp(-(wd * wd) / max(0.01, uWaveWidth * uWaveWidth)) * uWaveAmp;
  worldPos.xyz += normalize(worldPos.xyz - uWaveOrigin + vec3(0.0001)) * rawWave * uWaveMotion;
  float wave = rawWave * uWaveResponse;
  vec4 mv = viewMatrix * worldPos;
  gl_Position = projectionMatrix * mv;
  vT = aT;
  vD = .14 + .86 * smoothstep(uDepthFar, uDepthNear, mv.z);
  float pulse = pow(0.5 + 0.5 * sin(aT * 10.0 - uTime * (0.85 + aSeed * 1.1) + aSeed * 18.0), 4.0);
  vGlow = 0.24 + 0.34 * uEn + pulse * 0.48 + wave * 1.4;
}
`;

export const FLOW_FRAGMENT_SHADER = /* glsl */ `
precision mediump float;
uniform vec3 uC1, uC2, uCol;
uniform float uAlpha, uDim;
varying float vT, vD, vGlow;

void main() {
  float ends = smoothstep(0.0, 0.14, vT) * smoothstep(1.0, 0.86, vT);
  float a = uAlpha * ends * vGlow * vD * uDim;
  if (a < 0.002) discard;
  vec3 col = mix(uC1, uC2, clamp(vGlow * 0.55, 0., 1.));
  col = mix(col, uCol, clamp((vGlow - 0.85) * 0.65, 0., 0.75));
  gl_FragColor = vec4(col * a, 1.);
}
`;

export const SIGNAL_VERTEX_SHADER = /* glsl */ `
attribute float aSize, aLife, aHot;
varying float vLife, vHot;

void main() {
  vec4 mv = modelViewMatrix * vec4(position, 1.);
  gl_Position = projectionMatrix * mv;
  vLife = aLife;
  vHot = aHot;
  float dist = max(0.8, -mv.z);
  gl_PointSize = aSize * clamp(6.4 / dist, 0.6, 4.6);
}
`;

export const SIGNAL_FRAGMENT_SHADER = /* glsl */ `
precision mediump float;
uniform vec3 uC2, uCol;
varying float vLife, vHot;

void main() {
  float r = length(gl_PointCoord - .5) * 2.;
  if (r > 1.) discard;
  float m = exp(-r * r * 11.0) * 1.2 + exp(-r * r * 2.5) * .38;
  vec3 trail = mix(uC2, uCol, 0.45);
  vec3 col = mix(trail, vec3(1., .97, .92), clamp(vHot, 0., 1.));
  gl_FragColor = vec4(col * m * vLife, 1.);
}
`;

export const NEBULA_VERTEX_SHADER = /* glsl */ `
attribute float aSize, aAlpha, aSeed;
uniform float uTime, uEn, uDepthNear, uDepthFar;
varying float vAlpha, vD, vSeed;

void main() {
  vec3 p = position + vec3(
    sin(uTime * 0.18 + aSeed * 19.0),
    cos(uTime * 0.15 + aSeed * 27.0),
    sin(uTime * 0.13 + aSeed * 11.0)
  ) * 0.04;
  vec4 mv = modelViewMatrix * vec4(p, 1.);
  gl_Position = projectionMatrix * mv;
  vAlpha = aAlpha * (0.65 + 0.55 * uEn);
  vD = .20 + .80 * smoothstep(uDepthFar, uDepthNear, mv.z);
  vSeed = aSeed;
  gl_PointSize = aSize * clamp(6.0 / max(1.2, -mv.z), 0.7, 2.4);
}
`;

export const NEBULA_FRAGMENT_SHADER = /* glsl */ `
precision mediump float;
uniform vec3 uC1, uC2;
varying float vAlpha, vD, vSeed;

void main() {
  float r = length(gl_PointCoord - .5) * 2.;
  if (r > 1.) discard;
  float fall = exp(-r * r * 2.4) * (1.0 - r * r);
  vec3 col = mix(uC1, uC2, vSeed * 0.35);
  gl_FragColor = vec4(col * fall * vAlpha * vD, 1.);
}
`;

/* ---------- GEOMETRY ACCUMULATOR ---------- */

export function createSegmentBuffer(maxSegments) {
  const Vn = maxSegments * 2;
  const P = new Float32Array(Vn * 3);
  const C = new Float32Array(Vn * 3);
  const D = new Float32Array(Vn * 3);
  const A = new Float32Array(Vn * 3);
  const SP = new Float32Array(Vn);
  const E = new Float32Array(Vn);
  const L = new Float32Array(Vn);
  const SD = new Float32Array(Vn);
  const B = new Float32Array(Vn);
  const ptIdx = [];
  let i = 0;

  const put = (p, d, ax, spd, len, sd, br, forcePt = false, center = null) => {
    if (i + 1 >= Vn) return;
    if (forcePt || br >= 0.94) ptIdx.push(i);
    const cx = center ? center.x : 0;
    const cy = center ? center.y : 0;
    const cz = center ? center.z : 0;
    for (let e = 0; e < 2; e++, i++) {
      const k = i * 3;
      P[k] = p.x; P[k + 1] = p.y; P[k + 2] = p.z;
      C[k] = cx; C[k + 1] = cy; C[k + 2] = cz;
      D[k] = d.x; D[k + 1] = d.y; D[k + 2] = d.z;
      A[k] = ax.x; A[k + 1] = ax.y; A[k + 2] = ax.z;
      SP[i] = spd;
      E[i] = e ? 1 : -1;
      L[i] = len;
      SD[i] = sd;
      B[i] = br;
    }
  };

  const finalize = (lineMat, ptMat) => {
    const usedVn = i;
    const gLine = new THREE.BufferGeometry();
    gLine.setAttribute("position", new THREE.BufferAttribute(P.subarray(0, usedVn * 3), 3));
    gLine.setAttribute("aCenter", new THREE.BufferAttribute(C.subarray(0, usedVn * 3), 3));
    gLine.setAttribute("aDir", new THREE.BufferAttribute(D.subarray(0, usedVn * 3), 3));
    gLine.setAttribute("aAxis", new THREE.BufferAttribute(A.subarray(0, usedVn * 3), 3));
    gLine.setAttribute("aSpeed", new THREE.BufferAttribute(SP.subarray(0, usedVn), 1));
    gLine.setAttribute("aEnd", new THREE.BufferAttribute(E.subarray(0, usedVn), 1));
    gLine.setAttribute("aLen", new THREE.BufferAttribute(L.subarray(0, usedVn), 1));
    gLine.setAttribute("aSeed", new THREE.BufferAttribute(SD.subarray(0, usedVn), 1));
    gLine.setAttribute("aBr", new THREE.BufferAttribute(B.subarray(0, usedVn), 1));

    const Pn = ptIdx.length;
    const pP = new Float32Array(Pn * 3);
    const pC = new Float32Array(Pn * 3);
    const pD = new Float32Array(Pn * 3);
    const pA = new Float32Array(Pn * 3);
    const pSP = new Float32Array(Pn);
    const pE = new Float32Array(Pn);
    const pL = new Float32Array(Pn);
    const pSD = new Float32Array(Pn);
    const pB = new Float32Array(Pn);

    for (let k = 0; k < Pn; k++) {
      const idx = ptIdx[k];
      pP.set(P.subarray(idx * 3, idx * 3 + 3), k * 3);
      pC.set(C.subarray(idx * 3, idx * 3 + 3), k * 3);
      pD.set(D.subarray(idx * 3, idx * 3 + 3), k * 3);
      pA.set(A.subarray(idx * 3, idx * 3 + 3), k * 3);
      pSP[k] = SP[idx];
      pE[k] = 0;
      pL[k] = 0;
      pSD[k] = SD[idx];
      pB[k] = B[idx];
    }
    const gPt = new THREE.BufferGeometry();
    gPt.setAttribute("position", new THREE.BufferAttribute(pP, 3));
    gPt.setAttribute("aCenter", new THREE.BufferAttribute(pC, 3));
    gPt.setAttribute("aDir", new THREE.BufferAttribute(pD, 3));
    gPt.setAttribute("aAxis", new THREE.BufferAttribute(pA, 3));
    gPt.setAttribute("aSpeed", new THREE.BufferAttribute(pSP, 1));
    gPt.setAttribute("aEnd", new THREE.BufferAttribute(pE, 1));
    gPt.setAttribute("aLen", new THREE.BufferAttribute(pL, 1));
    gPt.setAttribute("aSeed", new THREE.BufferAttribute(pSD, 1));
    gPt.setAttribute("aBr", new THREE.BufferAttribute(pB, 1));

    const lines = new THREE.LineSegments(gLine, lineMat);
    const points = new THREE.Points(gPt, ptMat);
    lines.frustumCulled = false;
    points.frustumCulled = false;
    return { lines, points, segments: usedVn >> 1, vertices: Pn };
  };

  return { put, finalize, count: () => i >> 1 };
}

export function emitEdge(put, A, B, steps, ax, spd, br, ptEvery = 0, fillRatio = 0.46, center = null) {
  const sub = new THREE.Vector3().subVectors(B, A);
  const fullLen = sub.length();
  if (fullLen < 1e-5 || steps < 1) return;
  const dir = sub.multiplyScalar(1 / fullLen);
  const segLen = (fullLen / steps) * fillRatio;
  for (let s = 0; s < steps; s++) {
    const f = (s + 0.5) / steps;
    const p = new THREE.Vector3().lerpVectors(A, B, f);
    const forcePt = ptEvery > 0 && (s % ptEvery === 0 || s === steps - 1);
    put(p, dir, ax, spd, segLen, f, br, forcePt, center);
  }
}

const PHI = (1 + Math.sqrt(5)) / 2;
const IP = 1 / PHI;

const DODEC_VERTS = [
  [1, 1, 1], [1, 1, -1], [1, -1, 1], [1, -1, -1],
  [-1, 1, 1], [-1, 1, -1], [-1, -1, 1], [-1, -1, -1],
  [0, IP, PHI], [0, IP, -PHI], [0, -IP, PHI], [0, -IP, -PHI],
  [IP, PHI, 0], [IP, -PHI, 0], [-IP, PHI, 0], [-IP, -PHI, 0],
  [PHI, 0, IP], [PHI, 0, -IP], [-PHI, 0, IP], [-PHI, 0, -IP],
].map((v) => new THREE.Vector3(v[0], v[1], v[2]).normalize());

const DODEC_EDGE_LEN = 2 / PHI / Math.sqrt(3);
const DODEC_EDGES = [];
for (let a = 0; a < DODEC_VERTS.length; a++) {
  for (let b = a + 1; b < DODEC_VERTS.length; b++) {
    if (Math.abs(DODEC_VERTS[a].distanceTo(DODEC_VERTS[b]) - DODEC_EDGE_LEN) < 0.05) {
      DODEC_EDGES.push([a, b]);
    }
  }
}

const DODEC_FACES = [
  [0, 1, PHI], [0, 1, -PHI], [0, -1, PHI], [0, -1, -PHI],
  [1, PHI, 0], [1, -PHI, 0], [-1, PHI, 0], [-1, -PHI, 0],
  [PHI, 0, 1], [PHI, 0, -1], [-PHI, 0, 1], [-PHI, 0, -1],
].map((v) => new THREE.Vector3(v[0], v[1], v[2]).normalize());

export function emitPentagonCore(put, rng, opts = {}) {
  const {
    center = new THREE.Vector3(),
    rOuter = 0.29,
    rInner = 0.17,
    includeOuter = true,
    includeInner = true,
    includeSpokes = true,
    includeFaceInlays = true,
    includeEquatorial = true,
    skipEdgeProb = 0,
    skipFaceProb = 0,
    outerSteps = 10,
    innerSteps = 7,
    spokeSteps = 5,
    inlaySteps = 4,
    eqSteps = 10,
    speedScale = 1.0,
    brScale = 1.0,
    axOuter = new THREE.Vector3(0.28, 0.92, 0.24).normalize(),
    axInner = new THREE.Vector3(-0.65, 0.45, 0.61).normalize(),
  } = opts;

  const spdOuter = 0.34 * speedScale;
  const spdInner = -0.54 * speedScale;
  const shift = (v, s) => v.clone().multiplyScalar(s).add(center);

  DODEC_EDGES.forEach(([i, j]) => {
    if (skipEdgeProb > 0 && rng.chance(skipEdgeProb)) return;
    if (includeOuter) {
      emitEdge(put, shift(DODEC_VERTS[i], rOuter), shift(DODEC_VERTS[j], rOuter), outerSteps, axOuter, spdOuter, 1.38 * brScale, 3, 0.46, center);
    }
    if (includeInner && (skipEdgeProb === 0 || rng.chance(0.82))) {
      emitEdge(put, shift(DODEC_VERTS[i], rInner), shift(DODEC_VERTS[j], rInner), innerSteps, axInner, spdInner, 1.24 * brScale, 3, 0.46, center);
    }
  });

  if (includeSpokes) {
    DODEC_VERTS.forEach((v) => {
      if (skipEdgeProb > 0 && rng.chance(skipEdgeProb * 0.85)) return;
      emitEdge(put, shift(v, rInner * 0.55), shift(v, rOuter * 1.08), spokeSteps, axOuter, spdOuter, 1.32 * brScale, 2, 0.46, center);
    });
  }

  if (includeFaceInlays) {
    DODEC_FACES.forEach((fn) => {
      if (skipFaceProb > 0 && rng.chance(skipFaceProb)) return;
      const fv = DODEC_VERTS.filter((v) => v.dot(fn) > 0.7).map((v) => v.clone());
      if (fv.length === 5) {
        const [e1, e2] = ortho(fn);
        fv.sort((a, b) => Math.atan2(a.dot(e2), a.dot(e1)) - Math.atan2(b.dot(e2), b.dot(e1)));
        const fc = new THREE.Vector3();
        fv.forEach((v) => fc.add(v));
        fc.multiplyScalar(1 / 5);
        [0.68, 0.38].forEach((scale, si) => {
          for (let k = 0; k < 5; k++) {
            const pA = new THREE.Vector3().lerpVectors(fc, fv[k], scale).multiplyScalar(rOuter).add(center);
            const pB = new THREE.Vector3().lerpVectors(fc, fv[(k + 1) % 5], scale).multiplyScalar(rOuter).add(center);
            emitEdge(put, pA, pB, inlaySteps, axOuter, spdOuter, (si === 0 ? 1.15 : 1.02) * brScale, 3, 0.46, center);
            if (si === 1 && rng.chance(0.65)) {
              emitEdge(put, shift(fc, rOuter * 0.92), pA, 3, axOuter, spdOuter, 0.95 * brScale, 0, 0.46, center);
            }
          }
        });
      }
    });
  }

  if (includeEquatorial) {
    const eqAx = new THREE.Vector3(-0.2, 0.85, -0.48).normalize();
    const [p1, p2] = ortho(eqAx);
    for (let ring = 0; ring < 2; ring++) {
      const rr = rOuter * (1.16 + ring * 0.12);
      const spd = (ring === 0 ? -0.42 : 0.36) * speedScale;
      const pts = [];
      for (let k = 0; k < 5; k++) {
        const ang = (k / 5) * TAU + ring * 0.628;
        pts.push(p1.clone().multiplyScalar(Math.cos(ang) * rr).addScaledVector(p2, Math.sin(ang) * rr).add(center));
      }
      for (let k = 0; k < 5; k++) {
        if (skipEdgeProb > 0 && rng.chance(skipEdgeProb * 0.6)) continue;
        emitEdge(put, pts[k], pts[(k + 1) % 5], eqSteps, eqAx, spd, 1.24 * brScale, 4, 0.46, center);
      }
    }
  }
}

export function emitShellSegments(put, rng, opts = {}) {
  const {
    center = new THREE.Vector3(),
    radii = [0.22, 0.30, 0.38],
    scale = new THREE.Vector3(1, 1, 1),
    count = 320,
    speedScale = 1.0,
    brScale = 1.0,
    scatterProb = 0.16,
    ptChance = 0.09,
  } = opts;

  const shAx = radii.map(() => [rng.dir(), rng.dir(), rng.dir()]);
  const shSp = radii.map((r, i) => (i % 2 ? -1 : 1) * rng.range(0.08, 0.28) * speedScale / (0.55 + r));

  for (let k = 0; k < count; k++) {
    let si = -1;
    let r;
    if (rng.chance(scatterProb)) {
      r = rng.range(radii[0] * 0.9, radii[radii.length - 1] * 1.12);
    } else {
      si = Math.floor(rng.next() * radii.length);
      r = radii[si] + rng.gauss() * 0.016;
    }
    const u = rng.dir();
    const ax = si < 0 ? rng.dir() : shAx[si][k % 3];
    const s = si < 0 ? rng.range(-0.28, 0.28) * speedScale : shSp[si];
    const t = new THREE.Vector3().crossVectors(ax, u).normalize();
    const m = rng.next();
    const d = m < 0.54 ? t : m < 0.82 ? new THREE.Vector3().crossVectors(u, t).normalize() : u.clone();
    const len = rng.chance(0.05) ? rng.range(0.025, 0.068) : 0.004 + Math.pow(rng.next(), 2.4) * 0.028;
    const p = new THREE.Vector3(
      u.x * r * scale.x + center.x,
      u.y * r * scale.y + center.y,
      u.z * r * scale.z + center.z
    );
    const br = (Math.pow(rng.next(), 1.8) * 0.82 + 0.16) * brScale;
    put(p, d, ax, s, len, rng.next(), br, rng.chance(ptChance), center);
  }
}

export function emitGimbals(put, rng, opts = {}) {
  const {
    center = new THREE.Vector3(),
    count = 3,
    rMin = 0.22,
    rMax = 0.44,
    segs = 64,
    tracks = 2,
    trackGap = 0.012,
    tickEvery = 2,
    arcSpan = TAU,
    arcOffset = 0,
    axis = null,
    axisJitter = 0,
    speedScale = 1.0,
    brScale = 1.0,
    gapProb = 0.42,
    ellipticity = 1.0,
  } = opts;

  for (let g = 0; g < count; g++) {
    let ax = axis ? axis.clone().normalize() : rng.dir();
    if (axis && axisJitter > 0) ax.addScaledVector(rng.dir(), axisJitter).normalize();
    const [e1, e2] = ortho(ax);
    const r = count > 1 ? THREE.MathUtils.lerp(rMin, rMax, g / (count - 1)) : (rMin + rMax) * 0.5;
    const spd = (g % 2 ? -1 : 1) * rng.range(0.10, 0.36) * speedScale;
    const gapPattern = rng.int(3, 8);
    const startAngle = arcOffset + (axis ? rng.range(-0.25, 0.25) : rng.range(0, TAU));
    for (let j = 0; j < segs; j++) {
      if (j % gapPattern === 0 && rng.chance(gapProb)) continue;
      const f = j / segs;
      const th = startAngle + f * arcSpan;
      const c = Math.cos(th);
      const sn = Math.sin(th);
      const radDir = e1.clone().multiplyScalar(c * ellipticity).addScaledVector(e2, sn);
      const tanDir = e1.clone().multiplyScalar(-sn * ellipticity).addScaledVector(e2, c).normalize();
      const arcLen = ((arcSpan * r) / segs) * 0.48;
      const seed = (g * 0.17 + f) % 1;
      for (let tr = 0; tr < tracks; tr++) {
        const rr = r + tr * trackGap;
        const p = radDir.clone().multiplyScalar(rr).add(center);
        put(p, tanDir, ax, spd, arcLen, seed, 0.94 * brScale, tr === 0 && j % 7 === 0, center);
      }
      if (tickEvery > 0 && j % tickEvery === 0) {
        const tickH = j % (tickEvery * 4) === 0 ? 0.028 : 0.012;
        const p = radDir.clone().multiplyScalar(r + trackGap * 0.5).add(center);
        put(p, radDir.clone().normalize(), ax, spd, tickH, seed, 1.06 * brScale, j % (tickEvery * 4) === 0, center);
      }
    }
  }
}

export function emitCombs(put, rng, opts = {}) {
  const {
    center = new THREE.Vector3(),
    count = 3,
    rBaseMin = 0.26,
    rBaseMax = 0.42,
    rSpanMin = 0.06,
    rSpanMax = 0.14,
    aSpanMin = 0.35,
    aSpanMax = 1.05,
    axis = null,
    axisJitter = 0,
    stepsMin = 12,
    stepsMax = 22,
    railsMin = 2,
    railsMax = 4,
    speedScale = 1.0,
    brScale = 1.0,
  } = opts;

  for (let c = 0; c < count; c++) {
    let ax = axis ? axis.clone().normalize() : rng.dir();
    if (axis && axisJitter > 0) ax.addScaledVector(rng.dir(), axisJitter).normalize();
    const [e1, e2] = ortho(ax);
    const rBase = rng.range(rBaseMin, rBaseMax);
    const rSpan = rng.range(rSpanMin, rSpanMax);
    const th0 = rng.range(0, TAU);
    const aSpan = rng.range(aSpanMin, aSpanMax);
    const spd = rng.range(-0.26, 0.26) * speedScale;
    const steps = rng.int(stepsMin, stepsMax);
    const rails = rng.int(railsMin, railsMax);

    for (let s = 0; s <= steps; s++) {
      const f = s / steps;
      const th = th0 + f * aSpan;
      const cs = Math.cos(th);
      const sn = Math.sin(th);
      const radDir = e1.clone().multiplyScalar(cs).addScaledVector(e2, sn);
      const tanDir = e1.clone().multiplyScalar(-sn).addScaledVector(e2, cs);
      const profile = Math.sin(f * Math.PI) * (0.7 + 0.3 * Math.sin(s * 1.7));
      const h = rSpan * Math.max(0.22, profile);
      if (s % 2 === 0 || s === 0 || s === steps) {
        put(radDir.clone().multiplyScalar(rBase + h * 0.5).add(center), radDir, ax, spd, h * 0.5, (c * 0.1 + f) % 1, 1.04 * brScale, s % 4 === 0, center);
      }
      if (s < steps) {
        const stepArc = ((aSpan * rBase) / steps) * 0.52;
        for (let rl = 0; rl < rails; rl++) {
          if (rng.chance(0.22)) continue;
          const rr = rBase + (rl / Math.max(1, rails - 1)) * h;
          put(radDir.clone().multiplyScalar(rr).add(center), tanDir, ax, spd, stepArc, (c * 0.17 + f) % 1, 0.90 * brScale, rl === rails - 1 && s % 3 === 0, center);
        }
      }
    }
  }
}

export function emitRibbons(put, rng, opts = {}) {
  const {
    center = new THREE.Vector3(),
    count = 3,
    rMin = 0.24,
    rMax = 0.54,
    wires = 3,
    wireGap = 0.007,
    segs = 48,
    spanMin = 1.1,
    spanMax = 3.2,
    axis = null,
    axisJitter = 0,
    speedScale = 1.0,
    brScale = 1.0,
    scale = new THREE.Vector3(1, 1, 1),
  } = opts;

  for (let a = 0; a < count; a++) {
    let ax = axis ? axis.clone().normalize() : rng.dir();
    if (axis && axisJitter > 0) ax.addScaledVector(rng.dir(), axisJitter).normalize();
    const [e1, e2] = ortho(ax);
    const r = rng.range(rMin, rMax);
    const st = rng.range(0, TAU);
    const span = rng.range(spanMin, spanMax);
    const spd = rng.range(-0.32, 0.32) * speedScale;
    for (let w = 0; w < wires; w++) {
      for (let j = 0; j < segs; j++) {
        const th = st + (span * j) / segs;
        const c = Math.cos(th);
        const sn = Math.sin(th);
        const rad = e1.clone().multiplyScalar(c).addScaledVector(e2, sn);
        const tan = e1.clone().multiplyScalar(-sn).addScaledVector(e2, c);
        const p = rad.clone().multiplyScalar(r + w * wireGap);
        p.multiply(scale).add(center);
        put(p, tan, ax, spd, ((span * r) / segs) * 0.54, (a * 0.1 + j * 0.015) % 1, 1.02 * brScale, w === 1 && j % 7 === 0, center);
      }
    }
  }
}

export function emitHelix(put, rng, opts = {}) {
  const {
    yTop = 0.42,
    yBot = -0.44,
    strands = 2,
    turns = 2.6,
    steps = 48,
    brScale = 0.94,
    speedScale = 0.35,
  } = opts;
  const stemAxis = new THREE.Vector3(0, 0.96, 0.28).normalize();
  const center = new THREE.Vector3(0, (yTop + yBot) * 0.5, 0);
  for (let s = 0; s < strands; s++) {
    const phase = (s / strands) * TAU;
    for (let k = 0; k < steps; k++) {
      const f = k / (steps - 1);
      const y = THREE.MathUtils.lerp(yTop, yBot, f);
      const pons = Math.exp(-Math.pow((f - 0.32) / 0.18, 2));
      const zC = THREE.MathUtils.lerp(0.14, -0.10, f) + 0.07 * pons;
      const r = THREE.MathUtils.lerp(0.26, 0.16, f) + 0.095 * pons;
      const ang = f * turns * TAU + phase;
      const p = new THREE.Vector3(Math.cos(ang) * r, y, zC + Math.sin(ang) * r);
      const tan = new THREE.Vector3(-Math.sin(ang) * r, -0.08, Math.cos(ang) * r).normalize();
      put(p, tan, stemAxis, (s % 2 ? -1 : 1) * speedScale, 0.032, f, brScale * (0.72 + 0.35 * pons), k % 4 === 0, center);
    }
  }
}

/* ---------- MATERIAL FACTORIES ---------- */

export function createNyxMaterials(sharedUniforms, {
  ptSize = LOW_PROFILE.basePointSize,
  depthNear = -2.0,
  depthFar = -11.5,
  tint = [228, 30, 42],
} = {}) {
  const local = {
    uEn: { value: 0.20 },
    uPulse: { value: 0.0 },
    uDim: { value: 1.0 },
    uDepthNear: { value: depthNear },
    uDepthFar: { value: depthFar },
    uTint: { value: new THREE.Vector3(tint[0] / 255, tint[1] / 255, tint[2] / 255) },
  };
  const make = (pt, size) =>
    new THREE.ShaderMaterial({
      uniforms: { ...sharedUniforms, ...local, uSize: { value: size }, uPt: { value: pt } },
      vertexShader: NYX_VERTEX_SHADER,
      fragmentShader: NYX_FRAGMENT_SHADER,
      transparent: true,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      depthTest: false,
    });
  return {
    uniforms: local,
    lineMat: make(0, 1),
    ptMat: make(1, ptSize),
  };
}

export function createStarMaterial(sharedUniforms, localUniforms, baseSize = 5.6, {
  whiteMix = 1.0,
  waveResponse = 1.0,
  waveMotion = 0.0,
} = {}) {
  return new THREE.ShaderMaterial({
    uniforms: {
      ...sharedUniforms,
      ...localUniforms,
      uBaseSize: { value: baseSize },
      uWhiteMix: { value: whiteMix },
      uWaveResponse: { value: waveResponse },
      uWaveMotion: { value: waveMotion },
    },
    vertexShader: STAR_VERTEX_SHADER,
    fragmentShader: STAR_FRAGMENT_SHADER,
    transparent: true,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
    depthTest: false,
  });
}

/* ---------- PING-PONG TRAIL PIPELINE ---------- */

export function createTrailPipeline(renderer, fadeOpacity = 0.34) {
  const orthoScene = new THREE.Scene();
  const orthoCam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
  const fadeMat = new THREE.MeshBasicMaterial({
    color: 0x000000,
    transparent: true,
    opacity: fadeOpacity,
    depthTest: false,
    depthWrite: false,
  });
  const blitMat = new THREE.MeshBasicMaterial({
    map: null,
    depthTest: false,
    depthWrite: false,
  });
  const quadMesh = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), fadeMat);
  orthoScene.add(quadMesh);
  let rtA = null;
  let rtB = null;

  const resize = (rw, rh) => {
    rtA?.dispose();
    rtB?.dispose();
    const opts = {
      minFilter: THREE.LinearFilter,
      magFilter: THREE.LinearFilter,
      format: THREE.RGBAFormat,
      depthBuffer: false,
      stencilBuffer: false,
    };
    rtA = new THREE.WebGLRenderTarget(rw, rh, opts);
    rtB = new THREE.WebGLRenderTarget(rw, rh, opts);
    renderer.setRenderTarget(rtA);
    renderer.clear();
    renderer.setRenderTarget(rtB);
    renderer.clear();
    renderer.setRenderTarget(null);
  };

  const renderFrame = (scene, cam) => {
    if (!rtA || !rtB) return;
    renderer.setRenderTarget(rtB);
    quadMesh.material = fadeMat;
    renderer.render(orthoScene, orthoCam);
    renderer.render(scene, cam);

    renderer.setRenderTarget(null);
    blitMat.map = rtB.texture;
    quadMesh.material = blitMat;
    renderer.render(orthoScene, orthoCam);
    [rtA, rtB] = [rtB, rtA];
  };

  return { resize, renderFrame, setFade: (o) => { fadeMat.opacity = o; } };
}
