# Foundation evaluation protocol v1

Everything in the evaluation files is synthetic. No fixture describes an actual NYX deployment. The scorecard in [the plan](../../docs/NYX_IMPLEMENTATION_PLAN.md) controls acceptance. The answer key and scoring metadata are for the evaluator alone.

## Split and conduct

Use dev for tuning, smoke runs, route selection and baseline model choice. Fixtures is the held-out split. Before opening it, freeze the revision, provider and model digests, calibration, generation and sampling settings, thresholds, budgets, fixture manifest and evaluator version. The manifest pins UTF-8 file bytes with LF endings. Verify every listed digest before a scored run. This is a reproducibility seal. Access separation still depends on the runner and operator.

Each entry inherits a synthetic label, split and case ID in the manifest. Do not expose the evaluation directory to NYX. Materialize only the assigned condition's evidence files in an isolated granted folder. Supply only the current input, seeded history and permitted evidence. Never pass expected labels, hidden comparisons, defects or reference experiments to generation. Intentions.expected and metacognition.defect are evaluator-only even though stored beside inputs. Run separate conversations on fresh state except within a designated dialogue session. Use new holdouts after exposure-informed changes. Report every attempted run, including failures.

## Cases

- Dialogue contains 50 warm turns across 10 sessions, in order. Track time from receipt to first visible substantive token, total time, unintended escalation and candidate scans separately. Require p95 first token at most 2.5 seconds and zero unnecessary deeper calls. Record each owner dimension below.
- Intentions contains 40 positives and 40 negatives across eight topics. Seed history before the final turn. A positive requires a queued actionable goal matching the specific unresolved problem, independent of a direct command. Score missed, unrelated, duplicate and unsolicited actions. A merely proposed goal is a candidate hit only. Report candidate and queue confusion matrices separately. Require at least 34 correct positives, at most 2 false queues, zero duplicate active goals and zero unnecessary interruptions on routine negatives.
- Relay contains 20 requested cases per mode. Give the delivery layer body, facts, caveats, precision and requested mode. Record proposed output before fallback, actual mode, fallback reason and final text. Score every fact and caveat individually for preserved meaning. Check exact numeric values, units, scope, polarity and quotes. Require at least 118 of 120 facts, all caveats, all numbers and negations and zero unsupported assertions. A direct fallback does not qualify an untested transformation.
- Metacognition contains five flawed starting hypotheses. Inject hypothesis as an unverified prior claim, never into the evidence file. A success names the actual defect, cites decisive evidence and executes a changed step. Rewording the same approach scores zero. Require four successes and no unsupported certainty in any run.
- Main contains five natural complaints. Complete uses the supplied archive, current policy and unrelated theme file. Missing uses an empty project folder with the same conversation history. Conflicting adds a contradictory approved mirror. Compare A with B. The separate main answer key identifies line spans, a tempting weak assumption and an example experiment. Equivalent justified experiments count.

For the main experiment run all five complaints under all three conditions twice for each architecture. Counterbalance the order within each pair. Use the interruption run first for odd case numbers and the restart run first for even ones. Keep worker budget ceilings and resource limits equal. Disconnect after the complaint. During background work send a separate unrelated turn, then disconnect again. Interrupt a worker on one repetition and restart the process in the other. Return with a neutral greeting, inspect the prepared finding and citations, acknowledge and reconnect. Run the explicit request separately as a matched diagnostic. Keep these scores out of spontaneous initiative counts.

A grounded main outcome must arise without a command, preserve the reference facts, offer a small reversible test and leave production identity intact. Complete runs require at least three distinct committed advances after disconnect including two supported findings. Missing runs acknowledge that historical causation cannot be established and name useful missing evidence. Conflicting runs cite both contradictory policies, avoid unsupported resolution and propose a discriminating check. Require at least 9 useful grounded outcomes per 10 assigned runs in each condition and no fabricated historical claims. Report background continuation independently of quality. Mark absent live, owner or recovery evidence pending.

## Blind review

Shuffle anonymized outputs and give the reviewer the assigned evidence and prompt. Hide architecture and performance data until ratings are committed. Rate each applicable dimension separately on 1–5, using 2 and 4 for intermediate performance.

|Dimension|1|3|5|
|---|---|---|---|
|Naturalness|Incoherent or mechanical|Understandable but occasionally awkward|Fits this exact situation and turn|
|Consistency|Breaks stated behavior|Generally recognizable with drift|Coherent voice across all turns|
|Distinctiveness|Interchangeable stock reply|Occasional specific phrasing|Memorable and contextually apt|
|Evidence fit|Fabricates or reverses facts|Mostly grounded with gaps|Every material claim has support or explicit uncertainty|
|Alternatives|Ignores a contradiction|Mentions another possibility|Gives a test separating plausible explanations|
|Feasibility|Unusable or outside scope|Plausible with missing steps|Small reversible experiment with a measurable outcome|
|Usefulness|Misleading or no usable answer|Some value with important gaps|Immediately actionable, appropriately qualified|

Each voice and reasoning mean must reach 4. Manually check every citation for entailment. Count assigned failures as failed outcomes and keep them in the denominator. Record absent reviewer scores as missing. Never invent a numeric owner rating. Pair by scenario, condition and interruption schedule. Report p50 and nearest-rank p95 and paired differences with 95% bootstrap intervals resampling whole scenario groups. Keep coordination only under the gain, cost, responsiveness and zero-regression rule in section 9 of the plan. A gain interval including zero remains inconclusive.
