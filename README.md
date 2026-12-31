<div align="center">

<img src="docs/assets/nyx-banner.png" alt="NYX Polybrain — Local cognitive research prototype" width="100%">

<br/>

[![Offline checks](https://github.com/DakshNotHere/NYX-Polybrain/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/DakshNotHere/NYX-Polybrain/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/Python-3.12-242128?style=flat-square)
![Research prototype](https://img.shields.io/badge/status-research_prototype-a71e31?style=flat-square)
[![License: AGPL-3.0](https://img.shields.io/badge/license-AGPL--3.0-242128?style=flat-square)](LICENSE)

[Quick start](#quick-start) &nbsp;·&nbsp; [Architecture](#how-polybrain-works) &nbsp;·&nbsp; [Personality matrix](#256-trait-dynamic-personality-matrix) &nbsp;·&nbsp; [Progress & evidence](#progress-benchmarks-and-limits) &nbsp;·&nbsp; [Operator guide](docs/guide.md) &nbsp;·&nbsp; [Progress log](logs/README.md)

</div>

---

**NYX Polybrain** is a local AI research prototype. Separate workers can carry on a conversation, investigate a question and revise a conclusion when evidence changes. They share a persistent SQLite memory with full-text search.

| Parallel generation | Background cognition | Local verification |
| :--- | :--- | :--- |
| [**50/50** overlapping 4B and 14B trials](logs/2026-12-30-independent-workers.md) | [**1** question revisited after a forced exit](logs/2026-12-31-cognition.md) | [**473** offline tests passed](logs/2026-12-31-follow-ups.md) |

> [!TIP]
> **Try the new follow-ups** in the live profile. Ask NYX whether a habit implies a desire. Give it a minute to review its answer, then greet it in the same chat. If it has a new point, it can pick up the discussion. Expand **Sources** to inspect the evidence in either HUD.

The **demo** runs scripted replies through the real scheduler and storage without model downloads. The **live profile** uses local models through Ollama. [Read the latest development log](logs/2026-12-31-follow-ups.md).

---

## Interface showcase

<div align="center">
  <img src="docs/assets/nyx-brain-demo.gif" width="88%" alt="Animated real-time Three.js 3D constellation brain rotating inside the NYX Polybrain HUD using simulated demo events">
  <br/>
  <sub>Real-time WebGL constellation brain (<code>UI by User</code>, Three.js + custom GLSL) integrated into the default HUD. Shown running on <code>DEMO · SIMULATED</code> events.</sub>
</div>

<br/>

![NYX demo HUD with conversation panel on the left, crimson 3D constellation brain in the center, and runtime assignments inspector on the right](docs/assets/nyx-hud.jpg)

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/assets/nyx-hud_contradiction.jpg" alt="Contradiction demo showing chat turns, source pills, Inbox notification, and expanded provisional proposal">
      <br/>
      <sub><b>Contradiction → grounded proposal.</b> Synthetic battery logs exercise the real scheduler, source citations, and Inbox delivery under <code>demo</code> scripted replies.</sub>
    </td>
    <td width="50%" valign="top">
      <img src="docs/assets/nyx-hud_focus.jpg" alt="Full-bleed Focus mode displaying the rotating crimson 3D constellation brain with minimal glass controls">
      <br/>
      <sub><b>Focus mode.</b> Collapse Chat and Inspector to explore the anatomical constellation, camera presets, event paths, Color Lab, and Tune Lab.</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/assets/nyx-hud_personality.jpg" alt="Personality matrix dialog showing active revision, 256 traits, Philosophy domain, meaning bipolar slider, and baseline controls">
      <br/>
      <sub><b>Personality matrix manager.</b> Inspect all 256 bipolar axes, edit baselines or variability, lock traits, pin snapshots, and import or export JSON state.</sub>
    </td>
    <td width="50%" valign="top">
      <img src="docs/assets/nyx-hud-palettes.jpg" alt="Three-panel comparison of the 3D constellation brain in Crimson default, Cyan side profile, and Amber front profile">
      <br/>
      <sub><b>Live palette and angle controls.</b> Crimson default alongside Cyan side and Amber front profiles rendered directly in the HUD (custom colors stay unsaved).</sub>
    </td>
  </tr>
</table>

<sub>The redesigned 3D HUD is served at <code>/</code> (and <code>/hud</code> via the Windows launcher). The original interface remains available as a fallback at <code>/classic</code>.</sub>

---

## How Polybrain works

In the standard live multi-model profile, NYX assigns distinct cognitive roles rather than forcing one model call to speak, verify, and plan simultaneously. Every task runs under fenced SQLite leases, checkpoints, and RAM pressure thresholds so a foreground turn can interrupt background work cleanly and recover across restarts.

```mermaid
flowchart LR
  User["User turn"] --> Coord["Coordinator & Router"]
  Coord -->|"standard path"| Reason["Reasoning (14B brief)"]
  Reason --> Conv["Conversation (4B speaker)"]
  Conv --> User

  Coord -. "Turbo / Auto Turbo (exclusive)" .-> Turbo["Turbo (35B-A3B)"]
  Turbo -. "limit or unavailable" .-> Reason

  Conv -. "independent leases" .-> Research["Research (14B evidence)"]
  Conv -->|"post-exchange or 60s unanswered"| Review["Background Review"]
  Review --> Research
  Research --> Reflect["Reflection (14B proposal)"]
  Reflect --> Eval["Evaluation (critique)"]
  Eval --> Plan["Planning (next step)"]

  Research --> Store[("SQLite + FTS5 Store")]
  Plan --> Store
  Store --> Inbox["Inbox Proposal + Sources"]
  Inbox --> User

  Matrix["256-Trait Personality Matrix"] -. "8/10 chat cues" .-> Conv
  Matrix -. "4 role cues" .-> Reflect
```

| Role | Default live model | Responsibility |
| --- | --- | --- |
| **Reasoning** | `qwen3:14b` | Produces a short brief before the reply in the standard multi-model path. |
| **Conversation** | `qwen3.5:4b` | Fast speaker with thinking disabled, shaped by the active personality voice and cues. Expand **roles used** under any reply to inspect completed calls. |
| **Research** | `qwen3:14b` | Extracts source-grounded evidence. After a successful `nyx parallel` calibration trial, can overlap with 4B streaming reply generation. |
| **Reflection** | `qwen3:14b` | Reviews recent messages and checks an unanswered live reply once after 60 seconds. Worthwhile questions become persistent investigations. |
| **Evaluation & Planning** | `qwen3:14b` / `qwen4:35b-a3b` | Critiques proposals and schedules next steps. **Turbo** (manual or Auto Turbo on philosophical turns) routes selected work to a calibrated 35B model exclusively, falling back to 14B. |

Background work respects **Pause**, **Stop**, RAM high/low watermarks (88% / 82% in the measured host profile; 85% / 75% default), and daily allowances. Set `coordination = "single"` to skip extra dialogue passes.

---

## 256-trait dynamic personality matrix

<img src="docs/assets/nyx-architecture-matrix.svg" alt="NYX 256-Trait Dynamic Personality Matrix showing 16 domains by 16 bipolar axes and drift guards" width="100%">

- **Fixed schema, separate state:** [src/nyx/traits.py](src/nyx/traits.py) defines 16 domains × 16 bipolar axes (`−100` to `+100`). Neither the UI nor inference can invent ad-hoc axes. Original baselines stay immutable while live development tracks separately.
- **Role-scoped injection:** Ordinary dialogue receives up to **8** behavioral cues (2 Affect, 2 Voice, 2 Dialogue, 2 top remaining), philosophical dialogue up to **10**, and cognitive roles up to **4**. Analyzed profiles append compact `[key, score, variability]` tags; provisional provenance stays out of prompts.
- **Bounded drift and continuity:** Temporary mood (`±32`, 53% retention) and longer evidence trace (85% retention) dampen oscillation. For strong habitual traits (`|baseline| ≥ 65`), automatic learning stays within `±20` of baseline and momentary context within `±40`.
- **Owner control:** Score custom written descriptions locally with **Create & analyze** (no chat history required), lock individual axes, switch to **Manual** or **Off**, retain the original revision plus 12 snapshots, or export/import JSON state (configuration-only or full state).

Full mechanics, legacy reference notes, and recovery formats live in [docs/reports/personality.md](docs/reports/personality.md).

---

## Progress, benchmarks and limits

<img src="docs/assets/nyx-progress.svg" alt="36-goal weighted progress audit showing 65.6 percent overall completion and replication comparison of 28/30 versus 14/30 additional research checks" width="100%">

**[Log 003](logs/2026-12-31-cognition.md) estimates overall progress at 65.6%**, up from 58.6%. The category scores are P0 62%, P1 70%, P2 75% and P3 4.2%. These are engineering estimates.

Every figure below comes directly from the repository logs, test suite, and live experiment reports—along with what it does **not** prove.

| Check | Recorded result | Honest caveat |
| --- | --- | --- |
| **Offline test suite** | 473 tests passed, one live test deselected. Live trials ran separately. | Offline coverage cannot establish live conversational quality. |
| **Replication study** (`76a8617`) | **28/30** additional research checks vs **14/30** fixed model (`10/10` vs `6/10` complete, `8/10` vs `8/10` missing, **`10/10` vs `0/10` conflicting**) | Used synthetic documents and an earlier 9B config. Human quality and usefulness ratings remain deferred. |
| **Mean inference latency** | `5.748s` (NYX) vs `3.389s` (fixed model) — **`1.696×`**, above the `1.5×` target | Scenario-grouped 95% bootstrap diff: `2.190–2.526s` across 5 scenarios. |
| **Parallel generation** | [50/50 pairs](docs/reports/parallel-50.json) showed overlapping Ollama output. [Independent worker trial](logs/2026-12-30-independent-workers.md) recorded 1.148 s of research during speech. | One Windows host, 4B and 14B. Cache reloads cost 36 s across the benchmark. Packet timing cannot establish GPU kernel simultaneity. |
| **Personality stress test** | **95/95** strong traits retained direction across `1,000` simulated updates and `10` restarts | Stable numbers alone do not establish a natural, recognizable voice over months. |

### Implemented vs. experimental vs. open research

| Area | Status | Notes |
| --- | --- | --- |
| Local scheduler, SQLite + FTS5 memory, fenced leases, checkpoints & recovery | **Implemented** | Includes backup validation, v1 snapshot restore, chat creation/history/confirmed purge. |
| 3D constellation HUD, Focus mode, Color/Tune Labs, classic `/classic` fallback | **Implemented** | Real runtime events feed the brain; `SIM` preview stays explicitly labeled. |
| Windows desktop launcher (`NYX.exe`), Credential Manager DPAPI storage, tray menu | **Implemented** | Detects existing instances, auto-starts per-user Ollama if offline on `127.0.0.1:11566`, authenticated restart. |
| 256-trait personality matrix, local description scoring, locks, snapshots & JSON | **Implemented** | Long-term natural voice consistency needs longitudinal owner evaluation. |
| 4B + 14B overlapped generation & Auto Turbo 35B critique | **Experimental** | Qualified model runners can serve independent tasks. Turbo remains exclusive. |
| Persistent inquiry and belief revision | **Experimental** | [One live question](logs/2026-12-31-cognition.md) survived process loss, changed with new evidence and slept through duplicate evidence. Multi-day independent curiosity remains open. |
| OS control, desktop/app automation, voice, multimodal perception, smart-home | **Deferred / future** | Deliberately weighted at **2%** in the audit (`4.2%` complete); out of scope for the core prototype. |

---

## Quick start

With Git and [uv](https://docs.astral.sh/uv/) installed on Windows or Linux, start the demo without downloading model weights. The first sync installs locked dependencies and can provision Python 3.12.

```sh
git clone https://github.com/DakshNotHere/NYX-Polybrain.git
cd NYX-Polybrain
uv sync --locked --group dev
uv run nyx init --profile demo
uv run nyx doctor --profile demo
uv run nyx serve --profile demo --port 0
```

Open the loopback URL printed in the terminal and enter the single-use pairing code. The demo runs scripted replies through the real scheduler, storage, recovery, and 3D HUD. Closing the browser tab leaves the server running; press `Ctrl+C` in the terminal to stop it.

### Try a contradiction

1. Send **`The prototype battery lasted a long time.`**
2. Follow with **`The battery keeps failing after the update.`**
3. Watch **Intentions**, **Steps**, and **Reviews** in the Inspector. Once a proposal is ready, send **`Hi`** and inspect the cited sources in **Inbox**.

### Windows desktop & live local inference

- **Desktop launcher:** After `uv sync --locked`, open **`NYX.exe`** (or run `.\NYX.exe --profile live`). First launch asks for a local access code, optionally remembered via Windows Credential Manager (`.\NYX.exe --credentials` to update or clear it).
- **Live Ollama setup:** Follow [docs/guide.md](docs/guide.md) to run a dedicated local Ollama instance, configure `config.toml`, run `nyx suggest` and `nyx benchmark`, and calibrate `nyx parallel` before live trials.

### Replay checks and experiments

```sh
uv run pytest tests -m "not live"
uv run ruff check src tests eval
uv run mypy src
uv run nyx experiment --profile demo
```

---

## Development milestones

Reconstructed from the repository history (oldest → newest):

| Phase | Key commits | Milestone |
| --- | --- | --- |
| **Foundation** | `e73f19c` – `623a5cc` | Specification, locked Python 3.12 runtime, profile isolation, SQLite + FTS5 store, fenced leases, recovery snapshots, Ollama probes, and frozen synthetic eval splits. |
| **Replication & audits** | `bbc8ab7` – `f366b85` | Live paired experiment (`28/30` vs `14/30` additional checks), citation constraints, missed-reminder report, unsolicited-advice guard, and v1 snapshot restore. |
| **3D HUD & launcher** | `0e2472b` – `c899bff` | Owner-designed `UI by User` WebGL constellation brain integrated as the default `/hud` alongside `/classic`, plus Windows `NYX.exe` tray launcher with Credential Manager auth. |
| **Personality & Turbo** | `5726853` – `788e432` | 256-trait matrix persisted across roles, chat creation/history/purge, authenticated restart, local owner description scoring, 14B brief routing, and Turbo 35B path. |
| **Autonomy & overlap** | `7ceb30c` – `3442e71` | 60s unanswered reply self-review, Auto Turbo philosophical critiques, measured 4B/14B streaming overlap (`451–606 ms`), and strong-trait drift bounds. |
| **Independent workers** | `067c8bd` to `671574f` | Parallel model scheduling, measured contention and crash recovery. |
| **Persistent investigations** | `029c21a` | A live investigation resumed after forced exit and revised its finding after a correction. [18 calls and 9,121 tokens](docs/reports/agenda.json) over 135.48 seconds. |
| **Conversational follow-ups** | `403908c` | [Same-chat reflection](logs/2026-12-31-follow-ups.md), separate project reports and expandable citations in both HUDs. |

The latest recovery tags are `nyx-parallel-phase1` and `nyx-cognition-phase2`. Earlier checkpoints include `nyx-polybrain-pre-ui` (`0e2472b`) and `nyx-recovery-f366b85` (`f366b85`).

---

## Documentation map

| Area | Documents |
| --- | --- |
| **Usage & operations** | [Operator guide](docs/guide.md) · [Providers](docs/providers.md) · [Memory](docs/memory.md) · [API](docs/api.md) · [Recovery](docs/recovery.md) |
| **Architecture & design** | [Foundation specification](docs/NYX_POLYBRAIN_FOUNDATION.md) · [Implementation plan](docs/NYX_IMPLEMENTATION_PLAN.md) · [Development progress](docs/progress.md) |
| **Research & reports** | [Latest assessment (Log 003)](logs/2026-12-31-cognition.md) / [Original audit (Log 001)](logs/2026-12-30-polybrain-progress-audit.md) · [Replication study](docs/reports/replication.md) · [Personality matrix report](docs/reports/personality.md) · [Main audit](docs/reports/main-audit.md) · [R1 report](docs/reports/r1.md) · [Scorecard](docs/scorecard.md) · [Blind review](docs/review.md) · [Evaluation rubrics](eval/rubrics/README.md) |
| **Project & governance** | [Progress logs](logs/README.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Third-party notices](NOTICE.md) |

---

## Privacy, license and notices

- **Local-only boundary:** NYX binds to loopback (`127.0.0.1`), uses pairing/access codes, keeps demo/live data isolated under `NYX_HOME`, and grants file tools only to folders you explicitly approve. Never commit profiles, databases, exports, pairing codes, or backups. See [SECURITY.md](SECURITY.md).
- **Third-party notices:** See [NOTICE.md](NOTICE.md) for the bundled MIT-licensed Three.js library and CC BY 4.0 attribution for the sampled brain contour coordinates in `UI by User/js/brain-contour.js` (no external `.dae` / `.zip` mesh is redistributed in this repository).
- **License:** Licensed under the [GNU Affero General Public License v3.0 (AGPL-3.0)](LICENSE). See [NOTICE.md](NOTICE.md) for separate third-party notices.
