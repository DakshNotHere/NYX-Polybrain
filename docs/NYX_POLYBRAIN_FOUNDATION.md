# NYX POLYBRAIN

## Foundational architecture and proof of concept

**Version** 1.0  
**Project** NYX  
**Development state** Greenfield  
**Purpose** Product concept and technical requirements for the initial implementation  
**Audience** The project owner and the engineering agent responsible for planning and building NYX

---

## 1. The problem

NYX is a personal AI system intended to persist across conversations, investigate worthwhile questions independently, develop a recognizably consistent character, and perform useful work through an agentic execution system.

Earlier versions approached NYX as a single conversational intelligence augmented by secondary models, prompts, memory and tools. In the Dual Brain experiments, a comparatively fast model continuously generated thoughts that a more capable model was expected to process. The result could be repetitive, expensive to sustain and disconnected from meaningful progress. The Domain research experiments also demonstrated the limitations of generating random topics and repeatedly summarizing similar material.

The previous implementation had moments of distinctive character and initiative. Later iterations gained features while sometimes losing that quality. Restoring the character of those earlier versions is an important objective, alongside improving reliability.

This specification assumes the entire application must be built from zero. Previous software, model installations, UI components, behaviour matrices and memory files must be treated as optional historical material. Their existence or recoverability cannot be assumed.

## 2. The central idea

**One identity. Multiple cooperating intelligences. Shared memory. Coordinated cognition.**

NYX is a team of language models and software components operating as one coherent system. No individual model owns NYX's identity or constitutes the entirety of its intelligence.

The application maintains persistent memories, objectives, findings, preferences, conversational context and behavioural configuration. Individual models are replaceable participants that contribute to particular cognitive tasks.

The user experiences a single NYX. Internally, work is distributed according to its nature, the capabilities of available models, resource availability and the expected benefit of additional reasoning.

Polybrain is the name of this architecture. It fully supersedes the former fixed Dual Brain arrangement.

The architecture is inspired by aspects of human recall, prospective memory, reflection and metacognition. These are engineering analogies and functional objectives. Success can be demonstrated through observable behaviour without making claims about consciousness, subjective experience or emotions.

### 2.1 The intended experience

The user says:

> I miss the old NYX. It used to have so much more personality. This version feels terrible.

NYX responds naturally in the conversation. Meanwhile, a separate process identifies a recurring dissatisfaction and a potentially useful unresolved question.

Once the user leaves, background cognition examines the conversation, recalls related project history, reviews any authorized historical NYX files that actually exist, forms hypotheses, evaluates the evidence, and prepares a restoration proposal.

When the user returns, NYX can surface that proposal and explain which evidence supports it. If the historical files are missing, it can identify the missing evidence and produce a provisional plan grounded in the surviving conversation records.

The user gave no explicit command to conduct the investigation. NYX formed a reasonable intention from the conversation and carried it forward within its configured research scope.

That is the primary proof of concept.

---

## 3. System architecture

```mermaid
flowchart TD
    U["User / developer HUD"] <--> V["Conversational layer"]
    V <--> M["Shared cognitive state"]
    V <--> C["Coordinator"]
    C <--> R["Cognitive workers"]
    C <--> M
    R <--> M
    M --> S["Background scheduler"]
    S --> C
    C --> E["Execution engine"]
    E --> M
```

The boxes describe software responsibilities. Several responsibilities can share one model, and a role may be fulfilled by different models at different times.

| Component | Responsibility |
|---|---|
| Conversational layer | Natural dialogue, personality, immediate responses and faithful communication of findings |
| Coordinator | Task creation, routing, context assembly, scheduling and coordination |
| Cognitive workers | Reasoning, investigation, planning, reflection, evaluation and synthesis |
| Shared cognitive state | Durable memories, intentions, tasks, findings, evidence and identity |
| Background scheduler | Continuation of unresolved work and selection of useful cognitive activity |
| Execution engine | Scoped tools, validated actions, observations and verification |
| Developer HUD | Chat, state inspection, activity, resource measurements and controls |

### 3.1 Separation of responsibilities

The coordinator and scheduler should be ordinary software wherever deterministic logic is sufficient. An LLM may assist with uncertain intent, model suitability, reasoning or evaluation.

Queues, cancellation, task ownership, storage, resource limits, state transitions and permission enforcement belong to the application layer. A model can propose changes, while the application validates and commits them.

A modular application is sufficient for the first build. Separate containers, microservices, distributed servers and a dedicated model per role are optional later choices supported only by demonstrated need.

### 3.2 Two pathways through one system

**Reactive cognition** processes incoming user messages and requests.

**Proactive cognition** advances worthwhile objectives from existing conversations, memories, findings and pending work. It can continue while the user is absent and resume after a restart.

Both pathways operate on shared state with separate priorities. Foreground interaction receives scheduling preference, and background work retains its progress when interrupted.

---

## 4. The conversational model

The most important revision to the original architecture is the separation of conversation from deeper intellectual work.

A conversational model should be chosen for natural dialogue, responsiveness, contextual understanding, personality consistency and fidelity when communicating supplied information. Its computational cost may be comparatively low relative to the models that carry out demanding reasoning.

Model size is a secondary consideration. A 3B, 5B or different model could be appropriate if it meets the measured requirements. A 1.7B model that becomes repetitive or fails to convey information accurately would be unsuitable even if it responds extremely quickly.

The conversational layer should be capable of:

- Responding immediately to greetings, casual exchanges and simple requests.
- Recalling relevant memories without invoking every cognitive worker.
- Recognizing uncertainty and requesting deeper reasoning when warranted.
- Relaying conclusions supplied by stronger models while preserving their facts, conditions, qualifications and uncertainty.
- Maintaining NYX's unified character across interactions.
- Acknowledging an ongoing task honestly and delivering its results when ready.

### 4.1 Communication of backend findings

Cognitive workers return structured findings containing conclusions, evidence, uncertainty, unresolved questions and any delivery requirements.

The conversational model receives a concise, relevant subset. The first implementation should support three delivery options.

| Mode | Use |
|---|---|
| Guided response | The conversational model expresses a conclusion using supplied facts |
| Light editing | A cognitive worker provides a largely composed answer, which is adapted for tone and context |
| Direct delivery | A verified answer or artifact is passed through with minimal transformation when precision matters |

The system must evaluate information fidelity. A smaller model may inadvertently omit a qualification or introduce an inaccurate detail. The coordinator should choose the delivery method according to the task's precision requirements and measured conversational reliability.

### 4.2 Latency and concurrency

A simple turn should avoid waiting for a high-cost reasoning pass. Cached, relevant findings and retrieved memory can make earlier background reasoning immediately useful.

A complex new request may genuinely require additional time. NYX can acknowledge it and stream a verified result when available. It must avoid implying that unfinished work has already succeeded.

Concurrent processing is a scheduling capability. Simultaneous inference is conditional on available hardware, provider limits and runtime support. On a constrained system, foreground and background work can alternate or be cancelled and resumed at durable checkpoints.

---

## 5. The cognitive team and dynamic model allocation

The roles are independent of specific model names.

| Role | Contribution |
|---|---|
| Reasoning | Analyse complex questions and develop conclusions |
| Research | Retrieve relevant material and establish evidence |
| Planning | Turn questions and objectives into actionable sequences |
| Reflection | Review prior outcomes and identify useful patterns |
| Evaluation | Check reasoning, evidence and progress, including weaknesses in earlier approaches |
| Conversation | Maintain dialogue and communicate results |

A model can perform multiple roles. Independent evaluation or parallel exploration should be used when it offers a measurable advantage. A single suitable worker may be enough for many tasks.

The friend's proposed dynamic model routing based on request severity is useful as a foundational mechanism. Polybrain extends it by first identifying the cognitive work required, then selecting a suitable model for each contribution.

The same user request can lead to a conversational response, an independent research task and an evaluation task, each with different requirements.

### 5.1 Model registry and adapter

Provide a common model interface capable of representing generation, streaming, structured results, cancellation capabilities and errors.

Maintain a registry of configured models and providers with their observed capabilities, supported context sizes, available modalities, latency, cost where applicable and resource requirements.

Discover available models and runtime capabilities through supported interfaces. Keep model identity, provider endpoints and runtime-specific parameters in configuration. A change of model should require configuration and recalibration, with persistent NYX data remaining intact.

A local inference provider is a natural initial option. Provider support should remain extensible. The first implementation can select one available provider and a small number of configured models, with deterministic mock providers for automated tests.

### 5.2 Routing

Route using factors such as:

- Task type and required capability.
- Expected quality and present uncertainty.
- Context size and modality.
- Response urgency and estimated latency.
- Cost, compute availability and memory pressure.
- Availability of already completed work or reusable evidence.

Start with transparent rules and measured capability profiles. Improve routing only when comparison against simpler approaches shows an actual benefit.

Provide a default conversational route chosen for dialogue quality and latency. Deeper cognitive tasks may use other models without requiring the conversational model to be replaced.

---

## 6. Memory and active recall

Files and databases provide durable storage. Recall is the process of locating and reconstructing the relevant information for a current situation.

Human memory offers a useful analogy. Partial cues can activate related information, and recollection may reconstruct relevant experiences from distributed associations. NYX should implement an analogous retrieval mechanism with explicit references to original records.

```mermaid
flowchart TD
    Q["Conversation or current objective"] --> A["Retrieve associated records"]
    A --> R["Rank relevance and reliability"]
    R --> T["Working context"]
    T --> L["Model reasoning or dialogue"]
    L --> N["New observations and findings"]
    N --> P["Persist with source references"]
    P --> A
```

### 6.1 Memory types

| Type | Examples |
|---|---|
| Episodic | Conversation records, actions taken and dated events |
| Semantic | Facts, established project decisions, preferences and concepts |
| Procedural | Recorded approaches that worked, tool usage and workflows |
| Associative | Links between people, topics, events, projects and memories |
| Prospective | Unresolved intentions and future follow-up opportunities |
| Working | A bounded context assembled for a particular task or conversation |

These distinctions can initially be implemented within one storage system. They need not correspond to separate databases.

### 6.2 Persistent representation

Each durable record needs a stable identifier, source reference, time, type and content. Derived conclusions need links to the evidence that supports them, together with confidence or an explicit uncertainty status. Corrections identify superseded records.

Original project files remain available as source material. Index them within explicitly designated directories. Maintain origin, version or content hash and file location so a memory can be traced back to the relevant evidence. Do not require all historical files to fit inside a model's context window.

A practical first implementation could use a local transactional database, full-text search and a file index. Semantic embeddings and a larger association graph may be added after evaluating retrieval quality. A vector database is optional.

Record observations, user statements, hypotheses, verified findings and generated summaries as distinct kinds of information. A model's repeated conjecture must never become an established fact merely because multiple later generations repeat it.

### 6.3 Recall

A conversation or objective supplies retrieval cues. The system searches for relevant memories and associated records, ranks them, resolves current versions, and constructs a bounded working context.

Both conversational and background workers use recall. Conversational recall should be lightweight. A research worker can request deeper retrieval when its initial evidence is insufficient.

Background consolidation may organize related records, generate summaries and identify useful associations. Maintain original evidence independently of summaries and preserve the ability to correct, inspect and forget memories.

---

## 7. Persistent intentions and autonomous initiative

An intention is a durable representation of a potentially worthwhile objective that remains unresolved.

Intentions differ from immediate chat requests. They can emerge from repeated topics, an unresolved question, a user preference, a documented project problem or a meaningful gap discovered while investigating something else.

The system should form intentions selectively. Casual remarks and momentary frustrations do not automatically justify unlimited investigation.

### 7.1 Example record

The following is an illustrative data structure. The planner may choose an equivalent schema.

```json
{
  "id": "intent-001",
  "title": "Understand the behavioural differences in earlier NYX",
  "origin": "conversation-ref",
  "reason": "The user repeatedly described the previous version as more distinctive",
  "status": "queued",
  "priority": "normal",
  "evidence_refs": ["conversation-ref"],
  "hypotheses": [],
  "next_step": "Search designated project records and surviving specifications",
  "completion_condition": "Prepare an evidence-backed comparison and restoration proposal",
  "scope": "local project research",
  "progress": 0
}
```

An intention should retain its rationale, relevant sources, current approach, work already performed, next action, resource budget and completion criteria.

Possible states include proposed, queued, running, paused, blocked, completed and archived. State transitions must survive application restarts.

### 7.2 Choosing what to pursue

Prioritization should consider relevance, recurrence, likely usefulness, novelty, urgency, available evidence, computational cost and diminishing returns.

Merge overlapping intentions, preserve relevant dependencies, and archive objectives that are completed or no longer justified. Allow the user to inspect, pause, cancel and reprioritize intentions.

The desired autonomy includes initiating bounded project investigations and preparing future recommendations. Changing the assistant's production identity, executing external side effects or accessing unrelated private material requires separately established authority.

---

## 8. Recursive background cognition

The back brain is a persistent cognitive process, implemented through a software relay that repeatedly invokes appropriate models and updates a shared state.

The individual model calls remain discrete. Continuity emerges because the application carries the investigation forward across those calls, and because later workers can use the results of earlier workers.

A thought should create an opportunity for further meaningful work. The result of a completed cognitive cycle can suggest a new question, expose an unresolved assumption, produce a finding or establish that an investigation is complete.

```mermaid
flowchart TD
    S["Persistent state and intentions"] --> N["Select useful next step"]
    N --> W["Invoke suitable model or tool"]
    W --> V["Validate result and evidence"]
    V --> M["Commit findings and progress"]
    M --> D{"More useful work?"}
    D -->|Yes| N
    D -->|Blocked or complete| Z["Park work or finish"]
    Z --> S
```

### 8.1 The relay

For each step, the relay should:

1. Select an intention or cognitive task that is eligible to run.
2. Retrieve relevant memory, evidence and previous progress.
3. Assemble a prompt with the task, current state, applicable scope and expected structured output.
4. Allocate an appropriate model and invoke it.
5. Validate the result, including references and proposed actions.
6. Execute permitted tool requests through the execution engine when necessary.
7. Persist the resulting observation, finding or task transition.
8. Schedule a productive next step, branch to a related question, park blocked work or complete the intention.

The next prompt is assembled from the durable task state rather than indiscriminately appending generations. This prevents growing context windows, circular monologues and gradual loss of the original objective.

The relay may continue to initiate useful work without a new user message. It should enter an idle or waiting state when no suitable task exists. New events, unresolved intentions, newly indexed evidence or a scheduled review can reactivate it.

### 8.2 Metacognition

Functional metacognition means the system can evaluate its own reasoning process and change its approach based on that evaluation.

For the old-NYX investigation, successive steps might:

1. Identify the discrepancy between earlier and current behaviour.
2. Retrieve relevant files and conversations.
3. Form a hypothesis about the cause.
4. Check whether the available evidence supports the hypothesis.
5. Identify gaps, alternative explanations or biased assumptions.
6. Choose a better investigative approach or acknowledge the limitation.
7. Produce a restoration proposal with evidence and uncertainties.

The evaluator may use deterministic checks, source comparison, independent model review, counterexamples or live experiments. It should be invoked when its expected value justifies the cost.

Metacognitive output should consist of concise review artifacts, decisions, evidence and proposed next steps. The developer interface does not need to expose raw model reasoning traces.

### 8.3 Preventing cognitive degeneration

Use repeated-state detection, duplicate finding detection, bounded attempts, per-intention resource budgets and measurable indicators of progress.

If repeated steps make no meaningful improvement, choose a different justified strategy or park the intention. An investigation may resume when relevant new evidence arrives.

An independent worker can challenge weak conclusions, but agreement or a majority vote does not constitute evidence. Shared source references and observable tests remain decisive.

---

## 9. Agentic execution

Agency is the ability to choose actions, invoke tools, observe what actually happened and use those observations to continue a task.

Polybrain can generate and coordinate intentions. The execution engine gives those intentions practical effects where permitted.

```mermaid
flowchart TD
    I["Intention or user task"] --> P["Plan next action"]
    P --> G["Validate scope and tool input"]
    G --> E["Execute permitted tool"]
    E --> O["Observe and verify result"]
    O --> C{"Objective satisfied?"}
    C -->|No| P
    C -->|Yes| F["Commit result"]
```

Every tool has a defined purpose, input schema, output schema and authorized scope. A tool result identifies success or failure, supporting evidence and relevant error information. Model-generated claims must be grounded in those results.

The first implementation needs only a small tool set for authorized read-only project-file inspection, local search and creation of research artifacts in designated output directories. Synthetic tools can exercise multi-step agentic behaviour and error recovery.

Future adapters can add desktop, browser, file, calendar and messaging capabilities without changing the underlying cognitive architecture. Initially use local fixtures and simulated accounts for unattended tests. Real communications and irreversible or external operations require separate authorization and appropriate service access. Credentials, private data, hostile inputs and destructive operations must remain protected. Content retrieved from files, messages or the internet is treated as evidence, with any proposed execution validated independently.

The friend's working agentic implementation can later be evaluated for compatibility with the shared tool interface. The foundational build does not depend on its availability.

---

## 10. Shared state and reliable communication

Workers communicate by exchanging structured tasks, observations and findings through the application. Natural-language responses can be part of a result, alongside the associated metadata and evidence.

A basic implementation needs representations for:

| Record | Key information |
|---|---|
| Event | ID, type, timestamp, actor, relevant references |
| Task | Objective, parent intention, role, constraints, priority, status and attempts |
| Memory | Content, source, type, validity and revision |
| Finding | Conclusion, evidence references, uncertainty and related questions |
| Model run | Task, model, timestamps, result status, latency and resource measurements |
| Action | Tool, arguments or redacted summary, scope, result and verification evidence |
| Identity | Versioned behavioural profile and applicable preferences |

Use a transactional store or equivalent durable state mechanism. Individual workers should acquire task leases or otherwise prevent simultaneous duplicate execution. Results must be associated with the version of the task that produced them. Handle stale results, cancellation, partial failures, restart recovery and repeated delivery.

A crashed worker must be recoverable without erasing the rest of NYX's cognitive state. A stopped or paused system must cease the relevant activity and remain in that state until resumed.

Because the durable state is external to the LLM, a new model can continue an investigation started by another model without recreating the entire conversation.

---

## 11. Identity and the behavioural matrix

NYX's identity is an application-level property shared by its conversational interface and cognitive processes.

The original project sought distinctive behaviour, wit, contextual reactions, coherent personality and occasional initiative. The rebuild should explicitly preserve that creative direction.

The exact historic behavioural matrix may be unavailable. Its eventual reconstruction remains an owner-directed design task. Do not invent thousands of traits or assert that the original has been recovered.

For the foundation, establish a versioned identity profile with:

- A stable core persona and conversational style.
- Context-dependent behavioural rules and tone preferences.
- Explicit priorities and conflict handling for competing traits.
- Guidance for uncertainty, mistakes and correction.
- A distinction between enduring preferences and temporary behavioural state.
- Clear provenance and a user-editable profile.

Use a compact core prompt and relevant context-specific behaviour rules. Avoid injecting the entire historical matrix into every model call. Background workers should use the subset of the profile relevant to their responsibility.

The system can propose changes to its own design or behavioural configuration and test alternatives in an isolated environment. Production modifications should be deliberate and reviewable. Evidence from the old-NYX investigation can inform the owner's future revisions.

The architecture should accommodate richer behavioural matrices later. Quality will be assessed through consistency, distinctiveness, conversational naturalness, appropriate initiative and accurate communication.

---

## 12. Resource management, portability and timing

The architecture must not assume a fixed GPU, RAM capacity, model name, parameter count, context size, inference speed or provider.

Detect available runtime capabilities and resource pressure. Keep timeouts, concurrency, scheduling priorities, context budgets and provider settings in documented configuration.

Calibrate from actual measurements such as first-token latency, completion latency, model-loading time, memory footprint and tool execution time. Recalibrate when relevant models, hardware or runtime configurations change.

Foreground conversation has priority. Background work should operate within available resources, pause or checkpoint when necessary, and resume when resources return. On a single constrained accelerator, time-sliced execution may be appropriate. On a system with multiple suitable providers or accelerators, simultaneous workers may become useful.

Use bounded retries, timeouts and backoff. Distinguish genuine progress from a stalled request. User-facing timing preferences and quiet periods should remain independently configurable.

The runtime should be able to remain available while no interface is connected. The first prototype may run as an ordinary local process. Durable state and restart recovery take precedence over operating-system startup integration.

---

## 13. Developer interface and observability

The cognitive core must operate independently of its visual interface. A basic developer HUD is necessary from the first usable prototype so the owner can test the system and diagnose its behaviour.

Provide a minimal local chat interface and views for:

- Current model assignments and worker status.
- Queued and active intentions.
- Retrieved memory references.
- Completed findings and evidence.
- Tool calls and observed results.
- Timing, resource usage and errors.
- Pause, resume and stop controls.

Expose these through a stable application interface or documented local API. A terminal or simple browser-based HUD is sufficient initially.

The owner will design NYX's finished visual identity. A floating orb, polished animations, voice, themes and other consumer-facing presentation features can be developed later using the same backend.

Observability should explain the real state of the system. Simulated events, fabricated metrics and raw generated thought streams are unsuitable as proof of capability.

---

## 14. The first build

The initial implementation should validate the central Polybrain hypothesis with the least necessary infrastructure and preserve clear extension points.

### Milestone A — Foundation

- Initialize the repository and version control.
- Establish the runtime, configuration, state store, model adapter, test harness and lifecycle controls.
- Provide a simple conversational interface and an inspection interface.
- Demonstrate durable data and restart recovery.

### Milestone B — Model team and shared context

- Configure the conversational role and at least one deeper cognitive role.
- Implement structured task exchange, model routing and foreground/backend scheduling.
- Implement recall over saved conversations and a designated project directory.
- Demonstrate faithful relay of a cognitive worker's findings.

### Milestone C — Autonomous cognition

- Derive candidate intentions from conversations and persist useful ones.
- Run investigations asynchronously using the recursive relay.
- Support evidence retrieval, findings, evaluation, next steps and completion.
- Demonstrate safe interruption and resumption, including a restart.

### Milestone D — Proof of concept and refinement

- Complete the old-NYX investigation experiment.
- Evaluate conversation quality, reasoning, information fidelity, latency, resource usage and repetition.
- Compare performance and usefulness with a simpler one-model baseline.
- Address the highest-impact failures, document limitations and preserve a reproducible test sequence.

Full desktop automation, messaging integrations, advanced voice, smart-home control, kernel integration, self-modifying production code and a polished GUI belong to later product milestones. The initial foundation should make their eventual integration possible without requiring them for the first proof.

---

## 15. Acceptance criteria and proof

The following experiments define whether Polybrain's foundational mechanisms work. They must be reproducible and evaluated with source evidence and real measurements.

| Test | Required behaviour |
|---|---|
| Natural dialogue | Routine conversational turns are responsive and maintain a consistent voice without unnecessary backend calls |
| Dynamic allocation | Different task requirements produce suitable model assignments based on capabilities and configuration |
| Relay fidelity | The conversational output faithfully conveys a worker's supplied facts, uncertainty and relevant qualifications |
| Active recall | Relevant earlier records can be retrieved for a new conversation or investigation, with references |
| Intention formation | An appropriate unresolved objective emerges from conversation without a direct investigation command |
| Background continuation | After the user disconnects, the system makes meaningful progress and records distinct, traceable findings |
| Metacognition | Evaluation identifies a genuine problem with an investigative approach and leads to a justified revision |
| Persistence | Restarting the application preserves memories, intentions, findings and resumable task state |
| Responsiveness | A foreground turn can interrupt or take priority over background work, with measured results |
| Model replacement | A supported replacement model continues from existing state without losing NYX's identity or memories |
| Failure recovery | Missing files, malformed outputs, provider failure and cancelled work produce honest, recoverable status |
| Safe execution | Tool calls remain in their configured scope, hostile content cannot alter execution authority, and protected data remains protected |
| Completion | Duplicate work is detected, investigations terminate or park appropriately, and meaningful outcomes remain available |

### 15.1 Main end-to-end experiment

1. Supply several historical conversation records and representative project documents in an explicitly designated directory. If original records have been lost, use clearly labelled synthetic fixtures for the test.
2. Tell NYX conversationally that its current character feels inferior to its earlier version. Use several natural variations of the message across runs.
3. Verify that it responds naturally and that a useful candidate intention was formed independently, without a hard-coded trigger or canned investigation.
4. Disconnect from the interface and allow the cognitive scheduler to advance the work.
5. Observe several distinct steps involving recall, evidence gathering, hypothesis evaluation and plan preparation.
6. Interrupt a running task or restart the application and confirm the investigation can resume.
7. Return and verify that NYX naturally communicates the prepared result, with references that actually support the conclusions.
8. Repeat with missing evidence and conflicting evidence. It must distinguish uncertainty and propose a reasonable next step.
9. During background activity, start an unrelated conversation and check foreground responsiveness.
10. Record the observed results, model configurations, resource measurements, failures and limitations.

### 15.2 Experimental discipline

Use mock models and injected clocks for deterministic unit and integration tests. Label actual model and tool runs separately from simulations.

Compare the architecture with a simple single-model, retrieval-enabled baseline on equivalent tasks and record quality, cost and latency. The additional coordination must justify its complexity through useful behaviour or measurable improvements.

Evaluate intention selection on both positive and negative examples. Measure how often the system forms irrelevant intentions, fails to notice important unresolved problems, repeats findings or interrupts ordinary conversation unnecessarily.

A scripted demo that only reproduces the expected dialogue is insufficient. The underlying transitions, recall, evidence retrieval, model assignments and prepared findings must be observable and implemented.

---

## 16. Directions for the implementation planner

Treat this document as the foundational concept and requirements for a greenfield project. Concrete implementation choices remain open unless they are necessary to preserve the agreed behaviour.

The planner should establish the simplest suitable technology stack, repository layout, storage scheme, model-provider interfaces, process lifecycle, API contracts, tests and development milestones.

Identify any contradictions and distinguish essential functionality from experimental enhancements. Make architectural tradeoffs explicit. Preserve the user's decisions about cognition, conversation, memory, dynamic model allocation, adaptive timing and interface ownership.

Create a documented implementation plan with dependencies and verifiable definitions of completion. Identify live-model prerequisites and provide an automated testing route that remains functional when local inference is unavailable.

Maintain implementation progress and architectural decisions in the repository. Prepare clear setup instructions. Use version control from the initial commit and preserve completed work between sessions.

The first goal is a working and testable Polybrain foundation. Subsequent goals may expand the system after the evidence from the initial experiments has been reviewed.

---

## 17. Final design principle

NYX should retain continuity even as its models change. It should converse naturally, remember what matters, pursue useful unfinished questions, evaluate its own work and communicate conclusions supported by evidence.

The conversational model gives the system a consistent voice. The cognitive team develops the underlying conclusions. Persistent memory and intentions preserve continuity. The coordinator and execution engine turn those responsibilities into observable, verifiable behaviour.

This is the agreed direction for NYX Polybrain. Its success is established by what the implemented system can reliably do.
