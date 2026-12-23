"use strict";

/**
 * Authoritative NYX Polybrain architectural map derived directly from the two
 * supplied mind maps:
 *   - Image 1: User <-> Conversational model <-> Cognitive coordinator ->
 *              {Reasoning, Reflection, Research} -> Shared memory & persistent intentions
 *   - Image 2: User <-> Conversational model <-> Cognitive coordinator <->
 *              {Reasoning, Reflection, Research, Planning} <-> Shared memory <->
 *              Persistent intentions -> Background scheduler -> Cognitive coordinator,
 *              plus direct Shared memory -> Conversational model return pathway.
 *
 * NOTE: Anatomical brain locations are a visual metaphor for distributed cognitive
 * architecture — NOT a claim of scientific equivalence to biological brain regions.
 */

export const REGIONS = [
  {
    id: "user",
    name: "User",
    role: "External dialogue partner",
    detail: "External anchor exchanging turns with the Conversational model (no rigid tether line; pulses arrive across open space).",
    metaphor: "Subtle untethered anterior star-focus just ahead of the frontal poles.",
    center: [0.0, 0.16, 1.52],
    focusDist: 2.0,
    restEnergy: 0.16,
    geometry: "user_reticle",
    subClusters: [
      { id: "user_anchor", offset: [0, 0, 0], radius: 0.08 },
    ],
  },
  {
    id: "conversational",
    name: "Conversational model",
    role: "Expression · Personality · Dialogue",
    detail: "Lightweight, low-latency bilateral dialogue region handling direct conversation and voice.",
    metaphor: "Bilateral frontal poles (visual metaphor only).",
    center: [0.0, 0.24, 0.88],
    focusDist: 2.5,
    restEnergy: 0.30,
    geometry: "frontal_dialogue",
    subClusters: [
      { id: "conv_left", offset: [-0.38, 0.02, 0.06], radius: 0.33 },
      { id: "conv_right", offset: [0.38, 0.02, 0.06], radius: 0.33 },
    ],
  },
  {
    id: "coordinator",
    name: "Cognitive coordinator",
    role: "Routing · Priorities · Shared state",
    detail: "Central orchestration hub coordinating dialogue, workers, scheduling, and unified identity.",
    metaphor: "Deep central-medial core bridging both hemispheres (visual metaphor only).",
    center: [0.0, 0.40, 0.12],
    focusDist: 2.3,
    restEnergy: 0.34,
    geometry: "coordinator_core",
    subClusters: [
      { id: "coord_hub", offset: [0, 0, 0], radius: 0.38 },
    ],
  },
  {
    id: "reasoning",
    name: "Reasoning",
    role: "Complex decisions",
    detail: "Structured analysis, hypothesis formation, and multi-step deduction.",
    metaphor: "Left dorsolateral parieto-frontal volume (visual metaphor only).",
    center: [-0.56, 0.54, -0.04],
    focusDist: 2.2,
    restEnergy: 0.20,
    geometry: "reasoning_cages",
    subClusters: [
      { id: "reason_main", offset: [0.02, 0.04, 0.06], radius: 0.32 },
      { id: "reason_aux", offset: [-0.18, -0.18, -0.18], radius: 0.20 },
    ],
  },
  {
    id: "reflection",
    name: "Reflection",
    role: "Independent thought & review",
    detail: "Critical self-review, counter-checking assumptions, and revising weak hypotheses.",
    metaphor: "Right dorsolateral parieto-frontal volume (visual metaphor only).",
    center: [0.56, 0.54, -0.04],
    focusDist: 2.2,
    restEnergy: 0.20,
    geometry: "reflection_shells",
    subClusters: [
      { id: "reflect_main", offset: [-0.02, 0.04, 0.06], radius: 0.32 },
      { id: "reflect_aux", offset: [0.18, -0.18, -0.18], radius: 0.20 },
    ],
  },
  {
    id: "research",
    name: "Research",
    role: "Knowledge synthesis",
    detail: "Broad retrieval, cross-referencing sources, and assembling grounded evidence.",
    metaphor: "Bilateral posterior occipital-parietal lobes (visual metaphor only).",
    center: [0.0, 0.34, -0.84],
    focusDist: 2.7,
    restEnergy: 0.18,
    geometry: "research_ribbons",
    subClusters: [
      { id: "res_left", offset: [-0.36, 0.04, -0.04], radius: 0.31 },
      { id: "res_right", offset: [0.36, 0.04, -0.04], radius: 0.31 },
      { id: "res_crest", offset: [0.0, 0.28, 0.16], radius: 0.18 },
    ],
  },
  {
    id: "planning",
    name: "Planning",
    role: "Execution structuring & sequencing",
    detail: "Translates synthesis and review into concrete, ordered, reversible steps.",
    metaphor: "Bilateral anterior-temporal flanks (visual metaphor only).",
    center: [0.0, -0.02, 0.32],
    focusDist: 2.6,
    restEnergy: 0.17,
    geometry: "planning_combs",
    subClusters: [
      { id: "plan_left", offset: [-0.66, -0.04, -0.02], radius: 0.25 },
      { id: "plan_right", offset: [0.66, -0.04, -0.02], radius: 0.25 },
    ],
  },
  {
    id: "memory",
    name: "Shared memory",
    role: "Contextual retrieval & shared state",
    detail: "Spans across regions to supply versioned evidence, turns, and context to workers and dialogue.",
    metaphor: "Deep bilateral ventro-medial arch bridging both hemispheres (visual metaphor only).",
    center: [0.0, -0.10, -0.16],
    focusDist: 2.6,
    restEnergy: 0.24,
    geometry: "memory_lattice",
    subClusters: [
      { id: "mem_left", offset: [-0.38, -0.06, -0.02], radius: 0.25 },
      { id: "mem_center", offset: [0.0, 0.02, 0.0], radius: 0.22 },
      { id: "mem_right", offset: [0.38, -0.06, -0.02], radius: 0.25 },
    ],
  },
  {
    id: "intentions",
    name: "Persistent intentions",
    role: "Ongoing goals & continuity",
    detail: "Holds unresolved recurring concerns, active priorities, and durable goals across sessions.",
    metaphor: "Bilobed cerebellum nestled beneath the occipital lobes (visual metaphor only).",
    center: [0.0, -0.46, -0.92],
    focusDist: 2.5,
    restEnergy: 0.22,
    geometry: "intentions_cerebellum",
    subClusters: [
      { id: "int_left", offset: [-0.35, -0.02, -0.04], radius: 0.27 },
      { id: "int_vermis", offset: [0.0, 0.03, 0.06], radius: 0.14 },
      { id: "int_right", offset: [0.35, -0.02, -0.04], radius: 0.27 },
    ],
  },
  {
    id: "scheduler",
    name: "Background scheduler",
    role: "Autonomous pacing & wake cycles",
    detail: "Dispatches durable background tasks, manages leases/retries, and feeds the coordinator.",
    metaphor: "Brainstem stack — midbrain, pons, and tapering medulla (visual metaphor only).",
    center: [0.0, -0.82, -0.50],
    focusDist: 2.4,
    restEnergy: 0.26,
    geometry: "scheduler_brainstem",
    subClusters: [
      { id: "sched_midbrain", offset: [0.0, 0.36, 0.10], radius: 0.21 },
      { id: "sched_pons", offset: [0.0, 0.08, 0.08], radius: 0.30 },
      { id: "sched_medulla", offset: [0.0, -0.26, -0.06], radius: 0.19 },
    ],
  },
];

export const REGION_BY_ID = Object.fromEntries(REGIONS.map((r) => [r.id, r]));

/**
 * Every directed relationship from the authoritative Polybrain mind map diagrams.
 * `bend` curves each fiber organically along the brain's internal white-matter aesthetic.
 */
export const PATHWAYS = [
  // User <-> Conversational model tether lines intentionally removed to preserve the pure brain silhouette.
  // Incoming dialogue energy still ripples into the frontal poles during Dialogue turns.

  // Conversational model <-> Cognitive coordinator
  { id: "conv_coord_l", from: "conversational", to: "coordinator", fromSub: "conv_left", toSub: "coord_hub", bidir: true, bend: [-0.14, 0.18, 0.10], rest: 0.20, role: "dialogue" },
  { id: "conv_coord_r", from: "conversational", to: "coordinator", fromSub: "conv_right", toSub: "coord_hub", bidir: true, bend: [0.14, 0.18, 0.10], rest: 0.20, role: "dialogue" },

  // Coordinator <-> 4 cognitive workers (Mind Map 2)
  { id: "coord_reason", from: "coordinator", to: "reasoning", fromSub: "coord_hub", toSub: "reason_main", bidir: true, bend: [-0.08, 0.24, 0.12], rest: 0.14, role: "worker" },
  { id: "coord_reflect", from: "coordinator", to: "reflection", fromSub: "coord_hub", toSub: "reflect_main", bidir: true, bend: [0.08, 0.24, 0.12], rest: 0.14, role: "worker" },
  { id: "coord_research_l", from: "coordinator", to: "research", fromSub: "coord_hub", toSub: "res_left", bidir: true, bend: [-0.22, 0.28, -0.05], rest: 0.13, role: "worker" },
  { id: "coord_research_r", from: "coordinator", to: "research", fromSub: "coord_hub", toSub: "res_right", bidir: true, bend: [0.22, 0.28, -0.05], rest: 0.13, role: "worker" },
  { id: "coord_plan_l", from: "coordinator", to: "planning", fromSub: "coord_hub", toSub: "plan_left", bidir: true, bend: [-0.28, 0.08, 0.18], rest: 0.12, role: "worker" },
  { id: "coord_plan_r", from: "coordinator", to: "planning", fromSub: "coord_hub", toSub: "plan_right", bidir: true, bend: [0.28, 0.08, 0.18], rest: 0.12, role: "worker" },

  // Workers <-> Shared memory
  { id: "reason_mem", from: "reasoning", to: "memory", fromSub: "reason_aux", toSub: "mem_left", bidir: true, bend: [-0.24, -0.02, -0.02], rest: 0.15, role: "memory" },
  { id: "reflect_mem", from: "reflection", to: "memory", fromSub: "reflect_aux", toSub: "mem_right", bidir: true, bend: [0.24, -0.02, -0.02], rest: 0.15, role: "memory" },
  { id: "research_mem_l", from: "research", to: "memory", fromSub: "res_left", toSub: "mem_left", bidir: true, bend: [-0.22, 0.04, 0.08], rest: 0.14, role: "memory" },
  { id: "research_mem_r", from: "research", to: "memory", fromSub: "res_right", toSub: "mem_right", bidir: true, bend: [0.22, 0.04, 0.08], rest: 0.14, role: "memory" },
  { id: "plan_mem_l", from: "planning", to: "memory", fromSub: "plan_left", toSub: "mem_left", bidir: true, bend: [-0.14, -0.14, 0.05], rest: 0.12, role: "memory" },
  { id: "plan_mem_r", from: "planning", to: "memory", fromSub: "plan_right", toSub: "mem_right", bidir: true, bend: [0.14, -0.14, 0.05], rest: 0.12, role: "memory" },

  // Shared memory <-> Persistent intentions (descending posterior-inferior tracts)
  { id: "mem_int_l", from: "memory", to: "intentions", fromSub: "mem_left", toSub: "int_left", bidir: true, bend: [-0.18, -0.08, -0.12], rest: 0.16, role: "continuity" },
  { id: "mem_int_r", from: "memory", to: "intentions", fromSub: "mem_right", toSub: "int_right", bidir: true, bend: [0.18, -0.08, -0.12], rest: 0.16, role: "continuity" },

  // Persistent intentions -> Background scheduler (cerebellar-pontine bridge)
  { id: "int_sched_l", from: "intentions", to: "scheduler", fromSub: "int_left", toSub: "sched_pons", bidir: false, bend: [-0.16, -0.08, 0.16], rest: 0.15, role: "background" },
  { id: "int_sched_r", from: "intentions", to: "scheduler", fromSub: "int_right", toSub: "sched_pons", bidir: false, bend: [0.16, -0.08, 0.16], rest: 0.15, role: "background" },

  // Background scheduler -> Cognitive coordinator (long ascending central/lateral feedback arc!)
  { id: "sched_coord_up", from: "scheduler", to: "coordinator", fromSub: "sched_midbrain", toSub: "coord_hub", bidir: false, bend: [0.0, 0.05, 0.24], rest: 0.18, role: "background" },
  { id: "sched_coord_arc", from: "scheduler", to: "coordinator", fromSub: "sched_pons", toSub: "coord_hub", bidir: false, bend: [0.38, 0.02, 0.28], rest: 0.10, role: "background" },

  // Shared memory -> Conversational model (direct sweeping recall arc on right/left flank!)
  { id: "mem_conv_l", from: "memory", to: "conversational", fromSub: "mem_left", toSub: "conv_left", bidir: false, bend: [-0.46, -0.12, 0.22], rest: 0.11, role: "recall" },
  { id: "mem_conv_r", from: "memory", to: "conversational", fromSub: "mem_right", toSub: "conv_right", bidir: false, bend: [0.46, -0.12, 0.22], rest: 0.11, role: "recall" },

  // Subtle bilateral & coordinated bridges (only brighten during active synthesis / reflection)
  { id: "reason_reflect_bridge", from: "reasoning", to: "reflection", fromSub: "reason_main", toSub: "reflect_main", bidir: true, bend: [0.0, 0.36, -0.04], rest: 0.04, role: "coordination" },
  { id: "conv_commissure", from: "conversational", to: "conversational", fromSub: "conv_left", toSub: "conv_right", bidir: true, bend: [0.0, 0.18, 0.16], rest: 0.08, role: "commissure" },
  { id: "res_commissure", from: "research", to: "research", fromSub: "res_left", toSub: "res_right", bidir: true, bend: [0.0, 0.20, -0.18], rest: 0.07, role: "commissure" },
  { id: "mem_bridge_lr", from: "memory", to: "memory", fromSub: "mem_left", toSub: "mem_right", bidir: true, bend: [0.0, 0.16, 0.08], rest: 0.10, role: "commissure" },
];

export function getSubWorldPos(regionId, subId) {
  const reg = REGION_BY_ID[regionId];
  const sub = reg.subClusters.find((s) => s.id === subId) || reg.subClusters[0];
  return new THREE.Vector3(
    reg.center[0] + sub.offset[0],
    reg.center[1] + sub.offset[1],
    reg.center[2] + sub.offset[2]
  );
}
