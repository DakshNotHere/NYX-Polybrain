# NYX dynamic personality matrix

## Using the manager

Open **Personalities** beside Turbo in either HUD. The selected row can be a preview. Only **Activate** changes the owner of new turns. Names may repeat, so the selector also shows a short instance ID. The three starting templates share NYX's identity. Examiner emphasizes testing claims and concise argument. Explorer favors possibilities, imagery and thought experiments. NYX balances curiosity, candor and continuity.

For a new profile, enter your own description and select **Create & analyze**. The local model scores 256 traits in four batches and estimates variability per domain. No chats are selected by default. You can optionally use selected chats instead. If the profile changes during analysis, the results cannot overwrite the newer revision. Review the preview before activating. NYX preserves the description and appends up to six relevant numeric cues in chat or three in a cognitive role.

Choose a domain and trait to see both behavioral poles, original and editable baselines, current value, temporary mood, accumulated signal and linked trait. Baseline controls what **Reset to baseline** will restore. Current controls what takes effect now. Initial and live variability and link weights are separately editable. Save before moving to another trait. Lock freezes an individual axis. Manual mode uses current values without automatic updates or context offsets. Off keeps the voice profile and omits matrix influence.

**Snapshot** pins the current revision in local history subject to the retention window. The original revision and most recent twelve subsequent snapshots are retained. Pre-edit checkpoints and automatic saves every twelve changed observations use the same window. Export important revisions for long-term storage. Restore creates a new revision without moving the revision counter backward.

- A full JSON export imports as an independent instance including learned values.
- Configuration only starts at the saved baselines. Development only restores into an instance with a matching configuration hash. To reconstruct separately, import the configuration, select the new instance, then import development.
- Recent history retains 64 individual updates. It records source, observation number, trait, previous and new value, variability and weighted signal. Exports contain profile text and state. Keep them private. They exclude chat transcripts, model weights and tool grants.
- When another task commits a change, an outdated edit returns a conflict. Refresh before retrying. Refresh discards the unsaved form after confirmation.

## Historical evidence and design decisions

The reference was inspected as data without running the archived client or server. In `public/assistant.js` lines 12–180 the archive defined 14 tendencies in four groups, parsed delimited numerical blocks, normalized old state and keyed browser storage by profile ID. Lines 391–541 handled manual settings, prompt scans and fallback. Lines 554–630 captured the turn owner, scored a mixture of user and assistant phrases, clipped changes to ±15, scaled by variability and limited distance from a moving baseline. Every third exchange it raised variability for divergence, reduced it near strongly held positions, moved the baseline 20% toward the runtime value and damped the remaining difference.

In `server.mjs` lines 138–225, 404–450 and 483–495, deterministic blocks took precedence over a local model classifier. Classification failure produced neutral defaults. Strong enough values became short directional cues at several intensity levels. `lib/store.mjs` stored profile settings via temporary files and rename. Browser state held development separately. The three supplied settings profiles were prose descriptions. Their prompts, assets, identifiers and device permissions were not installed.

NYX keeps the numerical scale, configurable variability, directional cues, periodic adaptation and turn ownership. It replaces moving baselines with immutable original snapshots, editable templates and separate development. Presets, explicit pole phrases and recognized historical numerical lines seed the matrix deterministically. Unknown legacy fields do not create axes. This is partial syntax compatibility, not a converter for an entire old installation. No extra classification model call, persona blacklist or new output filter was added.

## Fixed schema and development

[traits.py](../../src/nyx/traits.py) specifies 16 domains with 16 axes each. Each identifier has two concrete behavior instructions and one partner in its own domain. For example, brevity and density separate shortening an answer from how much it says. Agency and goals distinguish choice from the time horizon of a commitment. The same 256 identifiers are required in both configuration and state. Neither the UI nor inference can register more.

[personality.py](../../src/nyx/personality.py) implements the lifecycle.

1. Each axis has a baseline and current position from −100 to +100. Variability, responsiveness and inertia range from 0 to 100. Identity, evidence, philosophy and ethics start with more inertia than affect and dialogue. Each directed partner weight ranges from −100 to +100. Repeated co-activation can strengthen or reverse a relationship.
2. Immediate context is computed from the current message. Structure, length, explicit preferences, pole vocabulary and conversational cues contribute. Acknowledgement alone earns no reward. Ambiguous negation suppresses textual reinforcement. A filtered signal from the partner supplements direct evidence. Reliability scales the observation before integration.
3. Mood retains 53% of its previous value and is bounded to ±32. The longer trace retains 85%. The first observation can move mood without changing a trait's durable position. A new signal aligned with prior evidence earns a larger update. Contradictions must first reverse the trace. Responsiveness, inertia and current variability scale the movement. No permanent leash ties the current value to its initial baseline.
4. Every third changed observation, surprise can increase variability while consistency and strong current positions reduce it. Zero variability freezes automatic development for that axis. Idle time generates no calls or learning. Decay is measured in observations, not wall time.
5. Existing accepted reflection candidates contribute relevance through their support and novelty. Research contributes evidence coverage. A review's structured disposition influences conflict checking and revision. These are behavioral signals, never endorsements of a factual claim. There is no separate cognitive worker.

## Self-model and role integration

The former conversational prompt included a project-companion label and the serialized profile, including its provisional provenance. This invited the model to describe implementation history. [runtime.py](../../src/nyx/runtime.py) now uses the system identity, owner configuration, selected cues, valid remembered material and recent turns. The known legacy default is translated on assembly without rewriting stored owner text. Provenance and raw scores stay out of the prompt. When a live position differs by at least eight points, reflective conversation can use the most pronounced change as a concrete self-description. This is a computational account of continuity. It supplies no evidence of subjective experience.

Conversation receives at most six cues. [relay.py](../../src/nyx/relay.py) supplies at most three relevant cues for reflection, reasoning, evaluation and planning. Research interests influence the existing reflection and planning prompts. Retrieval permissions, evidence validation, model eligibility, citation checks and tool execution stay independent. A personality cannot grant itself access. The model remains interchangeable.

[views.py](../../src/nyx/views.py) binds the active instance when accepting a turn. Scans and derived investigations retain that owner, including evidence revisions. Each generation records the personality ID and revision in its routing record. Each successful stage can read fresher state from the same instance. Stale revisions cannot overwrite a newer edit. Existing task leases and SQLite transactions fence changes. Profile instances share the system's conversation and evidence store. Switching is not a private chat partition.

[store.py](../../src/nyx/store.py) adds two tables and initializes missing rows in an atomic transaction. [cli.py](../../src/nyx/cli.py) accepts earlier v1 snapshots and validates the new schema and stored matrices. The management endpoints in [api.py](../../src/nyx/api.py) reuse pairing, origin checks, CSRF protection and request IDs. The [HUD manager](../../src/nyx/hud_v2/personality.js) renders profile data as text.

## Verification and limits

- The final Windows offline suite passed 425 tests with the separate live test deselected. Ruff and mypy passed. The live observations below used the real runtime and local Ollama independently of that suite.
- [Ten focused tests](../../tests/test_personality.py) cover every pole, cue bounds, legacy parsing, drift across zero, mood decay, variability, learned links, locks, stale writes, model replacement, independent duplicates, queued switches, role ownership, import validation, API authorization, upgrades and recovery.
- A separate local migration rehearsal used a copy of the pre-matrix recovery point. Existing profile rows and turn count were preserved. Every migrated profile contained 256 traits and its new backup passed validation.
- Chromium exercised pairing, creation, editing, activation, export, full reimport, baseline reset and development-only restoration on a temporary demo profile. The manager had no horizontal overflow at 390 px.
- A local 100-iteration microbenchmark averaged about 0.75 ms for default snapshot serialization, parsing and conversation prompt construction. The starting snapshot was about 52 KB. Only the selected behavioral cues are transmitted. This timing excludes SQLite and inference.
- Sixteen local 4B replies across small prompt iterations used isolated profiles without private project roots or background jobs. The two supplied questions and contrasting presets exercised identity, hypothetical wishes and continuity. Early outputs repeated guidance. Later replies discussed the difference between functional continuity and felt experience. Examiner challenged the premise and Explorer used more imagery. These were qualitative probes across prompt iterations, not a blinded comparison or a benchmark of other models.
- Small models still sometimes sound mechanical, repeat guidance, or make stronger claims about experience than the available evidence warrants. The final adjustment restricts the wish-specific instruction to relevant questions. No canned reply is substituted. Language cues are English-centric and cannot reliably parse irony or complex negation. The fixed relationship pairs are intentionally sparse. Long-term naturalness, drift quality and cross-model voice consistency require longitudinal owner evaluation.
