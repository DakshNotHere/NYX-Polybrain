"use strict";

/**
 * Assembles the hierarchical, anatomically inspired NYX Polybrain constellation cosmos:
 *   - Per-region subtle color personality inside the dark crimson-ember-ruby-ivory family
 *   - Refactored LOW engine geometric motifs (dodecahedra, gimbals, combs, ribbons, helix)
 *   - Braided multi-fiber mind-map pathways with shimmering flow + travelling comet signals
 *   - Flowing sculptural cortical contour filaments tracing human brain curvature
 *   - Restrained soft volumetric crimson-wine interior dust sprites for 3D depth
 */

import {
  createRng,
  sampleCerebralPoints,
  sampleCerebellumPoints,
  sampleBrainstemPoints,
  cerebrumShellValue,
  TAU,
} from "./math.js";
import {
  LOW_PROFILE,
  createSegmentBuffer,
  emitPentagonCore,
  emitShellSegments,
  emitGimbals,
  emitCombs,
  emitRibbons,
  emitHelix,
  createNyxMaterials,
  createStarMaterial,
  PATH_VERTEX_SHADER,
  PATH_FRAGMENT_SHADER,
  FLOW_VERTEX_SHADER,
  FLOW_FRAGMENT_SHADER,
  SIGNAL_VERTEX_SHADER,
  SIGNAL_FRAGMENT_SHADER,
  NEBULA_VERTEX_SHADER,
  NEBULA_FRAGMENT_SHADER,
} from "./low-engine.js";
import { REGIONS, PATHWAYS, getSubWorldPos } from "./architecture.js";
import { BRAIN_SURFACE_POINTS, BRAIN_CONTOUR_LOOPS } from "./brain-contour.js";

const REGION_TINTS = {
  user:           [255, 212, 196],
  conversational: [255, 74, 52],
  coordinator:    [255, 118, 54],
  reasoning:      [230, 34, 62],
  reflection:     [206, 36, 98],
  research:       [188, 28, 78],
  planning:       [242, 68, 42],
  memory:         [178, 24, 64],
  intentions:     [224, 52, 34],
  scheduler:      [212, 38, 28],
};

function buildSubConstellation(rng, localCenter, radius, starCount, scaleVec, heroCount = 2) {
  const stars = [];
  for (let i = 0; i < starCount; i++) {
    const u = rng.dir();
    const r = radius * (i < heroCount ? rng.range(0.16, 0.56) : Math.pow(rng.next(), 0.56));
    const p = new THREE.Vector3(
      localCenter.x + u.x * r * scaleVec.x,
      localCenter.y + u.y * r * scaleVec.y,
      localCenter.z + u.z * r * scaleVec.z
    );
    const isHero = i < heroCount ? 1.0 : 0.0;
    const size = isHero ? rng.range(1.75, 2.55) : rng.range(0.68, 1.44);
    const br = isHero ? rng.range(1.25, 1.68) : rng.range(0.46, 1.12);
    stars.push({ p, size, br, seed: rng.next(), hero: isHero });
  }

  const lineVerts = [];
  const inTree = new Set([0]);
  while (inTree.size < stars.length) {
    let bestA = -1, bestB = -1, bestD = Infinity;
    for (const a of inTree) {
      for (let b = 0; b < stars.length; b++) {
        if (inTree.has(b)) continue;
        const d = stars[a].p.distanceTo(stars[b].p);
        if (d < bestD) { bestD = d; bestA = a; bestB = b; }
      }
    }
    if (bestB < 0) break;
    inTree.add(bestB);
    lineVerts.push(stars[bestA].p, stars[bestB].p);
  }

  const maxExtra = Math.max(1, Math.floor(starCount * 0.34));
  let added = 0;
  for (let a = 0; a < stars.length && added < maxExtra; a++) {
    for (let b = a + 1; b < stars.length && added < maxExtra; b++) {
      const d = stars[a].p.distanceTo(stars[b].p);
      if (d < radius * 0.54 && rng.chance(0.22)) {
        lineVerts.push(stars[a].p, stars[b].p);
        added++;
      }
    }
  }
  return { stars, lineVerts };
}

function packStars(starList, starMat) {
  const n = starList.length;
  const pos = new Float32Array(n * 3);
  const size = new Float32Array(n);
  const br = new Float32Array(n);
  const seed = new Float32Array(n);
  const hero = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    const s = starList[i];
    pos[i * 3] = s.p.x; pos[i * 3 + 1] = s.p.y; pos[i * 3 + 2] = s.p.z;
    size[i] = s.size; br[i] = s.br; seed[i] = s.seed; hero[i] = s.hero;
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  g.setAttribute("aSize", new THREE.BufferAttribute(size, 1));
  g.setAttribute("aBr", new THREE.BufferAttribute(br, 1));
  g.setAttribute("aSeed", new THREE.BufferAttribute(seed, 1));
  g.setAttribute("aHero", new THREE.BufferAttribute(hero, 1));
  const pts = new THREE.Points(g, starMat);
  pts.frustumCulled = false;
  return pts;
}

function packConstellationLines(pairs, sharedUniforms, localUniforms, alpha = 0.25, { waveResponse = 1.0, waveMotion = 0.0 } = {}) {
  const n = pairs.length;
  const pos = new Float32Array(n * 3);
  for (let i = 0; i < n; i++) {
    pos[i * 3] = pairs[i].x; pos[i * 3 + 1] = pairs[i].y; pos[i * 3 + 2] = pairs[i].z;
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  const mat = new THREE.ShaderMaterial({
    uniforms: {
      ...sharedUniforms,
      ...localUniforms,
      uAlpha: { value: alpha },
      uWaveResponse: { value: waveResponse },
      uWaveMotion: { value: waveMotion },
    },
    vertexShader: /* glsl */ `
      uniform float uTime, uPulse, uEn, uDepthNear, uDepthFar;
      uniform vec3 uWaveOrigin;
      uniform float uWaveRadius, uWaveWidth, uWaveAmp, uWaveResponse, uWaveMotion;
      varying float vD, vB, vWave;
      void main() {
        vec3 p = position * (1. + uPulse * .026);
        vec4 worldPos = modelMatrix * vec4(p, 1.);
        float wd = length(worldPos.xyz - uWaveOrigin) - uWaveRadius;
        float rawWave = exp(-(wd * wd) / max(0.01, uWaveWidth * uWaveWidth)) * uWaveAmp;
        worldPos.xyz += normalize(worldPos.xyz - uWaveOrigin + vec3(0.0001)) * rawWave * uWaveMotion;
        float wave = rawWave * uWaveResponse;
        vec4 mv = viewMatrix * worldPos;
        gl_Position = projectionMatrix * mv;
        vD = .14 + .86 * smoothstep(uDepthFar, uDepthNear, mv.z);
        vB = 0.45 + uEn * 0.95 + uPulse * 1.15 + wave * 1.5;
        vWave = wave;
      }
    `,
    fragmentShader: /* glsl */ `
      precision mediump float;
      uniform vec3 uC1, uC2, uCol, uTint;
      uniform float uAlpha, uDim;
      varying float vD, vB, vWave;
      void main() {
        vec3 base = mix(mix(uC1, uTint, 0.3), mix(uC2, uTint, 0.2), clamp(vB * 0.62, 0., 1.));
        vec3 col = mix(base, uCol, clamp(vWave * 0.72, 0., 0.85));
        gl_FragColor = vec4(col * uAlpha * vB * vD * uDim, 1.);
      }
    `,
    transparent: true,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
    depthTest: false,
  });
  const lines = new THREE.LineSegments(g, mat);
  lines.frustumCulled = false;
  return lines;
}

function buildRegion(region, sharedUniforms, seedBase) {
  const rng = createRng(seedBase);
  const group = new THREE.Group();
  group.position.set(region.center[0], region.center[1], region.center[2]);
  group.name = `region:${region.id}`;

  const tint = REGION_TINTS[region.id] || [228, 30, 42];
  const mats = createNyxMaterials(sharedUniforms, {
    ptSize: region.id === "coordinator" ? LOW_PROFILE.basePointSize : 4.4,
    depthNear: -2.0,
    depthFar: -11.5,
    tint,
  });
  const starMat = createStarMaterial(sharedUniforms, mats.uniforms, region.id === "coordinator" ? 6.4 : 5.6);
  const buf = createSegmentBuffer(region.id === "coordinator" ? 4200 : 3200);
  const stars = [];
  const starLines = [];
  const hitRadius = region.id === "user" ? 0.18 : 0.64;

  const addSub = (sub, scaleArr = [1, 1, 1], starCount = 18, heroCount = 2) => {
    const c = new THREE.Vector3(sub.offset[0], sub.offset[1], sub.offset[2]);
    const sc = new THREE.Vector3(scaleArr[0], scaleArr[1], scaleArr[2]);
    const built = buildSubConstellation(rng, c, sub.radius, starCount, sc, heroCount);
    stars.push(...built.stars);
    starLines.push(...built.lineVerts);
    return c;
  };

  const put = buf.put;

  switch (region.geometry) {
    case "user_reticle": {
      // Subtle untethered anterior star-focus tucked quietly ahead of the frontal poles
      // (no protruding line or large reticle pulling away from the brain silhouette).
      const c = new THREE.Vector3();
      emitGimbals(put, rng, {
        center: c, count: 1, rMin: 0.09, rMax: 0.09, segs: 24, tracks: 1,
        tickEvery: 0, arcSpan: Math.PI * 0.85, axis: new THREE.Vector3(0, 0, 1),
        speedScale: 0.28, brScale: 0.52, gapProb: 0.58,
      });
      stars.push({ p: c, size: 1.55, br: 0.88, seed: rng.next(), hero: 0.4 });
      break;
    }

    case "coordinator_core": {
      const c = new THREE.Vector3();
      emitPentagonCore(put, rng, {
        center: c, rOuter: 0.28, rInner: 0.155,
        outerSteps: 10, innerSteps: 7, spokeSteps: 5, inlaySteps: 4, eqSteps: 10,
        speedScale: 0.90, brScale: 0.78,
      });
      emitGimbals(put, rng, {
        center: c, count: 4, rMin: 0.34, rMax: 0.50, segs: 74, tracks: 2,
        speedScale: 0.60, brScale: 0.70, gapProb: 0.46,
      });
      emitRibbons(put, rng, {
        center: c, count: 3, rMin: 0.44, rMax: 0.56, wires: 2, segs: 46,
        spanMin: 1.6, spanMax: 2.8, speedScale: -0.46, brScale: 0.68,
      });
      emitShellSegments(put, rng, {
        center: c, radii: [0.33, 0.46], count: 260, scale: new THREE.Vector3(1.12, 0.94, 1.12),
        speedScale: 0.65, brScale: 0.56,
      });
      addSub(region.subClusters[0], [1.15, 0.92, 1.15], 28, 4);

      const coreGlow = new THREE.Mesh(
        new THREE.PlaneGeometry(1, 1),
        new THREE.ShaderMaterial({
          uniforms: { ...sharedUniforms, ...mats.uniforms },
          vertexShader: "varying vec2 vU;void main(){vU=uv;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}",
          fragmentShader: /* glsl */ `
            precision mediump float;
            uniform vec3 uCol, uC2;
            uniform float uEn, uPulse, uDim;
            varying vec2 vU;
            void main() {
              float d = length(vU - .5) * 2.;
              float c = exp(-d * d * 26.) * .30 + exp(-d * d * 5.0) * .11;
              vec3 col = mix(vec3(1., .94, .88), mix(uCol, uC2, 0.45), smoothstep(0., .44, d));
              gl_FragColor = vec4(col * c * (0.30 + uEn * 0.72 + uPulse * 0.8) * uDim, 1.);
            }
          `,
          transparent: true,
          blending: THREE.AdditiveBlending,
          depthWrite: false,
          depthTest: false,
        })
      );
      coreGlow.scale.setScalar(0.36);
      group.add(coreGlow);
      group.userData.coreGlow = coreGlow;
      break;
    }

    case "frontal_dialogue": {
      region.subClusters.forEach((sub, idx) => {
        const c = addSub(sub, [0.95, 1.0, 1.12], 22, 3);
        emitPentagonCore(put, rng, {
          center: c, rOuter: 0.22, rInner: 0.125,
          includeFaceInlays: false, includeEquatorial: true,
          skipEdgeProb: 0.28, outerSteps: 7, innerSteps: 5, spokeSteps: 3, eqSteps: 7,
          speedScale: idx === 0 ? 1.18 : -1.12, brScale: 0.94,
          axOuter: new THREE.Vector3(idx === 0 ? -0.3 : 0.3, 0.9, 0.3).normalize(),
        });
        emitGimbals(put, rng, {
          center: c, count: 3, rMin: 0.26, rMax: 0.38, segs: 58, tracks: 1,
          arcSpan: Math.PI * 1.55, speedScale: 1.05, brScale: 0.82, gapProb: 0.46,
        });
        emitShellSegments(put, rng, {
          center: c, radii: [0.24, 0.37], count: 240, scale: new THREE.Vector3(0.95, 1.06, 1.20),
          speedScale: 0.92, brScale: 0.62,
        });
      });
      break;
    }

    case "reasoning_cages": {
      const mainC = addSub(region.subClusters[0], [0.96, 1.06, 1.18], 24, 3);
      const auxC = addSub(region.subClusters[1], [0.9, 0.96, 1.02], 16, 2);
      emitPentagonCore(put, rng, {
        center: mainC, rOuter: 0.25, rInner: 0.15,
        includeFaceInlays: true, skipFaceProb: 0.58, skipEdgeProb: 0.18,
        includeEquatorial: false, outerSteps: 8, innerSteps: 6, spokeSteps: 4, inlaySteps: 3,
        speedScale: 0.68, brScale: 0.98,
      });
      emitCombs(put, rng, {
        center: mainC, count: 6, rBaseMin: 0.25, rBaseMax: 0.37, rSpanMin: 0.05, rSpanMax: 0.12,
        aSpanMin: 0.45, aSpanMax: 0.96, speedScale: 0.60, brScale: 0.86,
      });
      emitGimbals(put, rng, {
        center: auxC, count: 3, rMin: 0.16, rMax: 0.25, segs: 46, tracks: 2,
        speedScale: -0.78, brScale: 0.78, gapProb: 0.48,
      });
      emitShellSegments(put, rng, {
        center: mainC, radii: [0.22, 0.35, 0.46], count: 320, scale: new THREE.Vector3(0.96, 0.96, 1.18),
        speedScale: 0.52, brScale: 0.58,
      });
      break;
    }

    case "reflection_shells": {
      const mainC = addSub(region.subClusters[0], [0.96, 1.06, 1.18], 24, 3);
      const auxC = addSub(region.subClusters[1], [0.9, 0.96, 1.02], 16, 2);
      emitShellSegments(put, rng, {
        center: mainC, radii: [0.16, 0.25, 0.35, 0.45], count: 480,
        scale: new THREE.Vector3(0.96, 0.98, 1.18), speedScale: 0.74, brScale: 0.80,
      });
      emitGimbals(put, rng, {
        center: mainC, count: 4, rMin: 0.20, rMax: 0.41, segs: 62, tracks: 2,
        arcSpan: Math.PI * 1.48, speedScale: -0.72, brScale: 0.92, gapProb: 0.44,
      });
      emitRibbons(put, rng, {
        center: mainC, count: 4, rMin: 0.24, rMax: 0.42, wires: 2, segs: 42,
        spanMin: 1.5, spanMax: 2.9, speedScale: 0.58, brScale: 0.82,
      });
      emitPentagonCore(put, rng, {
        center: auxC, rOuter: 0.17, rInner: 0.0, includeInner: false, includeSpokes: false,
        includeFaceInlays: false, includeEquatorial: false, skipEdgeProb: 0.42,
        outerSteps: 6, speedScale: -0.88, brScale: 0.86,
      });
      break;
    }

    case "research_ribbons": {
      region.subClusters.forEach((sub, idx) => {
        const isCrest = idx === 2;
        const c = addSub(sub, isCrest ? [1.2, 0.78, 0.96] : [1.0, 0.96, 1.18], isCrest ? 16 : 24, isCrest ? 2 : 3);
        emitRibbons(put, rng, {
          center: c, count: isCrest ? 3 : 6, rMin: isCrest ? 0.14 : 0.20, rMax: isCrest ? 0.26 : 0.43,
          wires: isCrest ? 2 : 3, segs: isCrest ? 36 : 48, spanMin: 1.4, spanMax: 3.3,
          speedScale: idx === 0 ? 0.56 : -0.52, brScale: isCrest ? 0.74 : 0.92,
          scale: new THREE.Vector3(0.95, 0.92, 1.2),
        });
        if (!isCrest) {
          emitGimbals(put, rng, {
            center: c, count: 3, rMin: 0.24, rMax: 0.39, segs: 54, tracks: 1,
            arcSpan: Math.PI * 1.35, speedScale: 0.48, brScale: 0.76, gapProb: 0.52,
          });
          emitShellSegments(put, rng, {
            center: c, radii: [0.22, 0.37], count: 230, scale: new THREE.Vector3(0.92, 0.92, 1.22),
            speedScale: 0.45, brScale: 0.56,
          });
        }
      });
      break;
    }

    case "planning_combs": {
      region.subClusters.forEach((sub, idx) => {
        const c = addSub(sub, [0.85, 0.85, 1.30], 18, 2);
        emitCombs(put, rng, {
          center: c, count: 6, rBaseMin: 0.17, rBaseMax: 0.30, rSpanMin: 0.04, rSpanMax: 0.10,
          aSpanMin: 0.55, aSpanMax: 1.32, axis: new THREE.Vector3(idx === 0 ? 0.82 : -0.82, 0.35, 0.42),
          axisJitter: 0.32, speedScale: idx === 0 ? 0.48 : -0.48, brScale: 0.88,
        });
        emitShellSegments(put, rng, {
          center: c, radii: [0.18, 0.30], count: 190, scale: new THREE.Vector3(0.8, 0.82, 1.32),
          speedScale: 0.44, brScale: 0.58,
        });
      });
      break;
    }

    case "memory_lattice": {
      region.subClusters.forEach((sub, idx) => {
        const c = addSub(sub, idx === 1 ? [1.28, 0.68, 1.05] : [1.08, 0.74, 1.18], idx === 1 ? 16 : 20, 2);
        emitShellSegments(put, rng, {
          center: c, radii: idx === 1 ? [0.16, 0.27] : [0.18, 0.29, 0.38],
          count: idx === 1 ? 200 : 280, scale: new THREE.Vector3(1.16, 0.68, 1.14),
          speedScale: 0.40, brScale: 0.72,
        });
        emitRibbons(put, rng, {
          center: c, count: 4, rMin: 0.18, rMax: 0.34, wires: 2, segs: 42,
          spanMin: 1.8, spanMax: 3.5, axis: new THREE.Vector3(0.15, 0.92, 0.35),
          axisJitter: 0.28, speedScale: idx === 0 ? 0.42 : -0.38, brScale: 0.82,
          scale: new THREE.Vector3(1.12, 0.66, 1.08),
        });
      });
      for (let k = 0; k < 18; k++) {
        const t = k / 17;
        const ang = (t - 0.5) * Math.PI * 0.96;
        const p = new THREE.Vector3(Math.sin(ang) * 0.60, Math.cos(ang) * 0.14 - 0.04, Math.sin(ang * 2) * 0.09);
        stars.push({ p, size: k % 4 === 0 ? 1.7 : 0.85, br: 0.95, seed: rng.next(), hero: k % 8 === 0 ? 1.0 : 0 });
      }
      break;
    }

    case "intentions_cerebellum": {
      region.subClusters.forEach((sub, idx) => {
        const isVermis = idx === 1;
        const c = addSub(sub, isVermis ? [0.72, 0.96, 1.0] : [1.20, 0.80, 0.88], isVermis ? 12 : 20, isVermis ? 1 : 2);
        emitGimbals(put, rng, {
          center: c, count: isVermis ? 3 : 6, rMin: isVermis ? 0.11 : 0.15, rMax: isVermis ? 0.22 : 0.36,
          segs: 48, tracks: 2, trackGap: 0.008, tickEvery: 4,
          axis: new THREE.Vector3(0.0, 1.0, 0.16), axisJitter: 0.10,
          speedScale: isVermis ? 0.32 : (idx === 0 ? 0.28 : -0.28),
          brScale: isVermis ? 0.78 : 0.92, gapProb: 0.34, ellipticity: 1.26,
        });
        if (!isVermis) {
          emitRibbons(put, rng, {
            center: c, count: 3, rMin: 0.16, rMax: 0.34, wires: 2, segs: 38,
            spanMin: 1.8, spanMax: 3.2, axis: new THREE.Vector3(0, 1, 0.22),
            axisJitter: 0.14, speedScale: idx === 0 ? -0.26 : 0.26, brScale: 0.82,
            scale: new THREE.Vector3(1.20, 0.74, 0.90),
          });
        }
      });
      break;
    }

    case "scheduler_brainstem": {
      const levels = [
        { y: 0.42, z: 0.14, r: 0.27, tracks: 2, br: 0.88 },
        { y: 0.31, z: 0.12, r: 0.29, tracks: 1, br: 0.78 },
        { y: 0.19, z: 0.12, r: 0.34, tracks: 2, br: 0.96 }, // upper pons
        { y: 0.08, z: 0.13, r: 0.36, tracks: 2, br: 1.00 }, // pons bulge (wider)
        { y: -0.04, z: 0.10, r: 0.32, tracks: 2, br: 0.92 },
        { y: -0.16, z: 0.05, r: 0.25, tracks: 1, br: 0.76 }, // upper medulla
        { y: -0.29, z: -0.01, r: 0.21, tracks: 2, br: 0.68 },
        { y: -0.43, z: -0.08, r: 0.17, tracks: 1, br: 0.56 }, // shorter tapered base
      ];
      const stemAxis = new THREE.Vector3(0, 0.96, 0.28).normalize();
      levels.forEach((lv, i) => {
        emitGimbals(put, rng, {
          center: new THREE.Vector3(0, lv.y, lv.z),
          count: 1, rMin: lv.r, rMax: lv.r, segs: 46, tracks: lv.tracks,
          trackGap: 0.009, tickEvery: 3, axis: stemAxis,
          speedScale: (i % 2 ? -1 : 1) * 0.44, brScale: lv.br, gapProb: 0.36,
        });
      });
      emitHelix(put, rng, { yTop: 0.42, yBot: -0.44, strands: 2, turns: 2.5, steps: 46, brScale: 0.94, speedScale: 0.36 });

      for (let side = 0; side < 4; side++) {
        const ang = (side / 4) * TAU + Math.PI * 0.25;
        const arcPts = [];
        for (let k = 0; k <= 8; k++) {
          const t = k / 8;
          const y = THREE.MathUtils.lerp(0.44, -0.44, t);
          const z = THREE.MathUtils.lerp(0.14, -0.08, t) + 0.07 * Math.exp(-Math.pow((t - 0.34) / 0.18, 2));
          const rad = THREE.MathUtils.lerp(0.27, 0.17, t) + 0.095 * Math.exp(-Math.pow((t - 0.34) / 0.18, 2));
          arcPts.push(new THREE.Vector3(Math.cos(ang) * rad, y, z + Math.sin(ang) * rad));
        }
        for (let k = 0; k < arcPts.length - 1; k++) {
          if (rng.chance(0.14)) continue;
          starLines.push(arcPts[k], arcPts[k + 1]);
        }
      }
      const spine = [];
      for (let k = 0; k < 14; k++) {
        const t = k / 13;
        const y = THREE.MathUtils.lerp(-0.46, 0.46, t);
        const z = THREE.MathUtils.lerp(-0.09, 0.15, t) + 0.06 * Math.exp(-Math.pow((t - 0.62) / 0.18, 2));
        const p = new THREE.Vector3(rng.gauss() * 0.025, y, z + rng.gauss() * 0.025);
        spine.push(p);
        stars.push({ p, size: k % 4 === 0 ? 1.75 : 0.92, br: 1.02, seed: rng.next(), hero: k === 8 ? 1.0 : 0 });
      }
      for (let k = 0; k < spine.length - 1; k++) starLines.push(spine[k], spine[k + 1]);
      region.subClusters.forEach((sub) => addSub(sub, [1.05, 0.85, 1.05], 8, 1));
      break;
    }
  }

  const built = buf.finalize(mats.lineMat, mats.ptMat);
  group.add(built.lines, built.points);
  if (stars.length > 0) group.add(packStars(stars, starMat));
  if (starLines.length > 0) group.add(packConstellationLines(starLines, sharedUniforms, mats.uniforms, 0.25));

  const hitMesh = new THREE.Mesh(
    new THREE.SphereGeometry(hitRadius, 12, 10),
    new THREE.MeshBasicMaterial({ visible: false })
  );
  hitMesh.userData.regionId = region.id;
  group.add(hitMesh);

  return {
    id: region.id,
    meta: region,
    group,
    hitMesh,
    uniforms: mats.uniforms,
    basePos: group.position.clone(),
    driftPhase: rng.range(0, TAU),
    driftAmp: region.id === "user" ? 0.012 : region.id === "coordinator" ? 0.008 : 0.018,
    segments: built.segments,
    stars: stars.length + built.vertices,
    energy: region.restEnergy,
    targetEnergy: region.restEnergy,
    pulse: 0,
    dim: 1.0,
    targetDim: 1.0,
  };
}

function buildCorticalFlowLines(rng, sharedUniforms, localUniforms) {
  const group = new THREE.Group();
  const makeFlow = (pts, alpha, seed, closed = true) => {
    const curve = new THREE.CatmullRomCurve3(pts, closed);
    const samples = closed ? Math.max(40, pts.length * 2) : 42;
    const sp = curve.getPoints(samples);
    const pos = new Float32Array((samples + 1) * 3);
    const tAttr = new Float32Array(samples + 1);
    const sAttr = new Float32Array(samples + 1);
    for (let i = 0; i <= samples; i++) {
      pos[i * 3] = sp[i].x; pos[i * 3 + 1] = sp[i].y; pos[i * 3 + 2] = sp[i].z;
      tAttr[i] = i / samples;
      sAttr[i] = seed;
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    geo.setAttribute("aT", new THREE.BufferAttribute(tAttr, 1));
    geo.setAttribute("aSeed", new THREE.BufferAttribute(sAttr, 1));
    const mat = new THREE.ShaderMaterial({
      uniforms: {
        ...sharedUniforms,
        ...localUniforms,
        uAlpha: { value: alpha },
        uWaveResponse: { value: 0.0 },
        uWaveMotion: { value: 0.085 },
      },
      vertexShader: FLOW_VERTEX_SHADER,
      fragmentShader: FLOW_FRAGMENT_SHADER,
      transparent: true,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      depthTest: false,
    });
    const line = new THREE.Line(geo, mat);
    line.frustumCulled = false;
    return { line, count: samples };
  };

  let segs = 0;
  // Exact real-mesh sagittal, axial, coronal & cerebellar silhouette loops (no solid mesh!).
  for (const loop of BRAIN_CONTOUR_LOOPS) {
    const pts = [];
    for (let i = 0; i < loop.length; i += 3) {
      pts.push(new THREE.Vector3(loop[i], loop[i + 1], loop[i + 2]));
    }
    if (pts.length < 8) continue;
    const alpha = rng.range(0.17, 0.28);
    const built = makeFlow(pts, alpha, rng.next(), true);
    group.add(built.line);
    segs += built.count;
  }
  return { group, segs };
}

/**
 * Smaller, dimmer sub-constellations tucked between major clusters along natural
 * cerebral curvature (frontal domes, parietal crowns, temporal flanks, occipital caps,
 * orbital bases, cerebellar shoulders) — suggesting volume without adding noise.
 */
function buildCurvatureSubConstellations(rng, sharedUniforms, localUniforms) {
  const sites = [
    // Superior frontal arch (bridging Conversational poles up toward Reasoning/Reflection)
    { pos: [-0.46, 0.66, 0.62], r: 0.19, n: 8, sc: [0.95, 0.85, 1.25], ring: true },
    { pos: [ 0.46, 0.66, 0.62], r: 0.19, n: 8, sc: [0.95, 0.85, 1.25], ring: true },
    // Parietal dorsal crown (framing the longitudinal fissure between Reasoning/Reflection & Research)
    { pos: [-0.52, 0.84, -0.44], r: 0.20, n: 9, sc: [1.05, 0.72, 1.15], ring: true },
    { pos: [ 0.52, 0.84, -0.44], r: 0.20, n: 9, sc: [1.05, 0.72, 1.15], ring: true },
    // Lateral parietal shoulders (rounding the left/right hemispheric width)
    { pos: [-1.02, 0.28, -0.18], r: 0.18, n: 7, sc: [0.75, 0.95, 1.22], ring: false },
    { pos: [ 1.02, 0.28, -0.18], r: 0.18, n: 7, sc: [0.75, 0.95, 1.22], ring: false },
    // Temporal ventral curves (between Planning, Memory, and lower Research)
    { pos: [-0.88, -0.32, -0.26], r: 0.17, n: 7, sc: [0.90, 0.70, 1.30], ring: true },
    { pos: [ 0.88, -0.32, -0.26], r: 0.17, n: 7, sc: [0.90, 0.70, 1.30], ring: true },
    // Occipital polar taper caps (behind Research, above Cerebellum)
    { pos: [-0.36, 0.28, -1.34], r: 0.17, n: 7, sc: [0.95, 0.85, 0.85], ring: true },
    { pos: [ 0.36, 0.28, -1.34], r: 0.17, n: 7, sc: [0.95, 0.85, 0.85], ring: true },
    // Fronto-orbital lower frontal curves
    { pos: [-0.52, -0.06, 1.04], r: 0.15, n: 6, sc: [0.90, 0.75, 1.10], ring: false },
    { pos: [ 0.52, -0.06, 1.04], r: 0.15, n: 6, sc: [0.90, 0.75, 1.10], ring: false },
    // Outer cerebellar-occipital junction shoulders
    { pos: [-0.66, -0.44, -1.04], r: 0.14, n: 6, sc: [1.10, 0.65, 0.90], ring: false },
    { pos: [ 0.66, -0.44, -1.04], r: 0.14, n: 6, sc: [1.10, 0.65, 0.90], ring: false },
  ];

  const group = new THREE.Group();
  group.name = "curvature-sub-constellations";
  const allStars = [];
  const allLines = [];
  const buf = createSegmentBuffer(900);
  const dimMats = createNyxMaterials(sharedUniforms, {
    ptSize: 3.1,
    depthNear: -2.0,
    depthFar: -12.0,
    tint: [198, 22, 46],
  });
  dimMats.uniforms.uEn = localUniforms.uEn;
  dimMats.uniforms.uDim = localUniforms.uDim;

  for (const s of sites) {
    const center = new THREE.Vector3(s.pos[0], s.pos[1], s.pos[2]);
    const built = buildSubConstellation(
      rng,
      center,
      s.r,
      s.n,
      new THREE.Vector3(s.sc[0], s.sc[1], s.sc[2]),
      1
    );
    // Keep strictly smaller & dimmer than the major clusters.
    built.stars.forEach((st) => {
      st.size *= 0.66;
      st.br *= 0.44;
      st.hero = 0.0;
    });
    allStars.push(...built.stars);
    allLines.push(...built.lineVerts);

    if (s.ring) {
      emitGimbals(buf.put, rng, {
        center, count: 1, rMin: s.r * 0.78, rMax: s.r * 0.78,
        segs: 26, tracks: 1, tickEvery: 0, arcSpan: Math.PI * 1.15,
        speedScale: 0.28, brScale: 0.42, gapProb: 0.56,
      });
    }
  }

  const starMat = createStarMaterial(sharedUniforms, localUniforms, 4.1);
  group.add(packStars(allStars, starMat));
  group.add(packConstellationLines(allLines, sharedUniforms, localUniforms, 0.14));
  const rings = buf.finalize(dimMats.lineMat, dimMats.ptMat);
  group.add(rings.lines, rings.points);

  return { group, segments: (allLines.length >> 1) + rings.segments, stars: allStars.length + rings.vertices };
}

function buildAnatomicalContext(sharedUniforms) {
  const rng = createRng(90421);
  const group = new THREE.Group();
  group.name = "anatomical-drift";

  const localUniforms = {
    uEn: { value: 0.34 },
    uPulse: { value: 0.0 },
    uDim: { value: 1.0 },
    uDepthNear: { value: -1.8 },
    uDepthFar: { value: -12.5 },
    uTint: { value: new THREE.Vector3(0.84, 0.14, 0.24) },
  };

  const stars = [];
  for (let i = 0; i < BRAIN_SURFACE_POINTS.length; i += 3) {
    const p = new THREE.Vector3(
      BRAIN_SURFACE_POINTS[i],
      BRAIN_SURFACE_POINTS[i + 1],
      BRAIN_SURFACE_POINTS[i + 2]
    );
    const isStem = p.y < -0.78 && p.z > -0.85;
    const isCblm = p.y < -0.35 && p.z < -0.60;
    const hero = rng.chance(0.032) ? 1.0 : 0.0;
    stars.push({
      p,
      size: hero ? rng.range(1.42, 1.88) : isStem ? rng.range(0.76, 1.24) : isCblm ? rng.range(0.76, 1.28) : rng.range(0.84, 1.46),
      br: hero ? rng.range(1.12, 1.45) : rng.range(0.78, 1.24),
      seed: rng.next(),
      hero,
    });
  }

  // Delicate outer constellation web connecting nearby reference-mesh surface stars
  // (spatial hash avoids O(N^2) work and respects the tight longitudinal fissure).
  const linePairs = [];
  const gCell = 0.28;
  const grid = new Map();
  for (let i = 0; i < stars.length; i++) {
    const p = stars[i].p;
    const key = `${Math.floor(p.x / gCell)},${Math.floor(p.y / gCell)},${Math.floor(p.z / gCell)}`;
    if (!grid.has(key)) grid.set(key, []);
    grid.get(key).push(i);
  }
  for (let i = 0; i < stars.length; i += 2) {
    const a = stars[i].p;
    const cx = Math.floor(a.x / gCell);
    const cy = Math.floor(a.y / gCell);
    const cz = Math.floor(a.z / gCell);
    let bestJ = -1;
    let bestD = 0.24;
    for (let dx = -1; dx <= 1; dx++) {
      for (let dy = -1; dy <= 1; dy++) {
        for (let dz = -1; dz <= 1; dz++) {
          const bucket = grid.get(`${cx + dx},${cy + dy},${cz + dz}`);
          if (!bucket) continue;
          for (const j of bucket) {
            if (j <= i) continue;
            const b = stars[j].p;
            // Respect the tight longitudinal fissure above the corpus callosum.
            if (Math.sign(a.x) !== Math.sign(b.x) && a.y > 0.25 && Math.abs(a.x) > 0.04 && Math.abs(b.x) > 0.04) continue;
            const d = a.distanceTo(b);
            if (d > 0.06 && d < bestD) { bestD = d; bestJ = j; }
          }
        }
      }
    }
    if (bestJ >= 0 && rng.chance(0.80)) linePairs.push(a, stars[bestJ].p);
  }

  for (let k = 0; k < 14; k++) {
    const z = THREE.MathUtils.lerp(-0.78, 0.86, k / 13);
    const yBase = 0.22 + 0.14 * Math.cos(z * 1.4);
    const width = 0.36 + 0.14 * Math.cos(z * 1.1);
    const curve = new THREE.QuadraticBezierCurve3(
      new THREE.Vector3(-width, yBase - 0.10, z),
      new THREE.Vector3(0, yBase + 0.22, z),
      new THREE.Vector3(width, yBase - 0.10, z)
    );
    const pts = curve.getPoints(10);
    for (let i = 0; i < pts.length - 1; i++) {
      if (rng.chance(0.24)) continue;
      linePairs.push(pts[i], pts[i + 1]);
    }
  }

  // Bright, vivid colored outer brain dots with minimal white blowout and pure physical pulse
  // (no bright flash when ignition waves sweep through).
  const starMat = createStarMaterial(sharedUniforms, localUniforms, 5.7, {
    whiteMix: 0.06,
    waveResponse: 0.0,
    waveMotion: 0.085,
  });
  const outerStars = packStars(stars, starMat);
  const outerLines = packConstellationLines(linePairs, sharedUniforms, localUniforms, 0.21, {
    waveResponse: 0.0,
    waveMotion: 0.085,
  });
  group.add(outerStars);
  group.add(outerLines);

  const flow = buildCorticalFlowLines(rng, sharedUniforms, localUniforms);
  group.add(flow.group);

  const subConst = buildCurvatureSubConstellations(rng, sharedUniforms, localUniforms);
  group.add(subConst.group);

  // Subtle dark crimson-wine volumetric atmosphere wisps nestled inside the lobes.
  const nebCount = 42;
  const nPos = new Float32Array(nebCount * 3);
  const nSize = new Float32Array(nebCount);
  const nAlpha = new Float32Array(nebCount);
  const nSeed = new Float32Array(nebCount);
  const nebSrc = sampleCerebralPoints(rng, nebCount - 8, { surfaceBias: 0.25 });
  const cblmNeb = sampleCerebellumPoints(rng, 6, { surfaceBias: 0.2 });
  const nebPts = [...nebSrc, ...cblmNeb, { pos: new THREE.Vector3(0, 0.36, 0.16) }, { pos: new THREE.Vector3(0, -0.78, -0.26) }];
  for (let i = 0; i < Math.min(nebCount, nebPts.length); i++) {
    const p = nebPts[i].pos;
    nPos[i * 3] = p.x; nPos[i * 3 + 1] = p.y; nPos[i * 3 + 2] = p.z;
    nSize[i] = i >= nebCount - 2 ? 170 : rng.range(95, 165);
    nAlpha[i] = i >= nebCount - 2 ? 0.085 : rng.range(0.035, 0.068);
    nSeed[i] = rng.next();
  }
  const nebGeo = new THREE.BufferGeometry();
  nebGeo.setAttribute("position", new THREE.BufferAttribute(nPos, 3));
  nebGeo.setAttribute("aSize", new THREE.BufferAttribute(nSize, 1));
  nebGeo.setAttribute("aAlpha", new THREE.BufferAttribute(nAlpha, 1));
  nebGeo.setAttribute("aSeed", new THREE.BufferAttribute(nSeed, 1));
  const nebMat = new THREE.ShaderMaterial({
    uniforms: { ...sharedUniforms, ...localUniforms },
    vertexShader: NEBULA_VERTEX_SHADER,
    fragmentShader: NEBULA_FRAGMENT_SHADER,
    transparent: true,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
    depthTest: false,
  });
  const nebPtsObj = new THREE.Points(nebGeo, nebMat);
  nebPtsObj.frustumCulled = false;
  group.add(nebPtsObj);

  const bgCount = 380;
  const bgPos = new Float32Array(bgCount * 3);
  const bgSize = new Float32Array(bgCount);
  const bgBr = new Float32Array(bgCount);
  const bgSeed = new Float32Array(bgCount);
  const bgHero = new Float32Array(bgCount);
  for (let i = 0; i < bgCount; i++) {
    const d = rng.dir().multiplyScalar(rng.range(14, 34));
    bgPos[i * 3] = d.x; bgPos[i * 3 + 1] = d.y; bgPos[i * 3 + 2] = d.z;
    bgSize[i] = rng.range(0.38, 1.08);
    bgBr[i] = rng.range(0.14, 0.44);
    bgSeed[i] = rng.next();
    bgHero[i] = rng.chance(0.06) ? 1.0 : 0.0;
  }
  const bgGeo = new THREE.BufferGeometry();
  bgGeo.setAttribute("position", new THREE.BufferAttribute(bgPos, 3));
  bgGeo.setAttribute("aSize", new THREE.BufferAttribute(bgSize, 1));
  bgGeo.setAttribute("aBr", new THREE.BufferAttribute(bgBr, 1));
  bgGeo.setAttribute("aSeed", new THREE.BufferAttribute(bgSeed, 1));
  bgGeo.setAttribute("aHero", new THREE.BufferAttribute(bgHero, 1));
  const bgMat = createStarMaterial(sharedUniforms, {
    uEn: { value: 0.08 }, uPulse: { value: 0.0 }, uDim: { value: 0.72 },
    uDepthNear: { value: -5.0 }, uDepthFar: { value: -40.0 },
    uTint: { value: new THREE.Vector3(0.95, 0.65, 0.68) },
  }, 4.0);
  const bgPoints = new THREE.Points(bgGeo, bgMat);
  bgPoints.frustumCulled = false;

  return {
    group,
    bgPoints,
    uniforms: localUniforms,
    outerStars,
    outerLines,
    flowGroup: flow.group,
    subConstGroup: subConst.group,
    nebula: nebPtsObj,
    segments: (linePairs.length >> 1) + flow.segs + subConst.segments,
    stars: stars.length + bgCount + subConst.stars,
  };
}

function buildPathwayNetwork(sharedUniforms) {
  const rng = createRng(55123);
  const group = new THREE.Group();
  group.name = "mindmap-pathways";
  const paths = [];

  for (const spec of PATHWAYS) {
    const pA = getSubWorldPos(spec.from, spec.fromSub);
    const pB = getSubWorldPos(spec.to, spec.toSub);
    const mid = pA.clone().add(pB).multiplyScalar(0.5);
    mid.x += spec.bend[0]; mid.y += spec.bend[1]; mid.z += spec.bend[2];

    const primaryCurve = new THREE.QuadraticBezierCurve3(pA, mid, pB);
    const uniforms = {
      uC1: sharedUniforms.uC1,
      uC2: sharedUniforms.uC2,
      uCol: sharedUniforms.uCol,
      uTime: sharedUniforms.uTime,
      uPulsePos: { value: -2.0 },
      uPulseWidth: { value: 0.14 },
      uPulseAmp: { value: 0.0 },
      uBaseAlpha: { value: spec.rest },
      uActivity: { value: 0.0 },
      uFlowSpeed: { value: spec.role === "dialogue" ? 4.2 : spec.role === "background" ? 2.4 : 3.2 },
      uPhase: { value: rng.range(0, TAU) },
      uReveal: { value: 1.0 },
      uDim: { value: 1.0 },
      uDepthNear: { value: -2.0 },
      uDepthFar: { value: -11.5 },
    };

    const mat = new THREE.ShaderMaterial({
      uniforms,
      vertexShader: PATH_VERTEX_SHADER,
      fragmentShader: PATH_FRAGMENT_SHADER,
      transparent: true,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      depthTest: false,
    });

    const fiberCurves = [primaryCurve];
    for (let f = 0; f < 2; f++) {
      const m2 = mid.clone().add(new THREE.Vector3(rng.gauss() * 0.085, rng.gauss() * 0.085, rng.gauss() * 0.085));
      fiberCurves.push(new THREE.QuadraticBezierCurve3(pA, m2, pB));
    }

    fiberCurves.forEach((curve) => {
      const sampleCount = 44;
      const pts = curve.getPoints(sampleCount);
      const pos = new Float32Array((sampleCount + 1) * 3);
      const tAttr = new Float32Array(sampleCount + 1);
      for (let i = 0; i <= sampleCount; i++) {
        pos[i * 3] = pts[i].x; pos[i * 3 + 1] = pts[i].y; pos[i * 3 + 2] = pts[i].z;
        tAttr[i] = i / sampleCount;
      }
      const geo = new THREE.BufferGeometry();
      geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
      geo.setAttribute("aT", new THREE.BufferAttribute(tAttr, 1));
      const line = new THREE.Line(geo, mat);
      line.frustumCulled = false;
      group.add(line);
    });

    paths.push({
      spec,
      curve: primaryCurve,
      uniforms,
      activity: 0,
      targetActivity: 0,
      pulseT: -2.0,
      pulseDir: 1,
      pulseSpeed: 0.85,
      pulseAmp: 0,
    });
  }

  const MAX_SIGNALS = 260;
  const sigPos = new Float32Array(MAX_SIGNALS * 3);
  const sigSize = new Float32Array(MAX_SIGNALS);
  const sigLife = new Float32Array(MAX_SIGNALS);
  const sigHot = new Float32Array(MAX_SIGNALS);
  const sigGeo = new THREE.BufferGeometry();
  sigGeo.setAttribute("position", new THREE.BufferAttribute(sigPos, 3));
  sigGeo.setAttribute("aSize", new THREE.BufferAttribute(sigSize, 1));
  sigGeo.setAttribute("aLife", new THREE.BufferAttribute(sigLife, 1));
  sigGeo.setAttribute("aHot", new THREE.BufferAttribute(sigHot, 1));

  const sigMat = new THREE.ShaderMaterial({
    uniforms: { uC2: sharedUniforms.uC2, uCol: sharedUniforms.uCol },
    vertexShader: SIGNAL_VERTEX_SHADER,
    fragmentShader: SIGNAL_FRAGMENT_SHADER,
    transparent: true,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
    depthTest: false,
  });
  const sigPoints = new THREE.Points(sigGeo, sigMat);
  sigPoints.frustumCulled = false;
  group.add(sigPoints);

  const activePackets = [];
  const tmp = new THREE.Vector3();

  const spawnPacket = (pathObj, { reverse = false, speed = 0.78, intensity = 1.0 } = {}) => {
    if (activePackets.length >= 48) activePackets.shift();
    activePackets.push({ path: pathObj, t: reverse ? 1.0 : 0.0, dir: reverse ? -1 : 1, speed, intensity });
    pathObj.pulseDir = reverse ? -1 : 1;
    pathObj.pulseT = reverse ? 1.0 : 0.0;
    pathObj.pulseSpeed = speed;
    pathObj.pulseAmp = Math.max(pathObj.pulseAmp, 0.95 * intensity);
  };

  const updatePackets = (dt, showAllPaths, onArrive) => {
    for (const p of paths) {
      p.activity += (p.targetActivity - p.activity) * Math.min(1, dt * 3.5);
      p.uniforms.uBaseAlpha.value = p.spec.rest * (showAllPaths ? 0.55 : 0.14) + p.activity * 0.24;
      p.uniforms.uActivity.value = p.activity;
      if (p.pulseAmp > 0.005) {
        p.pulseT += p.pulseDir * p.pulseSpeed * dt;
        p.pulseAmp *= Math.pow(0.28, dt);
        if (p.pulseT < -0.3 || p.pulseT > 1.3) p.pulseAmp *= 0.4;
      } else {
        p.pulseAmp = 0;
        p.pulseT = -2.0;
      }
      p.uniforms.uPulsePos.value = p.pulseT;
      p.uniforms.uPulseAmp.value = p.pulseAmp;
    }

    let cursor = 0;
    for (let i = activePackets.length - 1; i >= 0; i--) {
      const pk = activePackets[i];
      pk.t += pk.dir * pk.speed * dt;
      if (pk.t < 0 || pk.t > 1) {
        activePackets.splice(i, 1);
        onArrive?.(pk.dir > 0 ? pk.path.spec.to : pk.path.spec.from, pk.intensity);
        continue;
      }
      const edgeFade = Math.sin(pk.t * Math.PI);
      const trailCount = 5;
      for (let b = 0; b < trailCount && cursor < MAX_SIGNALS; b++) {
        const bt = pk.t - pk.dir * b * 0.022;
        if (bt < 0 || bt > 1) continue;
        pk.path.curve.getPoint(bt, tmp);
        sigPos[cursor * 3] = tmp.x; sigPos[cursor * 3 + 1] = tmp.y; sigPos[cursor * 3 + 2] = tmp.z;
        const fall = Math.pow(0.56, b);
        sigSize[cursor] = (b === 0 ? 12.8 : 7.6) * (0.7 + 0.35 * pk.intensity) * fall;
        sigLife[cursor] = (0.38 + 0.62 * edgeFade) * pk.intensity * fall;
        sigHot[cursor] = b === 0 ? 1.0 : 0.28 * fall;
        cursor++;
      }
    }
    for (let k = cursor; k < MAX_SIGNALS; k++) {
      sigLife[k] = 0;
      sigSize[k] = 0;
    }
    sigGeo.attributes.position.needsUpdate = true;
    sigGeo.attributes.aSize.needsUpdate = true;
    sigGeo.attributes.aLife.needsUpdate = true;
    sigGeo.attributes.aHot.needsUpdate = true;
  };

  return { group, paths, spawnPacket, updatePackets, activePackets };
}

/**
 * Outer celestial astrolabe rings (whisper-thin counter-rotating NYX//CORE gimbal arcs
 * far outside the brain silhouette — adds cinematic scale & orientation without clutter).
 */
function buildAstrolabeHalo(sharedUniforms) {
  const rng = createRng(77411);
  const group = new THREE.Group();
  group.name = "celestial-astrolabe";
  const localMats = createNyxMaterials(sharedUniforms, {
    ptSize: 2.6,
    depthNear: -2.5,
    depthFar: -15.0,
    tint: [190, 40, 56],
  });
  localMats.uniforms.uEn.value = 0.10;
  localMats.uniforms.uDim.value = 0.42;

  const buf = createSegmentBuffer(640);
  // Subtle equatorial tilted gyro ring.
  emitGimbals(buf.put, rng, {
    center: new THREE.Vector3(0, 0.05, -0.05),
    count: 1, rMin: 2.28, rMax: 2.28, segs: 120, tracks: 1,
    tickEvery: 5, arcSpan: Math.PI * 1.72,
    axis: new THREE.Vector3(0.18, 0.96, -0.22).normalize(),
    speedScale: 0.08, brScale: 0.56, gapProb: 0.52,
  });
  // Secondary inclined counter-rotating dashed ring.
  emitGimbals(buf.put, rng, {
    center: new THREE.Vector3(0, 0.05, -0.05),
    count: 1, rMin: 2.52, rMax: 2.52, segs: 108, tracks: 1,
    tickEvery: 9, arcSpan: Math.PI * 1.15,
    axis: new THREE.Vector3(-0.34, 0.84, 0.42).normalize(),
    speedScale: -0.055, brScale: 0.42, gapProb: 0.62,
  });
  const built = buf.finalize(localMats.lineMat, localMats.ptMat);
  group.add(built.lines, built.points);
  return { group, uniforms: localMats.uniforms, segments: built.segments, stars: built.vertices };
}

/**
 * Brief jagged bioluminescent synaptic arc flashes leaping between active regions
 * during cascades, synthesis, and reflection loops.
 */
function buildSynapticArcs(sharedUniforms) {
  const group = new THREE.Group();
  group.name = "synaptic-arcs";
  const MAX_ARCS = 6;
  const SEGMENTS = 16;
  const arcs = [];

  for (let i = 0; i < MAX_ARCS; i++) {
    const pos = new Float32Array((SEGMENTS + 1) * 3);
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    const mat = new THREE.LineBasicMaterial({
      color: 0xffffff,
      transparent: true,
      opacity: 0,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      depthTest: false,
    });
    const line = new THREE.Line(geo, mat);
    line.frustumCulled = false;
    group.add(line);
    arcs.push({ line, geo, mat, life: 0, maxLife: 0.45 });
  }

  let cursor = 0;
  const colorTmp = new THREE.Color();
  const fire = (pA, pB, intensity = 1.0) => {
    const a = arcs[cursor % MAX_ARCS];
    cursor++;
    const arr = a.geo.attributes.position.array;
    const mid = pA.clone().add(pB).multiplyScalar(0.5);
    mid.y += 0.14 + Math.random() * 0.22;
    const curve = new THREE.QuadraticBezierCurve3(pA, mid, pB);
    for (let k = 0; k <= SEGMENTS; k++) {
      const pt = curve.getPoint(k / SEGMENTS);
      const jitter = Math.sin((k / SEGMENTS) * Math.PI) * 0.085;
      arr[k * 3] = pt.x + (Math.random() - 0.5) * jitter;
      arr[k * 3 + 1] = pt.y + (Math.random() - 0.5) * jitter;
      arr[k * 3 + 2] = pt.z + (Math.random() - 0.5) * jitter;
    }
    a.geo.attributes.position.needsUpdate = true;
    a.maxLife = 0.28 + Math.random() * 0.26;
    a.life = a.maxLife * Math.min(1.2, intensity);
    const c = sharedUniforms.uCol.value;
    colorTmp.setRGB(
      Math.min(1, c.x * 0.65 + 0.55),
      Math.min(1, c.y * 0.65 + 0.55),
      Math.min(1, c.z * 0.65 + 0.55)
    );
    a.mat.color.copy(colorTmp);
  };

  const update = (dt) => {
    for (const a of arcs) {
      if (a.life <= 0) { a.mat.opacity = 0; continue; }
      a.life -= dt;
      const t = Math.max(0, a.life / a.maxLife);
      a.mat.opacity = t * t * 0.92;
    }
  };

  return { group, fire, update };
}

/**
 * Dynamic swirling ember motes released gently around active clusters.
 */
function buildSparkMotes(sharedUniforms) {
  const MAX = 140;
  const pos = new Float32Array(MAX * 3);
  const size = new Float32Array(MAX);
  const lifeArr = new Float32Array(MAX);
  const hot = new Float32Array(MAX);
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  geo.setAttribute("aSize", new THREE.BufferAttribute(size, 1));
  geo.setAttribute("aLife", new THREE.BufferAttribute(lifeArr, 1));
  geo.setAttribute("aHot", new THREE.BufferAttribute(hot, 1));

  const mat = new THREE.ShaderMaterial({
    uniforms: { uC2: sharedUniforms.uC2, uCol: sharedUniforms.uCol },
    vertexShader: SIGNAL_VERTEX_SHADER,
    fragmentShader: SIGNAL_FRAGMENT_SHADER,
    transparent: true,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
    depthTest: false,
  });
  const points = new THREE.Points(geo, mat);
  points.frustumCulled = false;

  const pool = Array.from({ length: MAX }, () => ({
    active: false, x: 0, y: 0, z: 0, vx: 0, vy: 0, vz: 0, age: 0, ttl: 1, sz: 4,
  }));
  let cursor = 0;

  const burst = (origin, count = 10, spread = 0.42) => {
    for (let i = 0; i < count; i++) {
      const m = pool[cursor % MAX];
      cursor++;
      const th = Math.random() * TAU;
      const ph = Math.acos(2 * Math.random() - 1);
      const sp = (0.12 + Math.random() * 0.34) * spread;
      m.active = true;
      m.x = origin.x + Math.sin(ph) * Math.cos(th) * 0.08;
      m.y = origin.y + Math.cos(ph) * 0.08;
      m.z = origin.z + Math.sin(ph) * Math.sin(th) * 0.08;
      m.vx = Math.sin(ph) * Math.cos(th) * sp;
      m.vy = Math.cos(ph) * sp + 0.05;
      m.vz = Math.sin(ph) * Math.sin(th) * sp;
      m.age = 0;
      m.ttl = 0.8 + Math.random() * 1.1;
      m.sz = 3.2 + Math.random() * 4.5;
    }
  };

  const update = (dt) => {
    for (let i = 0; i < MAX; i++) {
      const m = pool[i];
      if (!m.active) { lifeArr[i] = 0; size[i] = 0; continue; }
      m.age += dt;
      if (m.age >= m.ttl) { m.active = false; lifeArr[i] = 0; size[i] = 0; continue; }
      m.x += m.vx * dt; m.y += m.vy * dt; m.z += m.vz * dt;
      m.vx *= Math.pow(0.45, dt); m.vy *= Math.pow(0.45, dt); m.vz *= Math.pow(0.45, dt);
      const f = m.age / m.ttl;
      pos[i * 3] = m.x; pos[i * 3 + 1] = m.y; pos[i * 3 + 2] = m.z;
      size[i] = m.sz * (1 - f * 0.45);
      lifeArr[i] = Math.sin(f * Math.PI) * 0.85;
      hot[i] = (1 - f) * 0.72;
    }
    geo.attributes.position.needsUpdate = true;
    geo.attributes.aSize.needsUpdate = true;
    geo.attributes.aLife.needsUpdate = true;
    geo.attributes.aHot.needsUpdate = true;
  };

  return { points, burst, update };
}

export function buildPolybrain(sharedUniforms) {
  const root = new THREE.Group();
  root.name = "nyx-polybrain";

  const regions = [];
  const regionMap = {};
  const hitMeshes = [];
  let totalSegments = 0;
  let totalStars = 0;

  REGIONS.forEach((meta, idx) => {
    const r = buildRegion(meta, sharedUniforms, 1000 + idx * 317);
    root.add(r.group);
    regions.push(r);
    regionMap[meta.id] = r;
    hitMeshes.push(r.hitMesh);
    totalSegments += r.segments;
    totalStars += r.stars;
  });

  const anatomy = buildAnatomicalContext(sharedUniforms);
  root.add(anatomy.group);
  totalSegments += anatomy.segments;
  totalStars += anatomy.stars;

  const pathways = buildPathwayNetwork(sharedUniforms);
  root.add(pathways.group);

  const astrolabe = buildAstrolabeHalo(sharedUniforms);
  root.add(astrolabe.group);
  totalSegments += astrolabe.segments;
  totalStars += astrolabe.stars;

  const arcs = buildSynapticArcs(sharedUniforms);
  root.add(arcs.group);

  const motes = buildSparkMotes(sharedUniforms);
  root.add(motes.points);

  return {
    root,
    bgPoints: anatomy.bgPoints,
    anatomy,
    astrolabe,
    arcs,
    motes,
    regions,
    regionMap,
    hitMeshes,
    pathways,
    stats: {
      regions: regions.length,
      segments: totalSegments,
      stars: totalStars,
      pathways: pathways.paths.length,
    },
  };
}
