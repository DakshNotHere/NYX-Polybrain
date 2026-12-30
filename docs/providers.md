# Local inference and qualification

## Running the adapter

Use exact local model IDs from `ollama list` in the live profile. The first is the conversation preference and the last is the deeper worker preference. A single model can perform both roles. The configuration is an allowlist, separate from the installed catalogue. Recalibrate after changing model weights, provider, hardware, configured context or scheduling settings.

1. Select a trusted local Ollama process. Set `OLLAMA_NO_CLOUD=1` before starting it for server-side local-only mode. Review [Ollama's local FAQ](https://docs.ollama.com/faq) for details. For automatic drain after interruption, use a dedicated instance with `OLLAMA_NUM_PARALLEL=1` so each model has a single request lane. Only then declare `serial = true` in NYX. A setting of `OLLAMA_MAX_LOADED_MODELS=2` permits separate resident chat and background models when they fit. Avoid sharing it with other workloads.
2. Run `uv run nyx doctor --profile live` to check reachability and `uv run nyx calibrate --profile live` to probe configured models. Inspect both `models` and `errors`. A partial calibration can leave only one model eligible. It cannot prove replacement.
3. For a standalone live adapter smoke test in PowerShell, set `$env:NYX_TEST_MODEL` to one approved installed ID and optionally `$env:NYX_TEST_ENDPOINT` to its loopback endpoint. Run `uv run pytest tests/test_providers.py -m live`. This sends synthetic text only. Without the variable the live smoke skips. Run `uv run pytest tests/test_providers.py -m "not live"` for offline tests.

The adapter accepts exact HTTP loopback origins, ignores environment proxies, refuses redirects and filters cloud IDs and remote metadata. It checks configured IDs, advertised architecture, native context, file format metadata, required capabilities, provider version and digest before forwarding user content. It never pulls models or calls remote services. These checks assume an owner-controlled Ollama server, trusted model templates, and no concurrent tag tampering. They cannot sandbox a compromised local server.

## Interfaces

The coordinator owns the run ID, lease, budget, claims and output schema validation. `Provider.discover()` reads the catalogue. `suggest()` estimates capacity without loading models. `calibrate()` returns a JSON-compatible report. `load(report)` restores it. `verify()` checks hardware and service fingerprints. A loaded report checks GPU identity at first inference too. The adapter checks the model and service on each call without launching a GPU utility for every stream.

`route(role, input_tokens, output_tokens, **policy)` chooses a measured profile and populates `last_route`. The filter rejects unknown required capabilities, unsupported modalities and scopes, excess requested context, low scores and unavailable capacity. Optional constraints include `fixed`, `quality_floor`, `budget`, `max_first_seconds`, `deadline`, `max_cost`, `available_bytes` and `capacity`. A hard cost or throughput limit excludes unknown measurements. Ranking prioritizes quality, then lower known cost, configured preference and stable ID. A requested fixed model remains subject to all filters. Read `last_route.eligible` and `last_route.excluded` alongside run telemetry. Probe scores are narrow admission checks, never conversation or reasoning acceptance scores.

`await generate(model, messages, *, role, schema, on_delta, max_tokens, simulated)` returns content, observed input and output counts, first substantive delta latency, completion latency, optional loading time and decode speed. The [Ollama chat API](https://docs.ollama.com/api/chat) provides token counts, durations and structured output controls. The request fixes seed 42 and temperature zero. Dialogue always requests `think=false`. The optional worker thinking flag defaults off. Only visible message content reaches callers. JSON responses stay buffered, are checked for object shape and must then pass the domain schema and reference checks. Admission uses a conservative UTF-8 byte estimate plus message overhead, which can reject a prompt that a specific tokenizer could fit. Context is also bounded in the server request. An incomplete response, truncation or missing usage counters fails.

`ProviderError` exposes a stable code and retryability. Deadlines cover preflight and generation. The stream stall limit starts after the first substantive delta. A cancelled coroutine closes its local stream. Neither socket close nor a model residency listing proves physical shutdown.

## Interrupted inference and recovery

The runtime binds `Provider.bind_quarantine(profile_home)` under the local profile lock. Each live request first flushes an atomic receipt to `provider-quarantine` inside that profile. A receipt contains the schema version, loopback endpoint, serial setting, configured model ID and model digest. No prompt, response or user identity enters the receipt. A normal terminal packet or explicit HTTP rejection retires it. A crash, transport loss or cancellation before the terminal packet preserves it through restart. If storage cannot create the receipt, NYX aborts before sending the prompt.

When work resumes on the same verified serial model, `drain()` sends a short synthetic prompt to its lane. The lane stays unavailable until the provider finishes that request successfully. Each interrupted model needs its own successful check. A separately calibrated, fully GPU-resident chat model can serve a turn while the worker remains fenced if both have nonzero residency settings. No job can use a quarantined model's capacity on that basis.

For manual recovery when the provider is nonserial, the endpoint or weights changed, or a receipt is damaged, use this sequence.

1. Stop NYX and prevent other clients from submitting jobs to that provider. Record the affected endpoint and model from the HUD or the profile's `provider-quarantine` directory.
2. Confirm the old inference work has ended. On a dedicated server, shut down the old provider and confirm its server and inference workers have exited. If ownership or termination is unclear, leave the receipts in place.
3. With NYX still stopped and the previous work verified stopped, rename that profile's `provider-quarantine` directory to a unique archival name. Keep it private. Leave the database, grants and artifacts intact.
4. Restart the chosen local service. Run `uv run nyx benchmark --profile live` and `uv run nyx doctor --profile live`, then serve the profile. Resume paused work explicitly. Check the status of interrupted tasks before retrying them.

Offline checks in `tests/test_quarantine.py` cover an abrupt process exit during a mocked HTTP response, rejected and malformed streams, repeated failed barriers, per-model recovery, full storage and incompatible configuration.

## Capacity and measurement

Live calibration reads physical CPU count, host RAM and available NVIDIA metrics where the system driver utility is installed. Unavailable GPU counters stay unknown. The planner credits currently resident configured weights, reserves at least 2 GiB host and 1 GiB GPU headroom and estimates FP16 attention cache from model metadata. Missing cache dimensions default to 256 KiB per token. It targets the largest 512-token step within the owner ceiling, native model limit and estimated capacity. Models which cannot fit the minimum context plus overhead are skipped with `capacity`. These are estimates. Actual placement is measured using Ollama residency when available.

The normal setting delegates layer placement to Ollama and forces CPU mode if a detected accelerator has too little headroom. The conversational model gets a 10-minute residency request. A worker gets one minute when both fit VRAM, or immediate expiry when they do not, except for a serial 14B worker's 30-second review window. A worker that expires immediately may report unknown residency and repeated load time. One inference lane is the default. The general nonserial path for a second provider lane requires two distinct models, adequate VRAM, four CPU cores, a non-serial server and five successful paired probes. At least four foreground and background decode intervals must overlap, peak sampled foreground delay must stay under 4 s and within 1.5× idle, and sampled RAM use must stay below 85%. The coordinator may still serialize work. The probe does not replace the 50-pair end-to-end responsiveness test. `PressureGate` provides independent high/low thresholds and dwell time for the coordinator.

Each live report includes fingerprints, exact effective settings, host sample, per-model warm stream timing, initial loading time, observed memory, structure conformance and synthetic instruction checks. A first request is labelled loaded or unknown/possibly cold. The probes never evict another application's models to manufacture a cold start. `await provider.benchmark(repeats=3)` recalibrates and alternates configured eligible IDs, collecting wall time, loading and generation metrics. Nearest-rank p50 and p95 summaries retain failed trial counts. Timing inside the adapter excludes HUD delivery. Only the complete end-to-end tests can establish responsiveness and usefulness.

Demo calls require explicit simulated text and mark results as simulated. Token counts in demo mode are estimates. The mock transport tests use synthetic measurements and cannot qualify live inference.

## Development evidence

On this Windows host, `uv run pytest tests/test_providers.py -m live` passed with `NYX_TEST_MODEL=qwen3.5:4b`, Ollama 0.40.25 and conversation thinking disabled. A separate three-call development smoke at 4096 tokens reported an initial first substantive token at 4.236 s, then warm adapter first-token p50 at 0.039 s and p95 at 0.067 s. The server reported 3,135,273,696 of 3,135,273,696 model bytes in GPU memory. These are one-model synthetic prompt measurements. They do not establish the paired routing, owner assessment or 50-turn latency gates.


## Dedicated cross-model trial

The desktop server uses one request per model runner. Two resident runners may stream concurrently. With the live profile closed, run `uv run nyx parallel --profile live --repeats 5`. The trial warms both models, then starts the worker after the first content packet from the speaker. It measures intersecting first-to-last content intervals and switches between the two sources. These measurements demonstrate interleaved streams at the client. They cannot resolve individual GPU kernel execution.

At least 80% of 5–50 trials must show at least 50 ms of overlap, four switches and five chunks on each stream. Peak first-token delay must be below four seconds and within 1.5 times the maximum idle delay. The idle maximum must be at most 2.5 seconds and sampled RAM use below 85%. A missing, stale or failed report leaves the runtime on the sequential path. The separate 50-pair responsiveness target still applies.

Only eligible ordinary chat turns pair 4B speech with 14B evidence extraction. The worker sees completed history and the user's latest message, never a partial reply. Its separate run shares the chat lease and uses the daily background budget. If its result arrives within 1.25 seconds of the reply ending, the next review starts at reflection. Otherwise the worker is cancelled and the ordinary review can retry research. Pause, incoming turns, purge and shutdown interrupt the extra call. Both lanes retain dispatch receipts and cancellation barriers. Other models acquire both locks.
