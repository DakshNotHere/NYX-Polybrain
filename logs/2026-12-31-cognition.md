# Log 003 - Continuous cognition and updated assessment

31 December 2026. Built on the verified [independent worker checkpoint](2026-12-30-independent-workers.md) at `671574f`. The [runtime guide](../docs/guide.md) describes the scheduling and memory boundaries.

## One message, two revisions

The [live harness](../eval/agenda_trial.py) ran against isolated 4B and 14B models and temporary SQLite state. One message described a battery lasting 18 hours indoors and six outdoors and raised uncertainty about sampling. NYX selected the narrower question of whether both tests sampled at the same interval. The fixture supplied records and controlled process exits. It sent no further prompts.

1. An early run searched evidence already present and stopped without a new claim. That avoided a loop but missed an answer. The reasoning prompt now identifies previously searched material and asks for a testable claim when supported. A subsequent run reached a conclusion and revised it after restart.
2. In the final trial the lab log said ten minutes and the field note said one. The harness terminated the process with exit 77 after the candidate was saved. On restart the same pending task completed on attempt two. Evaluation retained the provisional conclusion that intervals differed.
3. An unrelated file produced zero extra model calls. A fixture correction identifying a transcription error woke the dormant investigation. The revised memory says both intervals matched. The previous summary became stale. The battery life difference remains unexplained.
4. After another restart a duplicate correction was indexed without further inference. SQLite integrity passed with no outstanding provider receipts.

[Recorded usage](../docs/reports/agenda.json) across six roles and ordinary background work totaled 18 calls, 7,678 input tokens and 1,443 output tokens in 135.48 seconds including the silence gate. Summed inference time was 126.626 seconds. This includes overlapping calls and is distinct from elapsed time. The offline suite passed 468 tests with the separately gated live test deselected.

## Assessment

The [original audit](2026-12-30-polybrain-progress-audit.md) weights remain 50/30/18/2. The weighted engineering estimate rose from 58.6% to 65.6%. These scores describe the broader project.

- P0 reached 62%. Persistent questions, independent review, recovery and revision improved goals 1 through 9. The question was strongly cued by a user. Multi-day novelty, sustained prioritization and self-directed development remain unproven.
- P1 reached 70%. Two measured model streams, shared durable findings and adaptive allocation support gains on 11-13 and 18. More than two simultaneous models remain unverified on hardware. No increase for personality quality.
- P2 reached 75%. Independent handoffs, pressure fallback, stream instrumentation and foreground latency support 24-26 and 28. Warm runs exclude expensive cache reloads. There is no new blinded quality study.
- P3 remains 4.2%. No external agency changes.

| Priority | ID | Goal | Dec 30 | Dec 31 |
|---|---:|---|---:|---:|
| P0 | 1 | Continuous background cognition | 70% | 85% |
| P0 | 2 | Autonomous intention formation | 60% | 70% |
| P0 | 3 | Recursive cognitive relay | 65% | 70% |
| P0 | 4 | Metacognition | 55% | 60% |
| P0 | 5 | Independent curiosity | 45% | 55% |
| P0 | 6 | Hypothesis generation and evaluation | 55% | 65% |
| P0 | 7 | Autonomous prioritization | 50% | 60% |
| P0 | 8 | Long-term research continuity | 45% | 55% |
| P0 | 9 | Independent belief formation and revision | 40% | 65% |
| P0 | 10 | Self-directed cognitive development | 35% | 35% |
| P1 | 11 | Multiple cooperating models | 85% | 90% |
| P1 | 12 | Shared persistent memory | 85% | 90% |
| P1 | 13 | Dynamic model allocation | 80% | 85% |
| P1 | 14 | Active contextual recall | 70% | 70% |
| P1 | 15 | Unified identity across models | 75% | 75% |
| P1 | 16 | Dynamic behavioural matrix | 60% | 60% |
| P1 | 17 | Long-term personality consistency | 55% | 55% |
| P1 | 18 | Genuine parallel generation | 50% | 85% |
| P1 | 19 | Functional self-awareness | 45% | 45% |
| P1 | 20 | Experience-driven personality development | 45% | 45% |
| P2 | 21 | Persistent runtime and database | 90% | 90% |
| P2 | 22 | Restart recovery and checkpoints | 90% | 90% |
| P2 | 23 | Replaceable model architecture | 85% | 85% |
| P2 | 24 | Inter-model communication | 85% | 90% |
| P2 | 25 | Resource management | 80% | 85% |
| P2 | 26 | Developer observability and HUD | 80% | 85% |
| P2 | 27 | Bounded research and tool execution | 70% | 70% |
| P2 | 28 | Conversational responsiveness | 60% | 70% |
| P2 | 29 | Information relay fidelity | 45% | 45% |
| P2 | 30 | Experimental validation against a single model | 40% | 40% |
| P3 | 31 | Operating-system interaction | 10% | 10% |
| P3 | 32 | External application interaction | 10% | 10% |
| P3 | 33 | Advanced voice interaction | 5% | 5% |
| P3 | 34 | Multimodal environmental perception | 0% | 0% |
| P3 | 35 | Messaging and external communication | 0% | 0% |
| P3 | 36 | Smart-home and physical integrations | 0% | 0% |
