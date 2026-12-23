"use strict";

import {
  CRIMSON_PALETTE,
  PALETTE_PRESETS,
  LOW_PROFILE,
  createTrailPipeline,
} from "./low-engine.js";
import { REGIONS, REGION_BY_ID, PATHWAYS } from "./architecture.js";
import { buildPolybrain } from "./brain-builder.js";
import { createPolybrainController } from "./simulator.js";
import { clamp } from "./math.js";
import {
  normalizeHex,
  buildCustomPalette,
  buildGradientPalette,
  buildShiftedPreset,
} from "./color-utils.js";

const $ = (sel) => document.querySelector(sel);
const canvas = $("#scene");
const labelsRoot = $("#labels");
const sourceBadge = $("#source-badge");
const modeCaption = $("#mode-caption");
const mapDrawer = $("#map-drawer");
const inspector = $("#inspector");

/* ---------- RENDERER, SCENE, CAMERA & SHARED UNIFORMS ---------- */

const renderer = new THREE.WebGLRenderer({
  canvas,
  antialias: false,
  powerPreference: "high-performance",
  preserveDrawingBuffer: true,
});
renderer.autoClear = false;
renderer.setClearColor(0x020001, 1);

const trails = createTrailPipeline(renderer, 0.34);
const scene = new THREE.Scene();
const cam = new THREE.PerspectiveCamera(40, 1, 0.1, 90);

const sharedUniforms = {
  uT: { value: 0 },
  uTime: { value: 0 },
  uGain: { value: LOW_PROFILE.baseGain },
  uCol: { value: new THREE.Vector3(CRIMSON_PALETTE.core[0] / 255, CRIMSON_PALETTE.core[1] / 255, CRIMSON_PALETTE.core[2] / 255) },
  uC1: { value: new THREE.Vector3(CRIMSON_PALETTE.deep[0] / 255, CRIMSON_PALETTE.deep[1] / 255, CRIMSON_PALETTE.deep[2] / 255) },
  uC2: { value: new THREE.Vector3(CRIMSON_PALETTE.highlight[0] / 255, CRIMSON_PALETTE.highlight[1] / 255, CRIMSON_PALETTE.highlight[2] / 255) },
  uWaveOrigin: { value: new THREE.Vector3(0, 0.42, 0.16) },
  uWaveRadius: { value: -2.0 },
  uWaveWidth: { value: 0.44 },
  uWaveAmp: { value: 0.0 },
};

const brain = buildPolybrain(sharedUniforms);
scene.add(brain.bgPoints);
scene.add(brain.root);

/* ---------- CAMERA ORBIT / PAN / ZOOM / PRESETS ---------- */

const VIEW_PRESETS = {
  hero:  { yaw: -0.94, pitch: 0.16, dist: 5.35, target: [0.0, -0.02, -0.02] },
  front: { yaw: 0.0,   pitch: 0.08, dist: 5.60, target: [0.0, -0.02, 0.0] },
  side:  { yaw: -Math.PI / 2, pitch: 0.06, dist: 5.55, target: [0.0, -0.04, -0.04] },
  top:   { yaw: 0.0,   pitch: 1.50, dist: 6.20, target: [0.0, 0.0, 0.0] },
  rear:  { yaw: Math.PI, pitch: 0.10, dist: 5.60, target: [0.0, -0.04, -0.10] },
};

const orbit = {
  yaw: VIEW_PRESETS.hero.yaw,
  pitch: VIEW_PRESETS.hero.pitch,
  dist: VIEW_PRESETS.hero.dist,
  target: new THREE.Vector3(...VIEW_PRESETS.hero.target),
  goalYaw: VIEW_PRESETS.hero.yaw,
  goalPitch: VIEW_PRESETS.hero.pitch,
  goalDist: VIEW_PRESETS.hero.dist,
  goalTarget: new THREE.Vector3(...VIEW_PRESETS.hero.target),
  autoDrift: true,
};

function applyCamera() {
  const cp = Math.cos(orbit.pitch);
  const sp = Math.sin(orbit.pitch);
  cam.position.set(
    orbit.target.x + orbit.dist * cp * Math.sin(orbit.yaw),
    orbit.target.y + orbit.dist * sp,
    orbit.target.z + orbit.dist * cp * Math.cos(orbit.yaw)
  );
  cam.lookAt(orbit.target);
}

function setPresetView(name, instant = false) {
  const p = VIEW_PRESETS[name] || VIEW_PRESETS.hero;
  selectedId = null;
  inspector.hidden = true;
  syncMapButtons();
  orbit.goalYaw = p.yaw;
  orbit.goalPitch = p.pitch;
  orbit.goalDist = p.dist;
  orbit.goalTarget.set(p.target[0], p.target[1], p.target[2]);
  orbit.autoDrift = name === "hero";
  if (instant) {
    orbit.yaw = p.yaw;
    orbit.pitch = p.pitch;
    orbit.dist = p.dist;
    orbit.target.copy(orbit.goalTarget);
    applyCamera();
  }
  document.querySelectorAll("[data-view]").forEach((b) => b.classList.toggle("on", b.dataset.view === name));
}

function focusRegion(regionId) {
  const r = brain.regionMap[regionId];
  if (!r) return;
  selectedId = regionId;
  orbit.autoDrift = false;
  orbit.goalTarget.copy(r.basePos);
  orbit.goalDist = r.meta.focusDist;
  if (regionId === "scheduler") {
    orbit.goalYaw = -1.25;
    orbit.goalPitch = -0.05;
  } else if (regionId === "intentions") {
    orbit.goalYaw = -2.45;
    orbit.goalPitch = -0.05;
  } else if (regionId === "reasoning") {
    orbit.goalYaw = -1.1;
    orbit.goalPitch = 0.25;
  } else if (regionId === "reflection") {
    orbit.goalYaw = 1.1;
    orbit.goalPitch = 0.25;
  } else if (regionId === "user" || regionId === "conversational") {
    orbit.goalYaw = -0.45;
    orbit.goalPitch = 0.16;
  } else if (regionId === "research") {
    orbit.goalYaw = -2.55;
    orbit.goalPitch = 0.22;
  }
  showInspector(regionId);
  syncMapButtons();
  document.querySelectorAll("[data-view]").forEach((b) => b.classList.remove("on"));
}

/* ---------- SIMULATOR & EXTERNAL INTEGRATION API ---------- */

let selectedId = null;
let hoveredId = null;
let showLabels = false;
let showAllPaths = true;
let paused = false;

const controller = createPolybrainController(brain, sharedUniforms, (st) => {
  sourceBadge.textContent = st.source === "live" ? "LIVE" : "SIMULATED";
  sourceBadge.classList.toggle("live", st.source === "live");
  modeCaption.textContent = st.label;
  document.querySelectorAll("[data-mode]").forEach((b) => {
    b.classList.toggle("on", b.dataset.mode === st.requestedMode && st.source === "simulated");
  });
});

/* ---------- 3D PROJECTED LABELS ---------- */

const labelEls = {};
for (const r of REGIONS) {
  const el = document.createElement("div");
  el.className = "region-label";
  el.textContent = r.name;
  labelsRoot.appendChild(el);
  labelEls[r.id] = el;
}

const projTmp = new THREE.Vector3();
function updateLabels() {
  for (const r of brain.regions) {
    const el = labelEls[r.id];
    const shouldShow = showLabels || r.id === hoveredId || r.id === selectedId;
    if (!shouldShow) {
      el.classList.remove("visible", "active");
      continue;
    }
    projTmp.copy(r.group.position);
    if (r.id === "memory") projTmp.y -= 0.16;
    else if (r.id === "planning") { projTmp.y += 0.20; projTmp.x += 0.48; }
    else if (r.id === "scheduler") projTmp.y -= 0.06;
    else if (r.id === "user") projTmp.y += 0.26;
    else projTmp.y += 0.42;
    projTmp.project(cam);
    const inFront = projTmp.z >= -1 && projTmp.z <= 1;
    if (!inFront) {
      el.classList.remove("visible");
      continue;
    }
    const sx = (projTmp.x * 0.5 + 0.5) * W;
    const sy = (-projTmp.y * 0.5 + 0.5) * H;
    el.style.left = `${sx}px`;
    el.style.top = `${sy}px`;
    el.classList.add("visible");
    el.classList.toggle("active", r.id === hoveredId || r.id === selectedId);
  }
}

/* ---------- INSPECTOR & MAP DRAWER ---------- */

function showInspector(id) {
  const meta = REGION_BY_ID[id];
  if (!meta) return;
  $("#ins-name").textContent = meta.name;
  $("#ins-role").textContent = meta.role;
  $("#ins-detail").textContent = meta.detail;
  const linksEl = $("#ins-links");
  linksEl.replaceChildren();
  const connectedIds = new Set();
  for (const p of PATHWAYS) {
    if (p.from === id && p.to !== id) connectedIds.add(p.to);
    if (p.to === id && p.from !== id) connectedIds.add(p.from);
  }
  if (connectedIds.size > 0) {
    const title = document.createElement("div");
    title.textContent = "Connected systems:";
    linksEl.appendChild(title);
    for (const cid of connectedIds) {
      const btn = document.createElement("button");
      btn.textContent = REGION_BY_ID[cid].name;
      btn.onclick = () => focusRegion(cid);
      linksEl.appendChild(btn);
    }
  }
  $("#ins-meta").textContent = `${meta.metaphor} • Not a scientific biological brain mapping.`;
  inspector.hidden = false;
}

$("#ins-close").onclick = () => {
  selectedId = null;
  inspector.hidden = true;
  syncMapButtons();
};

function syncMapButtons() {
  mapDrawer.querySelectorAll("button[data-region]").forEach((btn) => {
    btn.classList.toggle("on", btn.dataset.region === selectedId);
  });
}

for (const r of REGIONS) {
  const btn = document.createElement("button");
  btn.dataset.region = r.id;
  btn.textContent = r.name;
  btn.onclick = () => focusRegion(r.id);
  mapDrawer.appendChild(btn);
}
const drawerNote = document.createElement("small");
drawerNote.textContent = "Anatomical positions are visual metaphors for NYX Polybrain's mind-map architecture.";
mapDrawer.appendChild(drawerNote);

$("#btn-map").onclick = () => {
  const next = mapDrawer.hidden;
  mapDrawer.hidden = !next;
  $("#btn-map").classList.toggle("on", next);
  $("#btn-map").setAttribute("aria-expanded", String(next));
};

document.querySelectorAll("[data-mode]").forEach((b) => {
  b.onclick = () => controller.setMode(b.dataset.mode);
});
document.querySelectorAll("[data-view]").forEach((b) => {
  b.onclick = () => setPresetView(b.dataset.view, false);
});
$("#btn-labels").onclick = function () {
  showLabels = !showLabels;
  this.classList.toggle("on", showLabels);
};
$("#btn-paths").onclick = function () {
  showAllPaths = !showAllPaths;
  this.classList.toggle("on", showAllPaths);
};
$("#btn-pause").onclick = function () {
  paused = !paused;
  this.textContent = paused ? "Resume" : "Pause";
  this.classList.toggle("on", paused);
};
const paletteRow = $("#palette-swatches");
const colorPanel = $("#color-panel");
const btnColorLab = $("#btn-color-lab");
const btnColorShift = $("#btn-color-shift");
const btnGradShift = $("#btn-grad-shift");
const btnModeCustom = $("#mode-custom");
const btnModeGradient = $("#mode-gradient");
const btnPanelColorShift = $("#panel-color-shift");
const btnPanelGradShift = $("#panel-grad-shift");
const hexPrimary = $("#hex-primary");
const pickPrimary = $("#pick-primary");
const hexGradA = $("#hex-grad-a");
const pickGradA = $("#pick-grad-a");
const hexGradB = $("#hex-grad-b");
const pickGradB = $("#pick-grad-b");
const gradPreview = $("#grad-preview");
const shiftSpeedInput = $("#shift-speed");
const shiftSpeedVal = $("#shift-speed-val");

let currentPaletteId = "crimson";
let savedPresetId = "crimson";
let basePaletteGain = LOW_PROFILE.baseGain;

// Temporary tuning sandbox state — NEVER written to localStorage.
const TUNE_DEFAULTS = {
  innerDim: 1.0,
  outerDim: 1.0,
  dotSize: 1.0,
  ripple: 1.0,
  whiteMix: 0.06,
  pathDim: 1.0,
  gainScale: 1.0,
  trailsFade: 0.34,
  timeScale: 1.0,
  spinScale: 1.0,
  ringsDim: 1.0,
  layers: {
    outer: true,
    inner: true,
    contours: true,
    nebula: true,
    bg: true,
    rings: true,
    arcs: true,
    drift: true,
  },
};
const tuneState = {
  ...TUNE_DEFAULTS,
  layers: { ...TUNE_DEFAULTS.layers },
};

const tunePanel = $("#tune-panel");
const btnTuneLab = $("#btn-tune-lab");

function applyTune() {
  sharedUniforms.uGain.value = basePaletteGain * tuneState.gainScale;
  const anat = brain.anatomy;
  if (anat.outerStars?.material?.uniforms) {
    anat.outerStars.material.uniforms.uBaseSize.value = 5.7 * tuneState.dotSize;
    anat.outerStars.material.uniforms.uWhiteMix.value = tuneState.whiteMix;
    anat.outerStars.material.uniforms.uWaveMotion.value = 0.085 * tuneState.ripple;
  }
  if (anat.outerLines?.material?.uniforms) {
    anat.outerLines.material.uniforms.uWaveMotion.value = 0.085 * tuneState.ripple;
  }
  if (anat.flowGroup) {
    for (const child of anat.flowGroup.children) {
      if (child.material?.uniforms?.uWaveMotion) {
        child.material.uniforms.uWaveMotion.value = 0.085 * tuneState.ripple;
      }
    }
    anat.flowGroup.visible = tuneState.layers.contours;
  }
  if (anat.outerStars) anat.outerStars.visible = tuneState.layers.outer;
  if (anat.outerLines) anat.outerLines.visible = tuneState.layers.outer;
  if (anat.nebula) anat.nebula.visible = tuneState.layers.nebula;
  if (brain.bgPoints) brain.bgPoints.visible = tuneState.layers.bg;
  if (brain.astrolabe) {
    brain.astrolabe.group.visible = tuneState.layers.rings;
    brain.astrolabe.uniforms.uDim.value = 0.42 * tuneState.ringsDim;
  }
  if (brain.arcs) brain.arcs.group.visible = tuneState.layers.arcs;
  for (const r of brain.regions) r.group.visible = tuneState.layers.inner;
  trails.setFade(tuneState.trailsFade);
  orbit.autoDrift = tuneState.layers.drift && !cinema && !selectedId;
}

function isTuneModified() {
  for (const k of ["innerDim", "outerDim", "dotSize", "ripple", "whiteMix", "pathDim", "gainScale", "trailsFade", "timeScale", "spinScale", "ringsDim"]) {
    if (Math.abs(tuneState[k] - TUNE_DEFAULTS[k]) > 0.001) return true;
  }
  for (const [k, v] of Object.entries(TUNE_DEFAULTS.layers)) {
    if (tuneState.layers[k] !== v) return true;
  }
  return false;
}

const TUNE_CONTROLS = [
  { id: "tune-inner", out: "tune-inner-v", key: "innerDim", fmt: (v) => `${v.toFixed(2)}×` },
  { id: "tune-outer", out: "tune-outer-v", key: "outerDim", fmt: (v) => `${v.toFixed(2)}×` },
  { id: "tune-dotsize", out: "tune-dotsize-v", key: "dotSize", fmt: (v) => `${v.toFixed(2)}×` },
  { id: "tune-ripple", out: "tune-ripple-v", key: "ripple", fmt: (v) => `${v.toFixed(1)}×` },
  { id: "tune-white", out: "tune-white-v", key: "whiteMix", fmt: (v) => v.toFixed(2) },
  { id: "tune-paths", out: "tune-paths-v", key: "pathDim", fmt: (v) => `${v.toFixed(2)}×` },
  { id: "tune-gain", out: "tune-gain-v", key: "gainScale", fmt: (v) => `${v.toFixed(2)}×` },
  { id: "tune-trails", out: "tune-trails-v", key: "trailsFade", fmt: (v) => v.toFixed(2) },
  { id: "tune-time", out: "tune-time-v", key: "timeScale", fmt: (v) => `${v.toFixed(1)}×` },
  { id: "tune-spin", out: "tune-spin-v", key: "spinScale", fmt: (v) => `${v.toFixed(1)}×` },
  { id: "tune-rings", out: "tune-rings-v", key: "ringsDim", fmt: (v) => `${v.toFixed(2)}×` },
];

function syncTuneUi() {
  for (const c of TUNE_CONTROLS) {
    const inp = document.getElementById(c.id);
    const out = document.getElementById(c.out);
    if (inp) inp.value = String(tuneState[c.key]);
    if (out) out.textContent = c.fmt(tuneState[c.key]);
  }
  document.querySelectorAll("[data-layer]").forEach((btn) => {
    btn.classList.toggle("on", Boolean(tuneState.layers[btn.dataset.layer]));
  });
  const open = tunePanel ? !tunePanel.hidden : false;
  btnTuneLab?.classList.toggle("on", open || isTuneModified());
  btnTuneLab?.setAttribute("aria-expanded", String(open));
}

function setTune(partial = {}) {
  for (const c of TUNE_CONTROLS) {
    if (typeof partial[c.key] === "number" && Number.isFinite(partial[c.key])) {
      tuneState[c.key] = partial[c.key];
    }
  }
  if (partial.layers && typeof partial.layers === "object") {
    for (const [k, v] of Object.entries(partial.layers)) {
      if (k in tuneState.layers) tuneState.layers[k] = Boolean(v);
    }
  }
  applyTune();
  syncTuneUi();
}

function resetTune() {
  Object.assign(tuneState, { ...TUNE_DEFAULTS, layers: { ...TUNE_DEFAULTS.layers } });
  applyTune();
  syncTuneUi();
}

function randomizePlayground() {
  const randHex = (h, s = 0.90, l = 0.54) => {
    const c = (1 - Math.abs(2 * l - 1)) * s;
    const x = c * (1 - Math.abs(((h / 60) % 2) - 1));
    const m = l - c * 0.5;
    let r = 0, g = 0, b = 0;
    const hh = ((h % 360) + 360) % 360;
    if (hh < 60) [r, g, b] = [c, x, 0];
    else if (hh < 120) [r, g, b] = [x, c, 0];
    else if (hh < 180) [r, g, b] = [0, c, x];
    else if (hh < 240) [r, g, b] = [0, x, c];
    else if (hh < 300) [r, g, b] = [x, 0, c];
    else [r, g, b] = [c, 0, x];
    const h2 = (v) => Math.round((v + m) * 255).toString(16).padStart(2, "0");
    return `#${h2(r)}${h2(g)}${h2(b)}`;
  };
  const baseH = Math.random() * 360;
  const gap = 55 + Math.random() * 115;
  setGradient(randHex(baseH), randHex(baseH + gap));
  setTune({
    innerDim: Number((0.65 + Math.random() * 1.15).toFixed(2)),
    outerDim: Number((0.65 + Math.random() * 1.10).toFixed(2)),
    dotSize: Number((0.8 + Math.random() * 0.65).toFixed(2)),
    ripple: Number((0.8 + Math.random() * 1.8).toFixed(1)),
    whiteMix: Number((Math.random() * 0.42).toFixed(2)),
    trailsFade: Number((0.14 + Math.random() * 0.42).toFixed(2)),
    ringsDim: Number((0.5 + Math.random() * 1.8).toFixed(2)),
  });
  controller.triggerCascade(selectedId || "coordinator");
}

// Temporary color state — NEVER written to localStorage.
const colorState = {
  mode: "preset", // "preset" | "custom" | "gradient"
  customHex: "#ff2a4b",
  gradA: "#ff1e42",
  gradB: "#32a8ff",
  colorShift: false,
  gradShift: false,
  shiftSpeed: 1.0,
  huePhase: 0,
  gradPhase: 0,
  uiSyncAcc: 0,
};

function applyComputedColors(pal, { updateCss = true } = {}) {
  if (!pal) return;
  basePaletteGain = pal.gain ?? LOW_PROFILE.baseGain;
  sharedUniforms.uGain.value = basePaletteGain * tuneState.gainScale;
  sharedUniforms.uC1.value.set(pal.deep[0] / 255, pal.deep[1] / 255, pal.deep[2] / 255);
  sharedUniforms.uC2.value.set(pal.highlight[0] / 255, pal.highlight[1] / 255, pal.highlight[2] / 255);
  sharedUniforms.uCol.value.set(pal.core[0] / 255, pal.core[1] / 255, pal.core[2] / 255);
  for (const r of brain.regions) {
    const t = pal.tints[r.id];
    if (t && r.uniforms.uTint) r.uniforms.uTint.value.set(t[0] / 255, t[1] / 255, t[2] / 255);
  }
  const astro = pal.astrolabe || pal.highlight;
  if (brain.astrolabe?.uniforms?.uTint) {
    brain.astrolabe.uniforms.uTint.value.set(astro[0] / 255, astro[1] / 255, astro[2] / 255);
  }
  const anatTint = pal.anatomy || pal.tints.memory || pal.highlight;
  brain.anatomy.uniforms.uTint.value.set(anatTint[0] / 255, anatTint[1] / 255, anatTint[2] / 255);
  if (updateCss) {
    const rootStyle = document.documentElement.style;
    rootStyle.setProperty("--accent", pal.uiAccent);
    rootStyle.setProperty("--line", pal.uiLine);
    rootStyle.setProperty("--line-hot", pal.uiLineHot);
    if (gradPreview && pal.gradHexA && pal.gradHexB) {
      gradPreview.style.background = `linear-gradient(90deg, ${pal.gradHexA}, ${pal.gradHexB})`;
    }
  }
}

function syncColorUi() {
  const isPresetActive = colorState.mode === "preset" && !colorState.colorShift && !colorState.gradShift;
  if (paletteRow) {
    paletteRow.querySelectorAll("button").forEach((btn) => {
      btn.classList.toggle("on", isPresetActive && btn.dataset.palette === currentPaletteId);
    });
  }
  btnModeCustom?.classList.toggle("on", colorState.mode === "custom");
  btnModeGradient?.classList.toggle("on", colorState.mode === "gradient");
  btnColorShift?.classList.toggle("on", colorState.colorShift);
  btnPanelColorShift?.classList.toggle("on", colorState.colorShift);
  btnGradShift?.classList.toggle("on", colorState.gradShift);
  btnPanelGradShift?.classList.toggle("on", colorState.gradShift);
  const panelOpen = colorPanel ? !colorPanel.hidden : false;
  btnColorLab?.classList.toggle("on", panelOpen || colorState.mode !== "preset");
  btnColorLab?.setAttribute("aria-expanded", String(panelOpen));
  if (gradPreview && !colorState.gradShift) {
    gradPreview.style.background = `linear-gradient(90deg, ${colorState.gradA}, ${colorState.gradB})`;
  }
  if (shiftSpeedVal) shiftSpeedVal.textContent = `${colorState.shiftSpeed.toFixed(1)}×`;
}

function applyPalettePreset(presetId, { persist = true } = {}) {
  const preset = PALETTE_PRESETS[presetId];
  if (!preset) return;
  currentPaletteId = presetId;
  colorState.mode = "preset";
  colorState.colorShift = false;
  colorState.gradShift = false;
  colorState.huePhase = 0;
  colorState.gradPhase = 0;
  applyComputedColors({
    ...preset,
    anatomy: preset.tints.memory || preset.highlight,
    astrolabe: preset.highlight,
  });
  syncColorUi();
  if (persist) {
    savedPresetId = presetId;
    try { localStorage.setItem("nyx-polybrain-palette", presetId); } catch {}
  }
}

function setCustomColor(hex) {
  const norm = normalizeHex(hex);
  if (!norm) return false;
  colorState.customHex = norm;
  colorState.mode = "custom";
  colorState.gradShift = false;
  colorState.huePhase = 0;
  if (hexPrimary) hexPrimary.value = norm;
  if (pickPrimary) pickPrimary.value = norm;
  hexPrimary?.closest(".color-field")?.classList.remove("invalid");
  applyComputedColors(buildCustomPalette(norm, brain.regions, 0));
  syncColorUi();
  return true;
}

function setGradient(hexA, hexB) {
  const normA = normalizeHex(hexA ?? colorState.gradA);
  const normB = normalizeHex(hexB ?? colorState.gradB);
  if (!normA || !normB) return false;
  colorState.gradA = normA;
  colorState.gradB = normB;
  colorState.mode = "gradient";
  colorState.colorShift = false;
  if (hexGradA) hexGradA.value = normA;
  if (pickGradA) pickGradA.value = normA;
  if (hexGradB) hexGradB.value = normB;
  if (pickGradB) pickGradB.value = normB;
  hexGradA?.closest(".color-field")?.classList.remove("invalid");
  hexGradB?.closest(".color-field")?.classList.remove("invalid");
  applyComputedColors(buildGradientPalette(normA, normB, brain.regions, {
    phase: colorState.gradPhase,
    hueShiftDeg: colorState.huePhase,
  }));
  syncColorUi();
  return true;
}

function setColorShift(enabled, speed) {
  if (typeof speed === "number" && Number.isFinite(speed)) {
    colorState.shiftSpeed = clamp(speed, 0.2, 3.0);
    if (shiftSpeedInput) shiftSpeedInput.value = String(colorState.shiftSpeed);
  }
  const next = Boolean(enabled);
  colorState.colorShift = next;
  if (next) {
    colorState.gradShift = false;
    colorState.huePhase = 0;
    if (colorState.mode === "gradient") colorState.mode = "preset";
  } else {
    colorState.huePhase = 0;
    if (colorState.mode === "custom") {
      applyComputedColors(buildCustomPalette(colorState.customHex, brain.regions, 0));
    } else if (colorState.mode === "gradient") {
      applyComputedColors(buildGradientPalette(colorState.gradA, colorState.gradB, brain.regions, { phase: 0, hueShiftDeg: 0 }));
    } else {
      applyPalettePreset(currentPaletteId, { persist: false });
      return;
    }
  }
  syncColorUi();
}

function setGradientShift(enabled, speed) {
  if (typeof speed === "number" && Number.isFinite(speed)) {
    colorState.shiftSpeed = clamp(speed, 0.2, 3.0);
    if (shiftSpeedInput) shiftSpeedInput.value = String(colorState.shiftSpeed);
  }
  const next = Boolean(enabled);
  colorState.gradShift = next;
  if (next) {
    colorState.colorShift = false;
    colorState.mode = "gradient";
    colorState.huePhase = 0;
    colorState.gradPhase = 0;
    applyComputedColors(buildGradientPalette(colorState.gradA, colorState.gradB, brain.regions, { phase: 0, hueShiftDeg: 0 }));
  } else {
    colorState.huePhase = 0;
    colorState.gradPhase = 0;
    applyComputedColors(buildGradientPalette(colorState.gradA, colorState.gradB, brain.regions, { phase: 0, hueShiftDeg: 0 }));
  }
  syncColorUi();
}

function updateDynamicColor(dt) {
  if (!colorState.colorShift && !colorState.gradShift) return;
  colorState.uiSyncAcc += dt;
  const updateCss = colorState.uiSyncAcc >= 0.065;
  if (updateCss) colorState.uiSyncAcc = 0;

  if (colorState.colorShift) {
    colorState.huePhase = (colorState.huePhase + dt * 34.0 * colorState.shiftSpeed) % 360;
    if (colorState.mode === "custom") {
      applyComputedColors(buildCustomPalette(colorState.customHex, brain.regions, colorState.huePhase), { updateCss });
    } else {
      const preset = PALETTE_PRESETS[currentPaletteId] || PALETTE_PRESETS.crimson;
      applyComputedColors(buildShiftedPreset(preset, colorState.huePhase), { updateCss });
    }
  } else if (colorState.gradShift) {
    colorState.gradPhase = (colorState.gradPhase + dt * 0.95 * colorState.shiftSpeed) % (Math.PI * 2);
    colorState.huePhase = (colorState.huePhase + dt * 22.0 * colorState.shiftSpeed) % 360;
    applyComputedColors(
      buildGradientPalette(colorState.gradA, colorState.gradB, brain.regions, {
        phase: colorState.gradPhase,
        hueShiftDeg: colorState.huePhase,
      }),
      { updateCss }
    );
  }
}

function bindHexInput(textEl, pickerEl, onValid) {
  if (!textEl || !pickerEl) return;
  pickerEl.addEventListener("input", () => {
    textEl.value = pickerEl.value;
    textEl.closest(".color-field")?.classList.remove("invalid");
    onValid(pickerEl.value);
  });
  textEl.addEventListener("input", () => {
    const raw = textEl.value.trim();
    const norm = normalizeHex(raw);
    if (norm) {
      pickerEl.value = norm;
      textEl.closest(".color-field")?.classList.remove("invalid");
      onValid(norm);
    } else if (raw.replace(/^#/, "").length >= 6) {
      textEl.closest(".color-field")?.classList.add("invalid");
    }
  });
  textEl.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      const norm = normalizeHex(textEl.value);
      if (norm) {
        textEl.value = norm;
        pickerEl.value = norm;
        textEl.closest(".color-field")?.classList.remove("invalid");
        onValid(norm);
      } else {
        textEl.closest(".color-field")?.classList.add("invalid");
      }
      textEl.blur();
    }
  });
  textEl.addEventListener("blur", () => {
    const norm = normalizeHex(textEl.value);
    if (!norm) textEl.closest(".color-field")?.classList.add("invalid");
  });
}

if (paletteRow) {
  Object.entries(PALETTE_PRESETS).forEach(([id, preset]) => {
    const btn = document.createElement("button");
    btn.className = "swatch";
    btn.dataset.palette = id;
    btn.title = preset.label;
    btn.setAttribute("aria-label", `${preset.label} color palette`);
    btn.style.background = preset.swatch;
    btn.onclick = () => applyPalettePreset(id, { persist: true });
    paletteRow.appendChild(btn);
  });
}

if (btnColorLab && colorPanel) {
  btnColorLab.onclick = () => {
    const opening = colorPanel.hidden;
    colorPanel.hidden = !opening;
    if (opening && tunePanel) tunePanel.hidden = true;
    syncColorUi();
    syncTuneUi();
  };
}
if (btnTuneLab && tunePanel) {
  btnTuneLab.onclick = () => {
    const opening = tunePanel.hidden;
    tunePanel.hidden = !opening;
    if (opening && colorPanel) colorPanel.hidden = true;
    syncColorUi();
    syncTuneUi();
  };
}
$("#color-close")?.addEventListener("click", () => {
  if (colorPanel) colorPanel.hidden = true;
  syncColorUi();
});
$("#tune-close")?.addEventListener("click", () => {
  if (tunePanel) tunePanel.hidden = true;
  syncTuneUi();
});
for (const c of TUNE_CONTROLS) {
  const inp = document.getElementById(c.id);
  inp?.addEventListener("input", () => {
    tuneState[c.key] = parseFloat(inp.value);
    applyTune();
    syncTuneUi();
  });
}
document.querySelectorAll("[data-layer]").forEach((btn) => {
  btn.addEventListener("click", () => {
    const k = btn.dataset.layer;
    tuneState.layers[k] = !tuneState.layers[k];
    applyTune();
    syncTuneUi();
  });
});
$("#tune-random")?.addEventListener("click", randomizePlayground);
$("#tune-reset")?.addEventListener("click", resetTune);
$("#tune-default")?.addEventListener("click", () => {
  resetTune();
  applyPalettePreset("crimson", { persist: false });
  setPresetView("hero", false);
});
btnModeCustom?.addEventListener("click", () => setCustomColor(hexPrimary?.value || colorState.customHex));
btnModeGradient?.addEventListener("click", () => setGradient(hexGradA?.value || colorState.gradA, hexGradB?.value || colorState.gradB));
btnColorShift?.addEventListener("click", () => setColorShift(!colorState.colorShift));
btnPanelColorShift?.addEventListener("click", () => setColorShift(!colorState.colorShift));
btnGradShift?.addEventListener("click", () => setGradientShift(!colorState.gradShift));
btnPanelGradShift?.addEventListener("click", () => setGradientShift(!colorState.gradShift));
shiftSpeedInput?.addEventListener("input", () => {
  colorState.shiftSpeed = clamp(parseFloat(shiftSpeedInput.value) || 1.0, 0.2, 3.0);
  syncColorUi();
});
bindHexInput(hexPrimary, pickPrimary, (norm) => setCustomColor(norm));
bindHexInput(hexGradA, pickGradA, (norm) => setGradient(norm, colorState.gradB));
bindHexInput(hexGradB, pickGradB, (norm) => setGradient(colorState.gradA, norm));

try {
  const saved = localStorage.getItem("nyx-polybrain-palette");
  applyPalettePreset(saved && PALETTE_PRESETS[saved] ? saved : "crimson", { persist: true });
} catch {
  applyPalettePreset("crimson", { persist: false });
}

let cinema = false;
applyTune();
syncTuneUi();
const btnCinema = $("#btn-cinema");
if (btnCinema) {
  btnCinema.onclick = function () {
    cinema = !cinema;
    orbit.autoDrift = !cinema;
    this.classList.toggle("on", cinema);
  };
}
$("#btn-reset").onclick = () => { cinema = false; btnCinema?.classList.remove("on"); setPresetView("hero", false); };
const btnPulse = $("#btn-pulse");
if (btnPulse) btnPulse.onclick = () => controller.triggerCascade(selectedId || "conversational");

/* ---------- POINTER ORBIT / PAN / PINCH / PICKING ---------- */

const raycaster = new THREE.Raycaster();
const ndc = new THREE.Vector2();
const ptrs = new Map();
let dragMode = null; // "orbit" | "pan" | null
let lastX = 0;
let lastY = 0;
let downX = 0;
let downY = 0;
let movedDist = 0;
let pinchDist0 = 0;
let pinchZoom0 = 1;

function pickRegion(clientX, clientY) {
  ndc.set((clientX / W) * 2 - 1, -(clientY / H) * 2 + 1);
  raycaster.setFromCamera(ndc, cam);
  const hits = raycaster.intersectObjects(brain.hitMeshes, false);
  return hits.length > 0 ? hits[0].object.userData.regionId : null;
}

canvas.addEventListener("contextmenu", (e) => e.preventDefault());

canvas.addEventListener("pointerdown", (e) => {
  canvas.setPointerCapture(e.pointerId);
  ptrs.set(e.pointerId, { x: e.clientX, y: e.clientY });
  if (ptrs.size === 1) {
    dragMode = e.button === 2 || e.shiftKey ? "pan" : "orbit";
    lastX = downX = e.clientX;
    lastY = downY = e.clientY;
    movedDist = 0;
  } else if (ptrs.size === 2) {
    const [a, b] = [...ptrs.values()];
    pinchDist0 = Math.hypot(a.x - b.x, a.y - b.y) || 1;
    pinchZoom0 = orbit.goalDist;
    dragMode = null;
  }
});

canvas.addEventListener("pointermove", (e) => {
  if (!ptrs.has(e.pointerId)) {
    hoveredId = pickRegion(e.clientX, e.clientY);
    canvas.classList.toggle("hovering", Boolean(hoveredId));
    return;
  }
  ptrs.set(e.pointerId, { x: e.clientX, y: e.clientY });
  if (ptrs.size === 2) {
    const [a, b] = [...ptrs.values()];
    const d = Math.hypot(a.x - b.x, a.y - b.y);
    if (pinchDist0 > 8) orbit.goalDist = clamp(pinchZoom0 * (pinchDist0 / d), 1.4, 14.0);
    return;
  }
  const dx = e.clientX - lastX;
  const dy = e.clientY - lastY;
  lastX = e.clientX;
  lastY = e.clientY;
  movedDist += Math.hypot(dx, dy);

  if (dragMode === "orbit") {
    orbit.autoDrift = false;
    orbit.goalYaw -= dx * 0.0068;
    orbit.goalPitch = clamp(orbit.goalPitch + dy * 0.0062, -1.52, 1.52);
    document.querySelectorAll("[data-view]").forEach((b) => b.classList.remove("on"));
  } else if (dragMode === "pan") {
    orbit.autoDrift = false;
    const scale = orbit.dist * 0.0014;
    const right = new THREE.Vector3().setFromMatrixColumn(cam.matrix, 0);
    const up = new THREE.Vector3().setFromMatrixColumn(cam.matrix, 1);
    orbit.goalTarget.addScaledVector(right, -dx * scale).addScaledVector(up, dy * scale);
  }
});

function onPointerEnd(e) {
  if (ptrs.size === 1 && movedDist < 6 && Math.hypot(e.clientX - downX, e.clientY - downY) < 6 && e.button === 0) {
    const hit = pickRegion(e.clientX, e.clientY);
    if (hit) focusRegion(hit);
  }
  ptrs.delete(e.pointerId);
  if (ptrs.size < 2) dragMode = null;
}
canvas.addEventListener("pointerup", onPointerEnd);
canvas.addEventListener("pointercancel", onPointerEnd);

canvas.addEventListener("wheel", (e) => {
  e.preventDefault();
  const factor = Math.exp(e.deltaY * 0.0011);
  orbit.goalDist = clamp(orbit.goalDist * factor, 1.4, 14.0);
}, { passive: false });

canvas.addEventListener("dblclick", () => setPresetView("hero", false));

addEventListener("keydown", (e) => {
  if (e.target && /^(INPUT|TEXTAREA)$/.test(e.target.tagName) && e.key !== "Escape") return;
  if (e.key === "Escape") {
    selectedId = null;
    inspector.hidden = true;
    mapDrawer.hidden = true;
    if (colorPanel) colorPanel.hidden = true;
    if (tunePanel) tunePanel.hidden = true;
    $("#btn-map").classList.remove("on");
    $("#btn-map").setAttribute("aria-expanded", "false");
    syncMapButtons();
    syncColorUi();
    syncTuneUi();
  } else if (e.key === " ") {
    e.preventDefault();
    $("#btn-pause").click();
  } else if (e.key === "p" || e.key === "P") {
    controller.triggerCascade(selectedId || "conversational");
  } else if (e.key === "c" || e.key === "C") {
    btnCinema?.click();
  }
});

/* ---------- RESIZE ---------- */

let W = 1;
let H = 1;
function resize() {
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  W = window.innerWidth;
  H = window.innerHeight;
  renderer.setPixelRatio(dpr);
  renderer.setSize(W, H, false);
  const rw = Math.max(1, Math.round(W * dpr));
  const rh = Math.max(1, Math.round(H * dpr));
  trails.resize(rw, rh);
  cam.aspect = W / H;
  cam.updateProjectionMatrix();
}
addEventListener("resize", resize);
resize();
applyCamera();

/* ---------- RENDER LOOP ---------- */

let lastNow = performance.now();
let simTime = 0;

function frame(now) {
  requestAnimationFrame(frame);
  if (document.hidden) {
    lastNow = now;
    return;
  }
  const dt = Math.min((now - lastNow) / 1000, 0.08);
  lastNow = now;

  if (!paused) {
    const simDt = dt * tuneState.timeScale;
    simTime += simDt;
    sharedUniforms.uTime.value += simDt;
    sharedUniforms.uT.value += simDt * tuneState.spinScale * (controller.getState().activeMode === "synthesis" ? 1.35 : controller.getState().activeMode === "idle" ? 0.55 : 0.92);

    controller.update(simDt, simTime, selectedId, tuneState);
    updateDynamicColor(dt);
    brain.pathways.updatePackets(simDt, showAllPaths, controller.handleArrival);
    brain.arcs?.update(simDt);
    brain.motes?.update(simDt);

    // Subtle independent region breathing, sway & orbital drift (keeps overall brain silhouette exact).
    for (const r of brain.regions) {
      const sway = Math.sin(simTime * 0.42 + r.driftPhase) * r.driftAmp;
      r.group.position.set(
        r.basePos.x + sway * 0.7,
        r.basePos.y + Math.cos(simTime * 0.36 + r.driftPhase) * r.driftAmp,
        r.basePos.z + Math.sin(simTime * 0.28 + r.driftPhase * 1.3) * r.driftAmp * 0.5
      );
      // Internal sub-cluster rotations stay strictly inside the shader around each aCenter,
      // keeping bilateral hemispheres, cerebellum, and brainstem anatomically aligned.
      if (r.group.userData.coreGlow) {
        r.group.userData.coreGlow.lookAt(cam.position);
        r.group.userData.coreGlow.scale.setScalar(0.32 * (1 + r.energy * 0.18 + r.pulse * 0.22));
      }
    }

    if (cinema) {
      orbit.goalYaw += dt * 0.16;
      orbit.goalPitch = 0.22 * Math.sin(simTime * 0.21) + 0.12;
      orbit.goalDist = 5.35 + 0.45 * Math.sin(simTime * 0.14);
    } else if (orbit.autoDrift) {
      orbit.goalYaw += dt * 0.042;
      orbit.goalPitch = VIEW_PRESETS.hero.pitch + Math.sin(simTime * 0.22) * 0.045;
    }
  }

  // Smooth inertial camera interpolation.
  const k = Math.min(1, dt * 6.5);
  orbit.yaw += (orbit.goalYaw - orbit.yaw) * k;
  orbit.pitch += (orbit.goalPitch - orbit.pitch) * k;
  orbit.dist += (orbit.goalDist - orbit.dist) * k;
  orbit.target.lerp(orbit.goalTarget, k);
  applyCamera();

  trails.renderFrame(scene, cam);
  updateLabels();
}

// Initial seed pulses so the brain feels subtly alive on frame 1.
controller.setMode("auto");
controller.triggerCascade("conversational");
for (let i = 0; i < 5; i++) {
  controller.emitSignal({ from: "conversational", to: "coordinator", intensity: 1.0, speed: 0.80 });
  controller.emitSignal({ from: "memory", to: "conversational", intensity: 0.88, speed: 0.68 });
  controller.emitSignal({ from: "coordinator", to: "reasoning", intensity: 0.82, speed: 0.72 });
  controller.emitSignal({ from: "coordinator", to: "reflection", intensity: 0.82, speed: 0.72 });
}
requestAnimationFrame(frame);

/* ---------- PUBLIC INTEGRATION API (future Polybrain runtime hook) ---------- */

window.NYX_POLYBRAIN_VIS = {
  getState: () => controller.getState(),
  getStats: () => ({ ...brain.stats }),
  getArchitecture: () => ({ regions: REGIONS, pathways: PATHWAYS }),
  setMode: (mode) => controller.setMode(mode),
  setSourceLabel: (src) => controller.setSourceLabel(src),
  applyStateSnapshot: (snap) => controller.applyStateSnapshot(snap),
  emitSignal: (evt) => controller.emitSignal(evt),
  triggerWave: (originId, opts) => controller.triggerWave(originId, opts),
  triggerCascade: (originId) => controller.triggerCascade(originId),
  focusRegion,
  setPresetView,
  setLabelsVisible: (v) => { showLabels = Boolean(v); $("#btn-labels").classList.toggle("on", showLabels); },
  setAllPathsVisible: (v) => { showAllPaths = Boolean(v); $("#btn-paths").classList.toggle("on", showAllPaths); },
  setPaused: (v) => { paused = Boolean(v); $("#btn-pause").textContent = paused ? "Resume" : "Pause"; $("#btn-pause").classList.toggle("on", paused); },
  setTune,
  resetTune,
  restoreDefaults: () => {
    resetTune();
    applyPalettePreset("crimson", { persist: false });
    setPresetView("hero", false);
  },
  randomizePlayground,
  getTuneState: () => ({ ...tuneState, layers: { ...tuneState.layers } }),
  setPalettePreset: applyPalettePreset,
  setCustomColor,
  setGradient,
  setColorShift,
  setGradientShift,
  getColorState: () => ({
    ...colorState,
    savedPreset: savedPresetId,
    activePreset: currentPaletteId,
    persistent: colorState.mode === "preset" && !colorState.colorShift && !colorState.gradShift,
  }),
  getPalettes: () => Object.keys(PALETTE_PRESETS),
  getPalette: () => currentPaletteId,
  setPalette: ({ deep, highlight, core } = {}) => {
    if (deep) sharedUniforms.uC1.value.set(deep[0] / 255, deep[1] / 255, deep[2] / 255);
    if (highlight) sharedUniforms.uC2.value.set(highlight[0] / 255, highlight[1] / 255, highlight[2] / 255);
    if (core) sharedUniforms.uCol.value.set(core[0] / 255, core[1] / 255, core[2] / 255);
  },
  resetView: () => setPresetView("hero", false),
};
