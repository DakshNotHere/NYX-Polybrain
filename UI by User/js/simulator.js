"use strict";

/**
 * Clearly labelled SIMULATED cognitive activity controller for NYX Polybrain,
 * driving GPU ignition wavefronts, multi-hop synaptic cascades, and clean live
 * runtime integration hooks.
 */

const SCENARIOS = {
  idle: {
    label: "Idle / Quiet",
    waveOrigin: "scheduler",
    wavePeriod: 9.0,
    regions: {
      user: 0.16, conversational: 0.22, coordinator: 0.28,
      reasoning: 0.14, reflection: 0.14, research: 0.13,
      planning: 0.12, memory: 0.20, intentions: 0.20, scheduler: 0.26,
    },
    pathWeights: {
      dialogue: 0.05, worker: 0.04, memory: 0.06,
      continuity: 0.12, background: 0.22, recall: 0.04,
      coordination: 0.02, commissure: 0.06,
    },
    emitRate: 0.75,
    allowedRoles: ["background", "continuity", "commissure"],
  },
  dialogue: {
    label: "Dialogue Turn",
    waveOrigin: "conversational",
    wavePeriod: 5.5,
    regions: {
      user: 0.90, conversational: 0.98, coordinator: 0.84,
      reasoning: 0.22, reflection: 0.24, research: 0.20,
      planning: 0.18, memory: 0.62, intentions: 0.26, scheduler: 0.24,
    },
    pathWeights: {
      dialogue: 0.96, worker: 0.12, memory: 0.20,
      continuity: 0.12, background: 0.14, recall: 0.88,
      coordination: 0.04, commissure: 0.68,
    },
    emitRate: 3.6,
    allowedRoles: ["dialogue", "recall", "commissure"],
  },
  investigation: {
    label: "Background Investigation",
    waveOrigin: "intentions",
    wavePeriod: 5.8,
    regions: {
      user: 0.14, conversational: 0.20, coordinator: 0.78,
      reasoning: 0.48, reflection: 0.40, research: 0.96,
      planning: 0.78, memory: 0.88, intentions: 0.92, scheduler: 0.90,
    },
    pathWeights: {
      dialogue: 0.04, worker: 0.74, memory: 0.90,
      continuity: 0.88, background: 0.96, recall: 0.22,
      coordination: 0.28, commissure: 0.56,
    },
    emitRate: 4.1,
    allowedRoles: ["worker", "memory", "continuity", "background", "commissure"],
  },
  synthesis: {
    label: "Coordinated Synthesis",
    waveOrigin: "coordinator",
    wavePeriod: 4.2,
    regions: {
      user: 0.42, conversational: 0.80, coordinator: 1.0,
      reasoning: 0.95, reflection: 0.92, research: 0.94,
      planning: 0.90, memory: 0.96, intentions: 0.76, scheduler: 0.70,
    },
    pathWeights: {
      dialogue: 0.62, worker: 0.98, memory: 0.96,
      continuity: 0.64, background: 0.58, recall: 0.84,
      coordination: 1.0, commissure: 0.96,
    },
    emitRate: 6.4,
    allowedRoles: ["dialogue", "worker", "memory", "continuity", "background", "recall", "coordination", "commissure"],
  },
  reflection: {
    label: "Reflection & Review Loop",
    waveOrigin: "reflection",
    wavePeriod: 5.2,
    regions: {
      user: 0.14, conversational: 0.22, coordinator: 0.82,
      reasoning: 0.92, reflection: 1.0, research: 0.42,
      planning: 0.36, memory: 0.82, intentions: 0.40, scheduler: 0.34,
    },
    pathWeights: {
      dialogue: 0.06, worker: 0.70, memory: 0.82,
      continuity: 0.26, background: 0.24, recall: 0.18,
      coordination: 1.0, commissure: 0.42,
    },
    emitRate: 3.6,
    allowedRoles: ["coordination", "worker", "memory"],
  },
};

const AUTO_SEQUENCE = [
  { mode: "dialogue", duration: 7.0 },
  { mode: "investigation", duration: 8.0 },
  { mode: "reflection", duration: 6.5 },
  { mode: "synthesis", duration: 7.0 },
  { mode: "idle", duration: 5.0 },
];

export function createPolybrainController(brain, sharedUniforms, onChange) {
  let source = "simulated";
  let requestedMode = "auto";
  let activeMode = "dialogue";
  let autoIndex = 0;
  let modeTimer = 0;
  let emitAcc = 0;
  let waveTimer = 0;
  let liveSnapshot = null;

  const wave = {
    origin: new THREE.Vector3(0, 0.42, 0.16),
    radius: -2.0,
    amp: 0.0,
    speed: 2.35,
    width: 0.42,
  };

  const triggerWave = (originId = "coordinator", { amp = 1.0, speed = 2.35, width = 0.44 } = {}) => {
    const r = brain.regionMap[originId];
    if (r) wave.origin.copy(r.group.position);
    wave.radius = 0.05;
    wave.amp = amp;
    wave.speed = speed;
    wave.width = width;
    if (r) r.pulse = Math.min(1.0, r.pulse + 0.55 * amp);
  };

  const emitSignal = ({ from, to, intensity = 1.0, speed = 0.82 } = {}) => {
    const matches = brain.pathways.paths.filter(
      (p) => (p.spec.from === from && p.spec.to === to) || (p.spec.bidir && p.spec.from === to && p.spec.to === from)
    );
    for (const p of matches) {
      const reverse = p.spec.from !== from;
      brain.pathways.spawnPacket(p, { reverse, speed, intensity });
      const tgt = brain.regionMap[to];
      if (tgt) tgt.pulse = Math.min(1.0, tgt.pulse + 0.40 * intensity);
    }
    return matches.length;
  };

  const triggerCascade = (originId = "conversational") => {
    triggerWave(originId, { amp: 1.25, speed: 2.65, width: 0.48 });
    const origRegion = brain.regionMap[originId];
    if (origRegion) brain.motes?.burst(origRegion.group.position, 18, 0.62);
    const outgoing = brain.pathways.paths.filter(
      (p) => p.spec.from === originId || (p.spec.bidir && p.spec.to === originId)
    );
    for (const p of outgoing) {
      const reverse = p.spec.from !== originId;
      brain.pathways.spawnPacket(p, { reverse, speed: 0.92 + Math.random() * 0.28, intensity: 1.2 });
      const targetId = reverse ? p.spec.from : p.spec.to;
      const tReg = brain.regionMap[targetId];
      if (origRegion && tReg && Math.random() < 0.72) {
        brain.arcs?.fire(origRegion.group.position, tReg.group.position, 1.15);
      }
    }
    if (originId !== "coordinator") {
      setTimeout(() => {
        const coord = brain.regionMap.coordinator;
        if (coord) brain.motes?.burst(coord.group.position, 14, 0.55);
        brain.pathways.paths
          .filter((p) => p.spec.from === "coordinator" || p.spec.to === "coordinator")
          .forEach((p) => {
            brain.pathways.spawnPacket(p, {
              reverse: p.spec.from !== "coordinator",
              speed: 0.86 + Math.random() * 0.25,
              intensity: 1.05,
            });
          });
      }, 360);
    }
  };

  const setSourceLabel = (next) => {
    source = next === "live" ? "live" : "simulated";
    onChange?.(getState());
  };

  const setMode = (mode) => {
    if (mode === "auto") {
      requestedMode = "auto";
      activeMode = AUTO_SEQUENCE[autoIndex].mode;
      modeTimer = 0;
      source = "simulated";
    } else if (SCENARIOS[mode]) {
      requestedMode = mode;
      activeMode = mode;
      modeTimer = 0;
      source = "simulated";
      liveSnapshot = null;
      triggerWave(SCENARIOS[mode].waveOrigin, { amp: mode === "idle" ? 0.45 : 1.0 });
    }
    onChange?.(getState());
  };

  const applyStateSnapshot = (snapshot) => {
    if (!snapshot || typeof snapshot !== "object") return;
    source = "live";
    liveSnapshot = snapshot;
    if (snapshot.mode && SCENARIOS[snapshot.mode]) activeMode = snapshot.mode;
    onChange?.(getState());
  };

  const getState = () => ({
    source,
    requestedMode,
    activeMode,
    label: source === "live" ? "Live runtime" : SCENARIOS[activeMode]?.label || activeMode,
  });

  const handleArrival = (regionId, intensity) => {
    const r = brain.regionMap[regionId];
    if (r) {
      r.pulse = Math.min(1.0, r.pulse + 0.30 * intensity);
      if (intensity > 0.72 && Math.random() < 0.42) {
        brain.motes?.burst(r.group.position, 5, 0.36);
      }
    }
    if (source === "simulated" && intensity > 0.85 && Math.random() < 0.28) {
      const sc = SCENARIOS[activeMode] || SCENARIOS.idle;
      const hops = brain.pathways.paths.filter(
        (p) => sc.allowedRoles.includes(p.spec.role) && (p.spec.from === regionId || (p.spec.bidir && p.spec.to === regionId))
      );
      if (hops.length > 0) {
        const next = hops[Math.floor(Math.random() * hops.length)];
        const rev = next.spec.from !== regionId;
        const dstId = rev ? next.spec.from : next.spec.to;
        const dst = brain.regionMap[dstId];
        if (r && dst && activeMode !== "idle" && Math.random() < 0.55) {
          brain.arcs?.fire(r.group.position, dst.group.position, intensity);
        }
        brain.pathways.spawnPacket(next, { reverse: rev, speed: 0.78, intensity: intensity * 0.65 });
      }
    }
  };

  const update = (dt, elapsed, selectedId, tune = null) => {
    const innerScale = tune?.innerDim ?? 1.0;
    const outerScale = tune?.outerDim ?? 1.0;
    const pathScale = tune?.pathDim ?? 1.0;
    if (source === "simulated" && requestedMode === "auto") {
      modeTimer += dt;
      if (modeTimer >= AUTO_SEQUENCE[autoIndex].duration) {
        modeTimer = 0;
        autoIndex = (autoIndex + 1) % AUTO_SEQUENCE.length;
        activeMode = AUTO_SEQUENCE[autoIndex].mode;
        triggerWave(SCENARIOS[activeMode].waveOrigin, { amp: activeMode === "idle" ? 0.5 : 1.05 });
        onChange?.(getState());
      }
    }

    const sc = SCENARIOS[activeMode] || SCENARIOS.idle;

    if (source === "simulated") {
      waveTimer += dt;
      if (waveTimer >= sc.wavePeriod) {
        waveTimer = 0;
        triggerWave(sc.waveOrigin, { amp: activeMode === "idle" ? 0.52 : activeMode === "synthesis" ? 1.15 : 0.92 });
      }
    }
    if (wave.amp > 0.005) {
      wave.radius += wave.speed * dt;
      wave.amp *= Math.pow(0.40, dt);
      if (wave.radius > 6.5) wave.amp = 0;
    }
    sharedUniforms.uWaveOrigin.value.copy(wave.origin);
    sharedUniforms.uWaveRadius.value = wave.radius;
    sharedUniforms.uWaveWidth.value = wave.width;
    sharedUniforms.uWaveAmp.value = wave.amp;

    for (const r of brain.regions) {
      const liveVal = liveSnapshot?.activeRegions?.[r.id];
      const baseTarget = source === "live" && liveVal !== undefined ? liveVal : (sc.regions[r.id] ?? r.meta.restEnergy);
      const subtleWave = 0.055 * Math.sin(elapsed * 1.15 + r.driftPhase);
      r.targetEnergy = Math.max(0.08, Math.min(1.0, baseTarget + subtleWave));

      if (selectedId) {
        const connected = brain.pathways.paths.some(
          (p) => (p.spec.from === selectedId && p.spec.to === r.id) || (p.spec.to === selectedId && p.spec.from === r.id)
        );
        r.targetDim = r.id === selectedId ? 1.28 : connected ? 0.72 : 0.22;
      } else {
        r.targetDim = 1.0;
      }

      r.energy += (r.targetEnergy - r.energy) * Math.min(1, dt * 2.8);
      r.pulse *= Math.pow(0.08, dt);
      r.dim += (r.targetDim - r.dim) * Math.min(1, dt * 4.5);

      r.uniforms.uEn.value = r.energy;
      r.uniforms.uPulse.value = r.pulse;
      r.uniforms.uDim.value = r.dim * innerScale;
    }

    const globalEn = activeMode === "synthesis" ? 0.48 : activeMode === "idle" ? 0.28 : 0.40;
    brain.anatomy.uniforms.uEn.value += (globalEn - brain.anatomy.uniforms.uEn.value) * Math.min(1, dt * 2.0);
    brain.anatomy.uniforms.uDim.value += (((selectedId ? 0.45 : 1.0) * outerScale) - brain.anatomy.uniforms.uDim.value) * Math.min(1, dt * 6.0);

    for (const p of brain.pathways.paths) {
      const liveW = liveSnapshot?.pathways?.[p.spec.id];
      p.targetActivity = source === "live" && liveW !== undefined ? liveW : (sc.pathWeights[p.spec.role] ?? 0.05);
      const basePathDim = selectedId ? ((p.spec.from === selectedId || p.spec.to === selectedId) ? 1.40 : 0.14) : 1.0;
      p.uniforms.uDim.value += ((basePathDim * pathScale) - p.uniforms.uDim.value) * Math.min(1, dt * 6.0);
    }

    if (source === "simulated") {
      emitAcc += dt * sc.emitRate;
      while (emitAcc >= 1.0) {
        emitAcc -= 1.0;
        const candidates = brain.pathways.paths.filter((p) => sc.allowedRoles.includes(p.spec.role));
        if (candidates.length > 0) {
          const p = candidates[Math.floor(Math.random() * candidates.length)];
          const reverse = p.spec.bidir ? Math.random() < 0.5 : false;
          const speed = p.spec.role === "dialogue" ? 0.98 : p.spec.role === "background" ? 0.64 : 0.78;
          brain.pathways.spawnPacket(p, { reverse, speed, intensity: 0.80 + Math.random() * 0.48 });
        }
      }
    }
  };

  return {
    getState,
    setMode,
    setSourceLabel,
    applyStateSnapshot,
    emitSignal,
    triggerWave,
    triggerCascade,
    handleArrival,
    update,
  };
}
