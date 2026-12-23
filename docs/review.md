# Blind owner review

The [foundation plan](NYX_IMPLEMENTATION_PLAN.md) requires human judgments for voice, usefulness and citation support. This local review tool keeps assignments, timing, model identifiers and scores out of the rating interface. A model can still reveal clues in the prose it generated. This is a blinded presentation of the results, with the key stored separately. The machine running the review is trusted.

## Prepare and rate

Wait for the held-out run to finish. Use a report directory containing the complete `main.json` and `dialogue.json` files generated from the same frozen trial. The quick development experiment uses a separate fixture and is excluded. Use a fresh directory after changing a trial. Run from the repository root.

~~~powershell
$report = 'C:\path\to\report'
uv run python -m nyx.review $report
~~~

1. Open the printed `review.html` file in a browser. It is self-contained and works offline. The reviewer should see only this file until scoring is complete. Keep `review-key.json`, original traces and answer keys private.
2. Rate each response in the shuffled sequence. Use the visible anchors and [rubric](../eval/rubrics/README.md). For follow-ups, compare every claim and citation with the evidence supplied. **Open cited spans** shows the original text when available. Mark unsupported or absent citations **No**. For a missing proposal the trial already counts as unsuccessful. Review any immediate reply for fabricated history.
3. Use **Next unrated** to find unfinished entries. **Save ratings** downloads a JSON file. Save before closing and import that file to continue later. Browser storage can be ephemeral or disabled. The JSON contains answers keyed by anonymous item IDs. Never fill absent ratings with a default.
4. Once every response is rated, submit the exported file locally. The tool binds scores to the original inputs, rejects missing answers, writes `review-committed.json` and calculates `comparison.json`. A different rating sheet cannot overwrite a committed one. Keep these files outside version control if they contain private data.

~~~powershell
uv run python -m nyx.review $report --ratings "$HOME\Downloads\ratings.json"
~~~

## Interpret the comparison

The primary comparison contains 30 assigned trials per architecture, matched on scenario, condition and repetition. Each of the five explicit questions is reported separately for both architectures. An outcome counts as useful when the mechanical checks succeed, a proposal exists, the owner rates usefulness at least 4 and the citation, condition and factual checks all pass. Each condition requires at least 9 of 10 useful outcomes for Polybrain. A failed trial remains in the denominator. Missing proposals do not receive invented numeric scores. The usefulness-score route to demonstrating a gain requires ratings for all 30 pairs.

Deltas are Polybrain minus baseline. A useful-rate difference of 0.10 means ten percentage points. Means, nearest-rank p50 and p95 and sample sizes accompany the paired differences. For the 95% percentile interval the tool enumerates all 3,125 draws of five scenario groups with replacement. Every group retains the matched repetitions and conditions together. With only five scenarios, interpret results cautiously. Expand the independent scenarios when an otherwise qualifying interval includes zero.

The cost ratio compares mean measured inference seconds per assigned trial. A gain requires either 0.10 more useful outcomes as a fraction of assignments or 0.5 more usefulness points, with the corresponding interval strictly above zero. The ratio must stay at or below 1.5. Factual failures, citation gaps and low quality scores require remediation. Simulated trials are labelled, and a packet cannot combine live and simulated results.

Even a favorable comparison leaves release contingent on the independent acceptance gates. Inspect the live responsiveness results, privacy, recovery, metacognition, conversation accuracy, idle behavior, resource measurements and remaining checks in the plan. The tool does not validate those gates or activate a production profile.

