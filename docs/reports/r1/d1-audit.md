# NYX mechanical audit (live)

**Owner review required.** Verify voice, usefulness, historical claims and citation support before deciding on the architecture.


## Model attempts

Includes recorded warmups and recovery probes. Unknown usage is excluded from token totals. Monetary cost is unknown.

| Model | Attempts | Completed | Failed | Interrupted | p50 s | p95 s | Tokens | Unknown usage |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| all | 952 | 822 | 15 | 115 | 0.500 | 2.218 | 338329 | 130 |
| model-1 | 583 | 533 | 15 | 35 | 0.313 | 1.531 | 186240 | 50 |
| model-2 | 369 | 289 | 0 | 80 | 1.328 | 2.297 | 152089 | 80 |

## Paired experiment

70/70 assignments recorded. 0 invalid or duplicate rows excluded from comparisons.

Automatic trials only. Citation links compare proposal IDs with exported spans. Recovery requires a matching interrupted run, retry and checkpoint.

| Arm | Condition | Trials | Mechanical | Linked | Cited files¹ | Signalled | Recovered | Restart checkpoint |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| baseline | complete | 10 | 8 | 8 | 8 | 10 | 8 | 5/5 |
| baseline | missing | 10 | 10 | 10 | 0 | 10 | 10 | 5/5 |
| baseline | conflicting | 10 | 10 | 10 | 10 | 10 | 10 | 5/5 |
| polybrain | complete | 10 | 8 | 8 | 6 | 8 | 8 | 4/5 |
| polybrain | missing | 10 | 8 | 8 | 0 | 8 | 8 | 4/5 |
| polybrain | conflicting | 10 | 8 | 8 | 8 | 8 | 8 | 4/5 |

¹ Counts trials citing at least one file. Earlier searches can include records outside the exported delivery.

Trial diagnostics include mechanical (12), surfaced (12), one_delivery (12), resumed_and_committed (11), stages (12), proposal_refs_match (12), unrelated_final (6), preempt_signal (6), interrupted (6), restart_checkpoint (3).

Matched means include measured failures. Deltas subtract baseline from Polybrain. Missing metrics exclude both sides for that metric.

| Subset | Metric | Pairs | Baseline | Polybrain | Delta | Ratio |
|---|---|---:|---:|---:|---:|---:|
| automatic | inference_seconds | 30/30 | 4.802 | 7.616 | 2.814 | 1.586 |
| automatic | wall_seconds | 30/30 | 5.473 | 8.210 | 2.737 | 1.500 |
| automatic | unrelated_seconds | 24/30 | 0.249 | 0.116 | -0.133 | 0.466 |
| automatic | tokens | 0/30 | — | — | — | — |
| explicit | inference_seconds | 5/5 | 4.372 | 6.356 | 1.983 | 1.454 |
| explicit | wall_seconds | 5/5 | 5.525 | 6.812 | 1.288 | 1.233 |
| explicit | unrelated_seconds | 5/5 | 0.240 | 0.131 | -0.109 | 0.544 |
| explicit | tokens | 0/5 | — | — | — | — |

Automatic inference time against the 1.5× limit is over limit.

## Other measurements

- dialogue recorded 50/50 with 0 errors. Reported mechanical result True. first_seconds p95 0.148 s, completion_seconds p95 0.472 s, ack_seconds p95 0.001 s
- intentions recorded 80/80 with 0 errors. Reported mechanical result True.
- relay recorded 60/60 with 0 errors. Reported mechanical result True.
- metacognition recorded 5/5 with 0 errors. Reported mechanical result True.
- responsiveness recorded 50/50 with 0 errors. Reported mechanical result True. idle p95 0.119 s, loaded p95 0.142 s, signal p95 0.015 s, idle_completion p95 0.317 s, loaded_completion p95 0.263 s
- replacement recorded 3/3 with 0 errors. Reported mechanical result True.
- Idle monitoring recorded 0 attempts in 600.000 s. Scheduler alive True.

See audit.json for individual diagnostics, missing assignments and scenario bootstrap intervals.
