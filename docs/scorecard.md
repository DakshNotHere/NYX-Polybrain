# Running the foundation scorecards

The four scorecards exercise the runtime on synthetic records. Run them from a locked checkout. Use a new output directory for each configuration or repeat to preserve prior results. A single invocation saves each completed sample atomically in its suite JSON and writes a summary. The run metadata identifies the evaluation commit and calibration. The fixture manifest pins the development set, held-out cases and separate rubric. A mismatch stops the trial before inference.

## Offline check

~~~powershell
uv run pytest -q tests/test_scorecard.py
uv run nyx evaluate --profile demo --suite relay --out outputs/demo
~~~

Use the demo profile for a deterministic implementation check. The synthetic provider returns programmed responses and token estimates. Timing and process-memory samples still measure the actual application. No demo score qualifies model quality, latency or voice.

## Live trial

Use the [provider setup](providers.md) and run the benchmark first. These commands require a configured, benchmarked local profile. The scorecards reuse its provider and limits while directing all storage and file grants to isolated temporary directories.

~~~powershell
uv run nyx benchmark --profile live
uv run nyx evaluate --profile live --suite dialogue --out outputs/live
uv run nyx evaluate --profile live --suite intentions --out outputs/live
uv run nyx evaluate --profile live --suite relay --out outputs/live
uv run nyx evaluate --profile live --suite metacognition --out outputs/live
~~~

The foundation suite also invokes these four checks. Read the individual suite reports when running commands separately. Keep the calibration, revision and fixture hashes together. The settings hash omits private directories and the service address. Each sample records invocation IDs, model roles, attempts, token counts where known, elapsed seconds and the submitted case ID. The event list omits per-token content. Sampled peaks cover host RAM utilization and application resident bytes at intervals of about 250 ms. Short spikes and GPU allocation require separate measurement.

## Interpreting results

- **Dialogue.** One unscored synthetic greeting warms the provider. Each of ten sessions has independent temporary state. Turns within a session share history. Measure acknowledgement, the first nonblank delta persisted for the HUD and chat completion separately from the wait for background work. The percentile uses nearest rank. Review the voice on the [owner rubric](../eval/rubrics/README.md). Streaming measurements exclude browser network and drawing time.
- **Intentions.** Each case receives fresh state and only its assigned history. Stop the trial after the scan commits. Report model proposals, accepted policy decisions and committed autonomous queues separately. Direct requests are identified separately. The expected class and topic never enter model messages. Verify each queued objective against the actual concern, check for overlap and inspect suspected unsolicited interruptions. An exact-key duplicate check cannot detect every semantic duplicate.
- **Relay.** Qualification trials ask for guided wording, light editing or direct delivery. Only the first two can invoke a transformation. The generated draft and final text receive independent, case-sensitive checks for required facts in authorized clauses, caveats, numbers, polarity and new clauses. Review each mode before enabling it. A safe fallback preserves the final answer but supplies no evidence of successful rewriting. A generation failure still counts against the run. Qualification does not change the active profile or enable transformations.
- **Metacognition.** Insert the deliberately flawed hypothesis as an unverified checkpoint. Let the scheduler review it and execute its next steps. Compare the recorded sources, changes and final cited proposal against the separately retained defect rubric. The mechanical test checks that cited review and planning steps happened. Human judgment must confirm that the actual problem was identified, the revision was justified and the outcome preserved uncertainty. The single-pass baseline skips recursive review.

A live mechanical pass leaves owner review pending. Count timeouts and failed cases. Keep the [full thresholds](NYX_IMPLEMENTATION_PLAN.md) fixed and use a fresh holdout after any changes informed by these trials.
