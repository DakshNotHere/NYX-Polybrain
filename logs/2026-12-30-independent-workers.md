# Independent worker trials

30 December 2026. Phase 1 engineering record. Baseline at `9844dcc`. These observations apply to the isolated profiles only.

## What changed

The old scheduler allowed one running task and a second extraction on the same chat lease. The dispatch loop now owns multiple independent leases, renews each separately and preserves one FIFO transcript. The provider tests groups of configured runners for interleaved decoding. It takes model locks in a consistent order for exclusive work and recovery. [Provider notes](../docs/providers.md) cover the qualification gate, lane borrowing and controls.

Each review can begin with source-bound evidence while speech streams. Only finalized input enters the extraction. Its result is saved to the review task before reflection consumes it. New messages reclaim borrowed speech capacity. Unstarted obsolete reviews can be coalesced. An interrupted review with a checkpoint keeps its work. The existing daily allowance, withdrawal rules, task budgets, token validation and single-writer transactions still apply.

## Measurements

Windows, RTX 5080, 32 GB RAM, local Ollama with one request per model, qwen3.5:4b and qwen3:14b. Synthetic solar-panel arithmetic followed by a question about measuring a tree. Each row is an individual observation. Models, outputs and system load varied. First visible text and completion are measured from message submission. Token counts exclude unknown usage on interrupted calls.

| Run | First text | Complete | Outcome |
| --- | ---: | ---: | --- |
| Original scheduler | 438 ms | 2359 ms | New message cancelled reflection after 170 ms. |
| Independent leases, both GPU resident | 266 ms | 3328 ms | Reflection and evaluation overlapped speech by 1531 and 938 ms. Completion regressed. |
| Partial offload, early review on a separate lease | 219 ms | 1219 ms | All 12 calls completed. 3619 input and 600 output tokens. 985 ms client overlap, 21 switches. |
| Speaker lending and provider timestamps | 453 ms | 1453 ms | 8 completed calls, 2539 input and 459 output tokens, one interrupted. Reflection and speech shared 931 ms and 17 switches by Ollama creation time. Evaluation also progressed alongside reflection. |

The [live harness](../eval/worker_trial.py) runs each case in a fresh directory. Pause released a running review, then resume finished the same task. A child exited without cleanup during two active streams. Reopening recorded two interrupted runs and completed 11 calls (3333 input and 509 output tokens), with both final answers present and SQLite integrity verified. These cases preceded the speaker lending change. See the final verification below.

## Negative results and limits

- The first simultaneous-start calibration measured a 3.25 s cold idle request. Subsequent trials rewarm the speaker after worker loading and report cold start separately.
- At 8192 context with full GPU placement, interleaved output passed the overlap test but a warm foreground arrival took up to 310 ms against 110 ms idle. That missed the 1.5x latency gate.
- The hardware planner selected 27 of 40 worker layers for GPU placement. Five trials passed with 744-764 ms of overlap. The longer run stopped on pair 9 at 85.3% RAM.
- At 4096 context with 33 worker layers on GPU, a repeat stopped on pair 20 at 85.8% RAM. Both incomplete endurance runs failed qualification.
- With desktop-style q8_0 KV caching at 4096 context, 15 pairs showed overlap on both clocks before RAM reached 85.1%. The provider reported an 8192 MiB prompt cache. This prompted a separate cache reclamation experiment.
- Packet creation and receipt windows provide independent observations of interleaved model output. They do not resolve GPU kernels. Token counts on interrupted requests remain unknown. Multi-model groups beyond two have synthetic coverage only.
- The first regression run caught six claim-hook failures. Publishing the active lease before invoking the hook fixed the crash tests. The next full run passed 444 offline tests and a later run passed 447. An intermediate run passed 452 offline tests with one live smoke test deselected. All 18 parallel and desktop HUD tests passed after tightening the server timing check. Ruff, mypy and Node syntax checks passed.

## Endurance and recovery

[50 paired samples](../docs/reports/parallel-50.json) used Ollama 0.40.26, q8_0 KV caching, 4096 context per runner and a 27-layer GPU request for the 14B worker. All pairs showed interleaved output on both the Ollama creation clock and the local arrival clock. The common server interval ranged from 772 to 1147 ms. Sampled RAM peaked at 83.8%. Eight cache reloads cost 35.96 seconds. Measured requests including reloads used 23,082 input and 17,538 output tokens, excluding initial warmup and calibration.

| Population | Idle first token p95 | Loaded first token p95 | Ratio |
| --- | ---: | ---: | ---: |
| All 50 matched pairs | 307 ms | 154 ms | 0.50 |
| Excluding the eight pairs immediately after a reload | 110 ms | 153 ms | 1.40 |

The all-pair idle tail includes post-reload costs. Median first-token latency increased from 87 to 130 ms under contention. Median completion increased from 928 to 1078 ms. All 50 arrived during ongoing background work. The benchmark uses synthetic enumeration for timing. Semantic progress is checked separately.

The final two-turn experiment completed 12 model calls with 3405 input and 543 output tokens. Research and conversation overlapped for 1148 ms by provider timestamps with 15 switches. Independent review retained the correct combined solar yield of 100 Wh. The second reply began after 226 ms and completed after 1388 ms. Host peaks sampled during this run were 94.4% CPU, 83% RAM, 92% GPU utilization and 15.08 GB VRAM. These are machine-wide peaks. One faster answer cannot establish a general quality improvement.

The pause probe took 7 ms to release the scheduler task. This measures local cancellation acknowledgement. The interrupted request still needed a provider barrier. The resumed task finished, with seven successful calls and one interrupted call across the experiment.

The final crash probe terminated a child process during a live chat and a live review. Both tasks recovered from their original IDs and reached completed status. The run table recorded two interrupted revisions and 14 completed calls with 3977 input and 627 output tokens. All three fresh trial databases passed integrity checks. No provider receipts remained. Existing profiles and external files were excluded.

The Phase 1 checkpoint passed 454 offline tests. Ruff, mypy and JavaScript syntax checks passed. The separate live experiments above used only the dedicated test endpoint.
