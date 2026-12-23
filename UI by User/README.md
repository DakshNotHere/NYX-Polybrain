# UI by User — Isolated 3D Visualization Experiment

> **Note for Codex / other agents:** Do not modify, wire up, import, or connect anything in this folder to the NYX Polybrain backend, API, HUD, build system, or tests until the user explicitly tells you to. Ignore this directory during repository tasks for now.

## What this is

An isolated, experimental real-time 3D visualization prototype for **NYX Polybrain**, refactored from the **LOW** graphics profile of the original `NYX//CORE` Three.js renderer.

- **Architecture reference:** Guided strictly by the two supplied NYX Polybrain mind maps (`User`, `Conversational model`, `Cognitive coordinator`, `Reasoning`, `Reflection`, `Research`, `Planning`, `Shared memory`, `Persistent intentions`, `Background scheduler` — with `Conversational model` as the front-facing expression/dialogue region and `Shared memory` acting as a central hub spanning multiple regions).
- **Anatomical metaphor:** Spatial distribution follows real human brain morphometric proportions (cerebral hemispheres, longitudinal fissure, frontal/parietal/temporal/occipital lobes, cerebellum, brainstem) without claiming scientific equivalence between software components and biological brain regions, and without any solid brain mesh or outer shell.
- **Simulation vs. live data:** Currently driven by a clearly labelled **simulated** cognitive activity controller. A clean integration interface (`window.NYX_POLYBRAIN_VIS` / `createPolybrainController`) is exposed so real runtime events can be connected later when the user chooses to.

## Contents

- `index.html` — Minimal standalone viewer with only lightweight inspection/simulation controls (no backend chat, telemetry, or Polybrain HUD).
- `styles.css` — Dark, restrained layout styling for the minimal overlay controls.
- `vendor/three.min.js` — Local Three.js r128 runtime bundle for offline use.
- `js/math.js` — Seeded PRNG, orthonormal basis helpers, and anatomical brain volumetric sampling math.
- `js/low-engine.js` — Refactored reusable **LOW** profile components extracted from the original `NYX//CORE` renderer (dodecahedral pentagonal core, fragmented edge emission, concentric shells, broken gimbals, radial combs, curved orbital ribbons, custom GLSL vertex/fragment shaders, additive blending, ping-pong trail fade target).
- `js/architecture.js` — Authoritative NYX Polybrain mind map graph, cluster metadata, sub-constellations, and directed communication pathways.
- `js/brain-builder.js` — Assembles the multi-scale hierarchical constellation brain (stars -> sub-constellations -> cognitive regions -> unified anatomical Polybrain volume), dynamic signal pathways, and faint anatomical drift stars.
- `js/simulator.js` — Clearly labelled simulated cognitive state machine (Idle / Resting, Dialogue, Background Investigation, Coordinated Synthesis, Reflection Loop) plus clean external event/state adapter API for future real runtime wiring.
- `js/app.js` — Three.js scene, camera orbit/zoom/pan/focus navigation, real-time shader animation, dynamic pathway pulsing, travelling luminous signals, raycast cluster picking, and minimal overlay UI.

## How to run

Open `index.html` via any local static server (required for ES modules), for example:

```powershell
python -m http.server 8090 --directory "UI by User"
```

Then open `http://127.0.0.1:8090/` in a WebGL-capable browser.

*(Three.js r128 is bundled locally in `vendor/three.min.js`, so the prototype runs completely offline with no external network requests.)*
