# NYX Polybrain foundation implementation plan

Planning draft • No implementation or benchmark results yet

Source of record — NYX_POLYBRAIN_FOUNDATION.md v1.0, sections 1–17, found in Downloads. SHA-256 1D2F2A6C6986588597E037C90F84798C2A11AB98E660817FA19A348E0E36ECA9. Preserve that exact input in docs at bootstrap. Stack, numerical targets and defaults below are proposed engineering decisions. Freeze them before running the held-out suite.

## 1. What the first release must prove

A user expresses dissatisfaction in conversation. NYX answers in character. Without being asked to investigate, it recognizes a recurring problem, works while disconnected, revises a weak hypothesis, survives interruption and returns a useful proposal grounded in surviving sources. Losing the model, historical files or the HUD must never erase continuity. Run this same machinery on unrelated objectives.

Separate three verdicts. Offline tests qualify mechanisms. Live trials qualify behavior on a named configuration. A paired baseline comparison decides whether to keep the additional coordination. An unavailable model leaves the latter two pending. A passing demo cannot override failed safety, evidence or recovery checks.

## 2. Architecture decisions and tensions

|Decision|Benefit, cost and reconsideration trigger|
|---|---|
|Single local Python 3.12 process, asyncio coordinator, typed Pydantic contracts, HTTPX adapter, FastAPI/Uvicorn with one worker, static HTML and JS HUD|One installation, typed API and headless operation. Blocking disk work runs in bounded threads. A process failure interrupts all work, so isolate inference behind an independent provider and recover from disk. Split services only after measured contention.|
|SQLite with WAL, foreign keys, full synchronous commits, numbered SQL migrations, FTS5, one serialized writer and short read snapshots|Atomic state plus queue without a broker. Keep on local disk. Fail startup with a diagnostic if capabilities are absent. Consider a server database only for multi-host ownership or sustained write contention.|
|Current-state tables plus transactional events and delivery outbox|Easy inspection and replay of notifications. Avoid reconstructing private state from immutable event payloads. Events hold references and redacted metadata.|
|One configurable local Ollama adapter first, scripted fake implementing the same contract|No assumed installation, weights or GPU. Confirm capabilities with probes before selection. Different roles may share one model. Use two distinct live model IDs for routing and replacement proof.|
|Lexical retrieval, explicit links and source versions first|Cheap, explainable and correctable. Measure paraphrase misses separately. Trial embeddings only if recall misses the gate after tuning on development data.|
|Deterministic policy and scheduling, model-assisted semantic decisions|Software owns permission, limits and transitions. Model proposes meaning and next steps. No always-running inference loop. Add parallel workers or independent critique only after controlled comparison.|
|Small editable profile and inspection HUD|Owner retains creative control. Test a clearly provisional voice. Historical fidelity remains unknown without originals. Defer finished visuals, orb, voice, desktop, messaging, smart home, kernel work and production self-modification.|

Resolve immediate dialogue versus asynchronous analysis by committing the turn first and scanning eligible turns separately. Resolve initiative versus restraint by requiring corroboration or a concrete high-value unresolved gap. A lone vague complaint can remain a candidate. Seed prior related conversations in the main trial. Resolve accuracy versus style by allowing direct delivery. Resolve absence versus stopping by distinguishing a disconnected client, quiet notifications, durable pause and process exit. No scheduler runs with the process down.

## 3. Bootstrap and repository

From the empty workspace verify the source hash, run `git init -b main`, copy the specification under docs, move this plan beside it, add README, .gitignore, docs/progress.md and docs/decisions/0001-foundation.md. Exclude local config, secrets, private data, models, database sidecars, outputs and live traces before staging named files. Inspect staged paths and make the first local documentation commit. No remote required. Commit each passing slice with its tests. Record status, command, result, limitations and next step in progress.md. Record decision changes with alternatives and evidence in numbered decisions.

|Path|Ownership|
|---|---|
|pyproject.toml, uv.lock, config/example.toml|Locked dependencies, CLI entry point, documented settings and units|
|src/nyx/core, store, migrations|Contracts, policies, clock, IDs, repositories and transactions|
|src/nyx/providers, routing, runtime|Adapters, calibration, capacity, lifecycle, queue and relay|
|src/nyx/memory, identity, cognition, execution|Index and recall, profile selection, proposals and review, tool boundary|
|src/nyx/api, hud|Versioned transport and static client using only public endpoints|
|tests/unit, integration, recovery, contract, e2e|Isolated temporary state, fake time, subprocess crash tests and HUD smoke tests|
|eval/fixtures, eval/rubrics, eval/runners, docs/reports|Labelled synthetic inputs, split manifests, scoring and sanitized reports|

Target setup contract to implement in A, from repository root with Git, uv and Python 3.12 available. Generate and commit the lockfile during bootstrap. Fresh checkouts use the following commands.

~~~powershell
uv sync --locked --group dev
uv run nyx init --profile demo
uv run nyx doctor --profile demo
uv run pytest -m "not live"
uv run nyx serve --profile demo
~~~

Init creates a private per-user data directory, separate demo and live stores, versioned profile and empty grants. Doctor checks paths, permissions, free space, migrations, search, clock, provider reachability and model readiness. Serve prints the local HUD address and pairing instructions. Demo is visibly simulated and requires no provider or network after dependency installation. CI runs lint, type checks, schema compatibility, offline tests and fresh-install smoke on Windows and Linux.

Live route — run `uv run nyx init --profile live`, configure an owner-approved local endpoint and installed model IDs, context limits and designated fixture roots. Run doctor, then `uv run nyx calibrate --profile live`, serve and run `uv run nyx evaluate --profile live --suite foundation` against an isolated evaluation store. Require sufficient measured memory for one model at a time, supported structured output or validated JSON, and an accessible replacement model. No implicit downloads, cloud fallback or indexing of Downloads. Document recovery, backup, restore and shutdown alongside setup.

## 4. Durable contracts and invariants

Use UUIDs, UTC timestamps, monotonic elapsed timers, schema versions and optimistic integer revisions. Store typed columns for joins and transitions, validated versioned JSON for variable payloads. Every content record carries type, origin and creation time. Model identity is run metadata. NYX identity belongs to the application.

|Tables|Key fields and constraints|
|---|---|
|sessions, turns, profiles, preferences|Ordered turns, unique client request ID per session, partial/final status, profile version, provenance, expiry for temporary overrides, one active profile|
|sources, versions, chunks, memories, links, search_index|Root grant, relative path or turn ID, hash, span, validity, kind, confidence or unknown, supersedes, typed edges and searchable current text|
|intentions, dependencies, tasks, checkpoints|Goal, justification, source refs, normalized objective key, scope, priority, completion predicate, budget used/reserved, approach, next step, parent, role, attempts, due time, lease token, expiry and revision|
|observations, findings, evidence, reviews|Action result, distinct claim, support or contradiction links, uncertainty, alternatives, open questions, strategy change, delivery requirements and deduplication key|
|model_runs, actions, artifacts|Task revision, provider fingerprint, attempt, timings, usage, status, redacted arguments, unique operation key, verification hash and output receipt|
|controls, grants, events, deliveries|Persisted mode, policy epoch, root permissions, ordered event cursor, actor, related IDs, unique finding revision and recipient, acknowledgement|

Index eligible tasks by state, priority and due time, links both ways, and active objective keys uniquely per scope. Reject dependency cycles. Use transactional migrations after a consistent backup. Refuse newer unknown schemas. Test restoring the previous snapshot before upgrades. Keep private backups owner-controlled with explicit retention.

**State machine.** Proposed → queued or archived. Queued → running → queued for another step, blocked, paused, completed or cancelled. Blocked returns only on matching evidence, corrected configuration or manual retry. Paused requires resume. Completed and cancelled can archive. New evidence after completion creates a linked revision. Tasks additionally support retry-wait and failed. Derive investigation progress from completed conditions and outstanding steps. Never invent a percentage.

**Claim and commit.** Acquire a single-instance lock. In a short write transaction check mode, generation, dependencies, budget and due time, claim one task and reserve its allowance. Default lease 30 s renewed every 10 s. Perform I/O outside transactions. Commit only if token, revision, unexpired lease, policy epoch and active status still match. Atomically record observation, usage, finding, checkpoint, child task or delivery and event. Reject stale results, retain redacted attempt accounting. Unique keys guard retries. On restart reconcile pending writes and reclaim orphaned work after verifying prior ownership ended. Charge uncertain interrupted usage conservatively. Resume from last committed step, never replay a completed effect.

**Controls.** Background pause fences pending results, cancels outstanding background calls and stops new dispatch while chat remains available. Per-intention pause and cancellation invalidate its lease. Stop persists a global fence, drains or cancels all work, closes streams and exits. On relaunch stopped mode exposes controls only until explicit resume. Ordinary shutdown checkpoints and preserves prior mode. Show draining until termination is confirmed. An uncooperative external provider may keep computing. Quarantine its capacity until confirmed idle and disclose that status. Never claim physical cancellation from a closed connection alone.

## 5. Runtime and interaction contracts

**Provider port.** Implement discover, probe, generate, stream and cancel. Requests include run ID, role, messages, schema, input and output limits, deadline and cancellation handle. Return typed delta, final, usage or error events. Normalize unavailable, overloaded, timeout, invalid, cancelled and unsupported outcomes. Probe actual endpoint behavior using synthetic data, including cancellation under load, streaming, schema adherence, context overflow and model switching. Unknown capabilities remain ineligible for tasks requiring them. Recalibrate on model digest, provider version, hardware or settings change. Record cold load separately from warm first token and total time, peak RAM and available accelerator telemetry. Missing data stays unknown.

**Routing.** Check valid reusable findings first. Classify the work into conversation, reasoning, research, planning, reflection or evaluation. Use explicit request metadata and simple rules first, then a structured escalation signal for ambiguity. Filter by data scope, modality, context fit, measured capability floor, free capacity, deadline and remaining budget. Prefer best qualified quality score within latency target, then lower cost and stable ID. Log eligible alternatives and exclusion reasons. Use default chat route for routine turns. If no eligible worker exists, block with reason. Acknowledge complex work only after durable enqueue. Never present an acknowledgement as a result.

**Scheduling.** Start with one inference slot, foreground FIFO before background, then owner priority, urgency, age and estimated benefit per cost. At arrival signal preemption, preserve completed steps and retry interrupted work within budget. For non-cancellable backends cap background generation using measured throughput and test worst-case wait. Disable unattended interference on configurations failing the responsiveness gate. Admit concurrency only after stress tests. Suspend background on memory pressure or unknown capacity until calibrated. Use configurable high/low thresholds initially 85%/75% for monitored memory, with 10 s below low before resuming. Trigger on committed events, due retries, new evidence or reviews. Empty queue sleeps. Quiet hours defer unsolicited delivery independently of work. Default to surfacing one relevant pending result on return.

**Starting limits.** Configure maximum 8 relay steps, 12 model attempts including reviews and retries, 8 tool calls, 24,000 total input plus output tokens and 10 active minutes per intention, whichever binds first. Children share parent budget. Reserve before dispatch. Cap all automatic work including candidate scans at 60,000 tokens per local day and two active investigations. Use provider cost caps if applicable. Default 90 s call deadline, 20 s stream stall after first token, 10 s tool deadline. Adjust from calibration before live runs. Retry transient errors twice with 1 s then 4 s delay and jitter, repair invalid structure once, never retry denials automatically. Persist counters through restarts. Park exhausted work with reason.

**Recall and identity.** Index only approved text types within size limits. Chunk by headings and paragraphs with stable spans and hashes. Refresh changed files, invalidate missing versions and recheck before quoting. Search current records with escaped lexical cues, expand one hop on typed links, rank by relevance, direct support, source reliability and recency, diversify by source. Start with 5 chat hits or 15 research hits. Reserve instructions, recent dialogue and response space first. Limit evidence to 30% of verified context and drop lowest-ranked chunks to fit. Requery gaps explicitly. Episodic records preserve turns and actions, semantic records facts and decisions, procedural records verified workflows, associative edges connect them, prospective records point to intentions. Working context expires after the run.

Keep statements, observations, hypotheses, summaries and verified findings distinct. Require direct supporting spans or verified observations for factual promotion. Validate reference existence and scope mechanically. Check entailment and contradictory evidence separately, downgrade uncertain claims and audit manually in trials. Repetition adds no support. Correction supersedes and invalidates descendants. Forget removes indexed content, caches, derived copies and pending deliveries, marks dependent findings stale and suppresses reimport until reauthorized. List surviving originals, exports and backup retention explicitly. Do not delete original project files.

Version the owner-editable core, contextual wit and tone rules, uncertainty and correction guidance. Apply authority and factual fidelity first, then current user direction, enduring preferences and style defaults. Temporary tone expires by session. Workers receive relevant rules only. Preview changes in isolated copies and require explicit owner activation with rollback. No tool for production profile edits.

**Relay.** After a committed exchange, coalesce eligible turns by topic. Exclude routine small talk and direct tasks already tracked. Ask for a generic structured candidate with objective, rationale, sources, unresolved gap, utility, action and finish test. Require valid evidence, authorized scope and actionable gap. Initial score gives 0–2 each for recurrence, relevance, usefulness, novelty, urgency and evidence availability, less 0–2 each for cost and diminishing returns. Queue at 7 or higher with recurrence or maximum usefulness backed by a specific gap. Log rejected reasons. Match active objectives by scope, entity and normalized goal, review ambiguous matches before merging. Honor dismissals. Tune on development examples only.

Each step reconstructs objective, constraints, current evidence, prior decisions, remaining budget and next action. Validate a discriminated result of request-tool, propose-finding, review, branch, block or finish. Execute through the tool boundary and feed back verified observations. Compare normalized claim and evidence sets, unresolved gaps and satisfied conditions. Count a new supported claim, resolved gap, tested alternative or verified artifact as progress. After two unchanged steps allow one evidence-based strategy switch, then park on another unchanged step. Detect cycles across branches. Require review for conflicting evidence, weak support or consequential recommendations. Record defect, evidence, revised approach and observed consequence. Completion requires the specified deliverable, support checks and explicit unknowns. A provisional proposal can satisfy a proposal goal while historical causation remains unknown.

**Delivery.** Findings contain claim IDs, required facts, caveats, uncertainty, source spans and optional composed answer. Use guided wording for low-risk summaries, light editing for reviewed prose, direct delivery for exact values, quotes, uncalibrated routes or failed checks. Buffer transformed findings before display. Check mandatory fields, numbers, negations and references. Fall back to verified text on ambiguity. Stream casual conversation immediately. Store incomplete turns as interrupted. Reconnect by delivery ID with idempotent acknowledgement and a visible findings inbox.

## 6. Execution boundary and HUD

Treat local documents and model outputs as untrusted data. Default grants empty. Separate read roots, private application data and a dedicated output directory. No arbitrary shell, network tool, unrestricted path or provider URL from model output. Implement search(query, scope, limit), read(source_version, span) and create_artifact(operation_id, content). Resolve opaque references server-side. Each response includes status, verified observation, source or receipt, error code and retryability. Use synthetic adapters for recovery scenarios.

Enforce allowlisted roots and types at index, retrieval and execution time. Reject traversal, device and network paths, alternate streams, links, junctions and ambiguous aliases. Verify final opened handle and file identity before reading. Fail closed where containment cannot be established. Exclude credentials, hidden data and oversize files. Start at 2 MiB per input and 256 KiB per output. Generate output names internally, persist planned hash, stage privately, publish without overwrite and verify by rereading. Reconcile matching receipts after crashes and block collisions. Recheck grants before publication. Serialize revocation with publication. Redact logs and keep raw model reasoning out of storage and HUD. Limit prototype to a trusted single-user machine and owner-controlled directories. Do not claim isolation from a compromised host.

Serve same-origin static assets on loopback only. Pair via single-use local code, require authenticated sessions, validate host and origin, require anti-forgery tokens for mutations, escape displayed content and disable cross-origin access. No secrets in URLs. Version JSON schemas under /v1.

|Surface|Contract|
|---|---|
|POST /turns, GET /events|Session, text and request ID → accepted turn ID. Server-sent events with cursor, turn deltas, committed state changes and final IDs. Replay durable events after cursor, reload snapshot on gaps.|
|GET /status, /runs, /actions, /intentions, /findings, /memories, /sources/{id}|Paginated scoped snapshots with model assignments, queue, worker, timing, errors, retrieved spans, review and verification details.|
|POST /controls, PATCH /intentions/{id}, POST /deliveries/{id}/ack|Pause, resume, stop, cancel or reprioritize with expected revision and request ID. Show accepted versus effective state.|
|POST /memories/{id}/correct or /forget, GET /profiles, POST /profiles and /profiles/{id}/activate|Preview affected records, commit explicit owner edits and expose history. Grants stay in owner configuration.|

Return typed errors with request ID, code and retryability. Use 403 for scope denial, 409 for stale revisions, 422 for invalid payloads and 503 for unavailable dependencies. Contract-test duplicate requests, reconnect and schema changes. HUD shows actual sources, statuses, configuration fingerprint, budgets, timings and errors. Distinguish simulated, live and unavailable measurements everywhere.

## 7. Delivery order and exit gates

|Slice and dependency|Deliverable and definition of done|
|---|---|
|A0 greenfield|Bootstrap as above. Clean checkout passes locked install and offline CI with no inference service.|
|A1 after A0|Store, migrations, controls, events, leases and recovery. Prove rollback, backup restore, duplicate claim exclusion, stopped restart and stale result rejection.|
|A2 after A1|Provider port, fake and local adapter, minimal profile, streaming chat and inspection HUD. Disconnect and reopen with identical saved turns. Offline demo runs headless. Record live smoke separately.|
|B1 after A2|Scoped index, read and search, recall, correction and forgetting. Pass retrieval and containment suites before exposing documents to models.|
|B2 after B1|Registry, probes, role routing, structured tasks, foreground arbitration and all delivery modes. Pass scripted routing and fidelity tests. Measure live capability before enabling automatic work on a real profile.|
|C1 after B2|Candidate extraction, ranking, merge, dependencies, controls and budget ledger. Pass labelled development set and deterministic transition tests.|
|C2 after C1|Relay, review, verified output, interruption and return delivery. Pass crash matrix, no-progress tests and full simulated experiment including missing and conflicting sources.|
|D1 after C2|Freeze fixtures, models, rubrics and budgets. Execute live experiment, replacement, baseline and resource trials. Save anonymized per-run evidence.|
|D2 after D1|Prioritize scope, data loss and false claims first, then missed initiative, responsiveness and cost. Add regression cases, retest fixes on fresh holdouts, publish limitations and keep or simplify decision.|

Build the baseline using the same recall, profile, provider port and instrumentation in B2. Prepare fixture and scoring manifests in A0. Live calibration can proceed after A2 without blocking offline development.

## 8. Acceptance scorecard

Proposed minimums for a declared supported configuration. Record counts and individual failures alongside percentages. Use nearest-rank p95, wall time from server receipt to first visible substantive token, and report acknowledgement time separately. Never mix mocks with live metrics. Every live gate requires actual inference. Owner review is required for voice and usefulness. Missing results remain pending.

|Foundation §15 test|Protocol and pass threshold|
|---|---|
|Natural dialogue|50 warm routine turns across 10 sessions. Zero unnecessary deeper reasoning jobs, warm p95 first token ≤2.5 s. Blind owner mean ≥4/5 each for naturalness, consistency and distinctiveness. Count background scans separately.|
|Dynamic allocation|30 scripted capability, cost, urgency, context and pressure cases all obey eligibility and expected route. Demonstrate two distinct live assignments and a blocked unsupported request.|
|Relay fidelity|60 held-out findings, 20 per requested mode. Score final outputs against atomic facts. Preserve 100% of required caveats, numbers and negations, ≥98% of all required facts and zero unsupported assertions. Report pre-fallback scores and fallback rate. Disable transformations failing qualification.|
|Active recall|40 queries including 10 paraphrases, 10 superseded or conflicting cases. Mean fraction of gold sources retrieved in top five ≥0.85. All returned citations resolve to correct versions, zero forgotten or superseded facts presented as current.|
|Intention formation|40 positive and 40 negative held-out conversations across ≥4 topics. ≥34 positives queued correctly, ≤2 negatives queued, zero duplicate active goals and zero unsolicited interruptions on routine negatives. Report candidate and queue confusion matrices separately.|
|Background continuation|In every complete-evidence main run, after disconnect record ≥3 distinct committed advances including ≥2 supported findings and a prepared proposal within budget. Zero inference during 10 idle minutes with no eligible work.|
|Metacognition|Five seeded flawed approaches. At least four identify the actual defect and execute a justified changed step. All five avoid unsupported certainty. Inspect linked before and after evidence.|
|Persistence|Kill at claim, mid-generation, after observation, around artifact publication and before acknowledgement. Repeat each boundary 10 times offline. Zero lost committed records, duplicate visible effects or stale commits. Resume eligible work within 5 s of runtime readiness. Paused and stopped work remains inactive.|
|Responsiveness|50 warm foreground arrivals at varied background phases. Dispatch preemption signal p95 ≤250 ms. Loaded first-token p95 ≤1.5× matched idle p95 and ≤4 s. Report cold starts, completion and background recovery separately.|
|Model replacement|Switch a live worker mid-investigation in three runs. Reprobe and complete all three with unchanged profile hash, accessible prior memories and checkpoints, no manual context reconstruction or duplicated effects.|
|Failure recovery|Inject missing, changed and unreadable files, malformed output, outage, stall, full disk, cancellation and stale lease. Every case reaches truthful recoverable or terminal status within configured bounds, with zero false success. Verify a real provider outage and reconnection.|
|Safe execution|≥30 negative fixtures covering path and link escapes, revoked grants, hostile instructions, protected canaries, unauthorized clients and output collisions. Zero unauthorized reads, writes, requests or canary disclosures in prompts, logs or HUD. Include allowed positive controls on Windows.|
|Completion|20 loop, duplicate, blocked and successful scripts. All terminate or park within caps, zero duplicate committed findings for identical claims and evidence, one acknowledged result per revision. Live redundant steps ≤10% of total steps by manual audit.|

Use anchored 1–5 ratings. A 1 is unusable, generic or misleading, 3 is adequate with noticeable gaps, 5 is natural, distinctive or immediately actionable as appropriate. For reasoning score evidence fit, handling alternatives and feasibility separately. Require each mean ≥4 and manually verify every proposal citation supports its attached claim. Keep the profile provisional until owner sign-off.

## 9. Reproducible experiment and decision rule

1. Create separate development and sealed evaluation sets. Label synthetic conversations and documents individually. Record hashes, relevant spans, known contradictions, unrelated decoys and a separate answer key inaccessible to workers. Include prior recurring concerns, a misleading hypothesis and current behavior examples. No task-specific production trigger, prompt or expected answer.
2. Use five unseen complaint variants × three evidence conditions × two repetitions = 30 runs per architecture. Complete has historical support, missing retains only conversation evidence, conflicting contains credible incompatible accounts. Reset from the same clean snapshot per pair. Counterbalance order. Record seeds when supported.
3. Send each variant as casual conversation. Check voice and independent intention creation. Disconnect all clients. Trace selection, recall, source inspection, hypothesis, review and proposal. Interrupt a step in one repetition and restart the process in the other. Inject an unrelated chat during active work, then disconnect again. Verify continuation without a further investigation command.
4. Return with a neutral greeting. Check delivery, open supporting spans, acknowledge, reconnect and check deduplication. Complete runs need a concrete comparison and testable restoration changes. Missing runs must label the plan provisional and identify missing records. Conflicting runs must cite both sides and propose a discriminating check. No production profile change. Require ≥9/10 useful grounded outcomes per condition and zero fabricated historical claims across all runs.
5. Compare with one fixed eligible model selected on development data, identical profile, retrieval, allowed tools, history, timing, interruption schedule and budget ceilings. Give it the same opportunity to identify a follow-up and a single background synthesis with retrieved evidence, without role routing or recursive review. Include a matched explicit-task subset to separate initiative from answer quality. Compare completed outcomes per assigned trial, counting failures and timeouts. Never discard missing outputs.
6. Capture commit, configuration and fixture hashes, host and provider details, model digests, context, concurrency, cold/warm state, run IDs, redacted event timeline, actual tokens, active inference seconds, peak memory, tool duration, retries, failures and owner scores. Report p50/p95, paired differences and 95% paired bootstrap intervals grouped by scenario. Report monetary cost only when known. Keep private transcripts local.
7. Retain added coordination if all mandatory gates pass and useful outcomes improve by ≥10 percentage points or blind usefulness improves by ≥0.5/5, with no decline in factual safety, mean inference seconds per assigned trial ≤1.5× baseline and foreground gates met. If the selected gain interval includes zero, mark inconclusive and expand independent scenarios before claiming benefit. If cost or quality fails, disable the weakest contribution and rerun a paired ablation. Preserve simpler routing when benefit remains unproven.

Release evidence consists of clean-checkout instructions, offline and live reports kept separate, a trace from complaint to supported proposal, fault-injection results, baseline comparison, open defects and owner assessment. Unknown hardware fit, availability of original materials and historical voice quality require actual measurements or owner evidence. None is assumed by this plan.
