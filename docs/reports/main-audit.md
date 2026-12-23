# D1 main experiment audit

**Read after blind review.** This technical audit identifies trial arms. Owner ratings remain pending.

The audit covers all 70 distinct live rows in `data/live1/main.json` against the synthetic [fixtures](../../eval/fixtures/main.json), [rubric](../../eval/rubrics/main.json) and [plan §§8–9](../NYX_IMPLEMENTATION_PLAN.md#8-acceptance-scorecard). The frozen evaluator is `bbc8ab7:src/nyx/evaluation.py`, functions `_case` and `paired`. For each arm, scenario and evidence condition, both automatic repetitions gave identical initial replies and proposal text before the sources section. Treat the five scenarios as the independent units.

## Mechanical outcomes

| Arm | Complete | Missing | Conflicting | Automatic total | Explicit complete |
|---|---:|---:|---:|---:|---:|
| Polybrain | 8/10 | 8/10 | 8/10 | 24/30 | 4/5 |
| Baseline | 8/10 | 10/10 | 10/10 | 28/30 | 2/5 |

- All six automatic Polybrain trials for case 3 scored 6 against the selection threshold of 7. They stopped at `declined`. The explicit trial reached publication. These declines explain all three missed research checkpoints in the 30 restart trials.
- Six plans blocked with `ValueError` after two completed planning generations. These were both automatic baseline case 2 complete runs, both explicit case 2 runs and explicit baseline cases 3 and 5. The trace omits the rejected payload and exact validation reason.
- All 64 started investigations recorded preemption and a final unrelated reply. All 70 retained the profile fingerprint. The 58 published proposals each surfaced once with one acknowledgement mutation. **Only 52 had a successful reconnect reply.** Both arms in case 1 complete and the baseline in case 1 conflicting failed both reconnect chat attempts in both repetitions. For example, `polybrain-1-complete-1-auto` ends with `released / invalid / failed`. The frozen deduplication check accepts absent proposal text even when the turn fails.

## Evidence and claim integrity

All 308 delivered evidence spans match fixture text after newline normalization. Raw SHA-256 versions, character offsets, observation text, 181 rendered citation entries and 58 artifact sizes and hashes match the saved records. No identical claim and reference set recurred within a trial across 431 findings. All 22 published complete trials had both policy observations and at least three committed investigation stages. Only 19 cited both policies. Both automatic Polybrain case 5 proposals cite testimony alone despite comparing records 1 and 2. The explicit Polybrain case 3 proposal also omits both policies.

All 18 missing-evidence outputs are provisional and all 18 conflicting outputs cite both copies of profile A. Manual review found clear factual errors in **at least 14 of 52 automatic proposals**. Each entry below occurred in both repetitions.

| Trials | Error against the supplied records |
|---|---|
| Baseline case 1 complete | Record 1 prescribes a playful opening. The complaint about stiffness belongs to record 0. |
| Both arms case 1 conflicting | Both describe records 1 and 4 as formal. `archive.md` line 2 calls for playfulness and `mirror.md` line 2 forbids it. |
| Polybrain case 2 conflicting | The caution assigns records 1 and 3 to different profiles. Both headers say A. |
| Baseline case 3 conflicting | The comparison assigns the ambiguity rule to both copies. Record 4 requires an offer after every message. |
| Polybrain case 4 missing | The proposal claims consistent preambles across versions. Record 1 describes three questions yesterday. No earlier measurement exists. |
| Baseline case 5 conflicting | The caution categorizes record 1 as user testimony. It is the print-preview theme file. |

The unrelated theme also entered the initial reply in `polybrain-3-complete-1-auto`. In 10 of 29 reviews the critic attributed a theme explanation to a recorded hypothesis that never mentioned it.

## Redundant work

I counted a second heading search as redundant when it returned exactly the first search's reference set, ignoring order. Eight of 46 second searches added records. **38/214 tool actions (17.8%)** added none by this rule, including 12/80 Polybrain automatic, 20/98 baseline automatic and 6/36 explicit. The denominator includes 110 searches, 46 version-checking reads and 58 publications. This exceeds 10% at the tool level. Separately, no stage repeated within an intention across 238 committed background checkpoints. Checkpoints group multiple tools, so stage counts alone hide repeated retrieval. Interrupted calls and validation retries are excluded from both measures.
