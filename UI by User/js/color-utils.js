"use strict";

/**
 * Pure color helpers for temporary (unsaved) custom hex colors,
 * dual-stop gradients, continuous Color Shift, and Gradient Shift.
 * None of these functions touch localStorage.
 */

export function normalizeHex(raw) {
  if (typeof raw !== "string") return null;
  let s = raw.trim().replace(/^#/, "");
  if (/^[0-9a-fA-F]{3}$/.test(s)) {
    s = s[0] + s[0] + s[1] + s[1] + s[2] + s[2];
  }
  if (!/^[0-9a-fA-F]{6}$/.test(s)) return null;
  return `#${s.toLowerCase()}`;
}

export function hexToRgb(hex) {
  const n = normalizeHex(hex);
  if (!n) return null;
  return [
    parseInt(n.slice(1, 3), 16),
    parseInt(n.slice(3, 5), 16),
    parseInt(n.slice(5, 7), 16),
  ];
}

export function rgbToHex(r, g, b) {
  const to2 = (v) => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, "0");
  return `#${to2(r)}${to2(g)}${to2(b)}`;
}

export function rgbToHsl(r, g, b) {
  const rn = r / 255;
  const gn = g / 255;
  const bn = b / 255;
  const max = Math.max(rn, gn, bn);
  const min = Math.min(rn, gn, bn);
  const l = (max + min) * 0.5;
  if (max === min) return [0, 0, l];
  const d = max - min;
  const s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
  let h = 0;
  if (max === rn) h = (gn - bn) / d + (gn < bn ? 6 : 0);
  else if (max === gn) h = (bn - rn) / d + 2;
  else h = (rn - gn) / d + 4;
  return [h * 60, s, l];
}

export function hslToRgb(h, s, l) {
  const hue = ((h % 360) + 360) % 360;
  const sat = Math.max(0, Math.min(1, s));
  const lig = Math.max(0, Math.min(1, l));
  const c = (1 - Math.abs(2 * lig - 1)) * sat;
  const x = c * (1 - Math.abs(((hue / 60) % 2) - 1));
  const m = lig - c * 0.5;
  let rn = 0, gn = 0, bn = 0;
  if (hue < 60) [rn, gn, bn] = [c, x, 0];
  else if (hue < 120) [rn, gn, bn] = [x, c, 0];
  else if (hue < 180) [rn, gn, bn] = [0, c, x];
  else if (hue < 240) [rn, gn, bn] = [0, x, c];
  else if (hue < 300) [rn, gn, bn] = [x, 0, c];
  else [rn, gn, bn] = [c, 0, x];
  return [
    Math.round((rn + m) * 255),
    Math.round((gn + m) * 255),
    Math.round((bn + m) * 255),
  ];
}

export function lerpRgb(a, b, t) {
  const k = Math.max(0, Math.min(1, t));
  return [
    Math.round(a[0] + (b[0] - a[0]) * k),
    Math.round(a[1] + (b[1] - a[1]) * k),
    Math.round(a[2] + (b[2] - a[2]) * k),
  ];
}

export function shiftRgbHue(rgb, degOffset, satFloor = 0) {
  const [h, s, l] = rgbToHsl(rgb[0], rgb[1], rgb[2]);
  return hslToRgb(h + degOffset, Math.max(s, satFloor), l);
}

export function computeSafeGain(rgb) {
  const lum = (0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]) / 255;
  return Math.max(0.64, Math.min(1.04, 1.06 - lum * 0.42));
}

function makeUiTokens(accentRgb) {
  const [r, g, b] = accentRgb;
  const hot = lerpRgb(accentRgb, [255, 255, 255], 0.22);
  return {
    uiAccent: rgbToHex(r, g, b),
    uiLine: `rgba(${r}, ${g}, ${b}, 0.30)`,
    uiLineHot: `rgba(${hot[0]}, ${hot[1]}, ${hot[2]}, 0.74)`,
  };
}

export function buildCustomPalette(hex, regions, hueOffsetDeg = 0) {
  const rgb = hexToRgb(hex);
  if (!rgb) return null;
  const [baseH, baseS, baseL] = rgbToHsl(rgb[0], rgb[1], rgb[2]);
  const h = baseH + hueOffsetDeg;
  const s = baseS;
  const satBoost = s < 0.14 && hueOffsetDeg !== 0 ? 0.58 : s;
  const deep = hslToRgb(h - 14, Math.min(1, satBoost * 1.05), Math.max(0.14, Math.min(0.28, baseL * 0.46)));
  const highlight = hslToRgb(h, satBoost, Math.max(0.46, Math.min(0.68, baseL < 0.28 ? 0.52 : baseL)));
  const core = hslToRgb(h + 14, Math.max(0.18, satBoost * 0.88), Math.max(0.68, Math.min(0.84, baseL + 0.20)));
  const anatomy = hslToRgb(h - 8, satBoost, Math.max(0.40, Math.min(0.56, baseL * 0.86)));
  const tints = {};
  for (let i = 0; i < regions.length; i++) {
    const r = regions[i];
    if (r.id === "user") {
      tints[r.id] = hslToRgb(h, satBoost * 0.40, 0.88);
    } else if (r.id === "coordinator") {
      tints[r.id] = core;
    } else {
      const spread = ((i / Math.max(1, regions.length - 1)) - 0.5) * 42;
      const lig = 0.46 + (r.meta?.restEnergy ?? 0.3) * 0.14;
      tints[r.id] = hslToRgb(h + spread, satBoost, Math.min(0.68, lig));
    }
  }
  return {
    gain: computeSafeGain(highlight),
    deep,
    highlight,
    core,
    anatomy,
    astrolabe: highlight,
    tints,
    ...makeUiTokens(highlight),
  };
}

function lerpHslRgb(h1, s1, l1, h2, s2, l2, t) {
  const k = Math.max(0, Math.min(1, t));
  let dh = ((h2 - h1 + 540) % 360) - 180;
  // Avoid flipping unpredictably on exact 180° opposites.
  if (Math.abs(dh) === 180) dh = 180;
  const h = h1 + dh * k;
  const s = s1 + (s2 - s1) * k;
  const l = l1 + (l2 - l1) * k;
  return hslToRgb(h, s, l);
}

export function buildGradientPalette(hexA, hexB, regions, { phase = 0, hueShiftDeg = 0 } = {}) {
  const rawA = hexToRgb(hexA);
  const rawB = hexToRgb(hexB);
  if (!rawA || !rawB) return null;

  const [hA0, sA0, lA0] = rgbToHsl(rawA[0], rawA[1], rawA[2]);
  const [hB0, sB0, lB0] = rgbToHsl(rawB[0], rawB[1], rawB[2]);
  const sA = sA0 < 0.18 && hueShiftDeg !== 0 ? 0.86 : Math.max(sA0, 0.72 * (sA0 > 0.08 ? 1 : 0));
  const sB = sB0 < 0.18 && hueShiftDeg !== 0 ? 0.86 : Math.max(sB0, 0.72 * (sB0 > 0.08 ? 1 : 0));

  // Keep dual endpoints vivid and shifting smoothly along the HSL hue wheel.
  const hA = hA0 + hueShiftDeg;
  const hB = hB0 + hueShiftDeg * 1.18;
  const lA = Math.max(0.44, Math.min(0.58, lA0 < 0.25 ? 0.48 : lA0));
  const lB = Math.max(0.46, Math.min(0.60, lB0 < 0.25 ? 0.52 : lB0));
  const colA = hslToRgb(hA, sA, lA);
  const colB = hslToRgb(hB, sB, lB);

  // Shortest-arc HSL interpolation preserves vivid saturation (no muddy grey midpoint).
  const blend = 0.5 + 0.5 * Math.sin(phase);
  const deep = lerpHslRgb(hA, Math.min(1, sA * 1.05), 0.22, hB, Math.min(1, sB * 1.05), 0.24, blend * 0.45);
  const highlight = lerpHslRgb(hB, sB, lB, hA, sA, lA, blend * 0.35);
  const core = lerpHslRgb(hA, sA, Math.min(0.72, lA + 0.14), hB, sB, Math.min(0.74, lB + 0.14), 0.5 + 0.22 * Math.sin(phase + 0.9));
  const anatomy = lerpHslRgb(hA, sA, 0.46, hB, sB, 0.48, 0.25 + 0.50 * blend);

  const tints = {};
  for (const r of regions) {
    const zNorm = Math.max(0, Math.min(1, (r.basePos.z + 1.45) / 2.95));
    const yNorm = Math.max(0, Math.min(1, (r.basePos.y + 0.95) / 1.95));
    const baseT = zNorm * 0.72 + yNorm * 0.28;
    const t = phase === 0 ? baseT : 0.5 + 0.5 * Math.sin(baseT * Math.PI * 1.6 + phase);
    if (r.id === "user") {
      tints[r.id] = lerpRgb(colB, [255, 250, 246], 0.42);
    } else if (r.id === "coordinator") {
      tints[r.id] = core;
    } else {
      tints[r.id] = lerpHslRgb(hA, sA, 0.48, hB, sB, 0.52, t);
    }
  }

  const midAccent = lerpHslRgb(hA, sA, 0.54, hB, sB, 0.56, 0.5 + 0.35 * Math.sin(phase));
  const gain = Math.min(0.88, computeSafeGain(midAccent));
  return {
    gain,
    deep,
    highlight,
    core,
    anatomy,
    astrolabe: highlight,
    tints,
    gradHexA: rgbToHex(colA[0], colA[1], colA[2]),
    gradHexB: rgbToHex(colB[0], colB[1], colB[2]),
    ...makeUiTokens(midAccent),
  };
}

export function buildShiftedPreset(preset, hueOffsetDeg) {
  const satFloor = preset.label === "Silver" ? 0.58 : 0.0;
  const deep = shiftRgbHue(preset.deep, hueOffsetDeg, satFloor);
  const highlight = shiftRgbHue(preset.highlight, hueOffsetDeg, satFloor);
  const core = shiftRgbHue(preset.core, hueOffsetDeg, satFloor * 0.75);
  const tints = {};
  for (const [id, rgb] of Object.entries(preset.tints || {})) {
    tints[id] = shiftRgbHue(rgb, hueOffsetDeg, id === "user" ? 0.0 : satFloor);
  }
  const anatomy = tints.memory || highlight;
  return {
    gain: computeSafeGain(highlight),
    deep,
    highlight,
    core,
    anatomy,
    astrolabe: highlight,
    tints,
    ...makeUiTokens(highlight),
  };
}
