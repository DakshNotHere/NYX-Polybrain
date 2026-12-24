# Autonomous follow-up on a missed reminder

The run used synthetic documents and real local Ollama inference at commit `76a8617`. The fixture is case 3 in [the replication set](../../eval/replication/main.json). The run ID is `polybrain-3-conflicting-2-auto`.

> I'm missing the Beacon reminders again because they vanish before I can read them.

The 4B conversation model asked whether the problem affected a particular notification or all of them. The user gave no investigation command. Two earlier synthetic reports mentioned reminders disappearing.

1. After the client disconnected, the 9B reflection model proposed a follow-up. The selection score was 10 against a threshold of 7. The runtime saved the intention and a research checkpoint.
2. A new process resumed from disk. A separate greeting interrupted reasoning. The 4B model handled the greeting and the 9B worker retried the interrupted step.
3. The current document specified a timeout. Two copies of the earlier instructions disagreed about whether a reader had to close a notification. The worker initially attributed the issue to the timeout. Review identified the disputed accounts. Its distinction between a timeout and automatic hiding was weak, since both can occur without user input.
4. The final proposal quoted all three documents, flagged the conflict and suggested comparing dated originals and replaying the same input. It proposed checking whether all ten notifications remained visible until dismissal. This was a proposed experiment. NYX did not change any reminder settings or perform the ten checks.
5. The output was verified against its recorded SHA-256 digest, returned on a neutral greeting and acknowledged. A subsequent reconnect produced a successful reply without delivering it again.

## Results across the replication

Each architecture received 30 automatic trials plus five explicit requests. Both finished all 35 mechanically. The [additional audit](../../eval/ablation_report.py) checks evidence, interruption recovery, receipts, conflict labels and whether the proposed check contains a digit. That last rule can flag valid binary tests or numbers written as words. These counts cannot establish subjective usefulness.

| Automatic trials passing additional checks | NYX | Fixed model |
|---|---:|---:|
| Complete records | 10/10 | 6/10 |
| Missing records | 8/10 | 8/10 |
| Conflicting records | 10/10 | 0/10 |
| Total | 28/30 | 14/30 |

Mean inference time was 5.748 seconds for NYX and 3.389 seconds for the fixed model. The ratio of 1.696 exceeded the 1.5 target. The mean paired difference was 2.358 seconds, with a scenario-grouped 95% bootstrap interval of 2.190 to 2.526 seconds. The analogous interval for the difference in additional check pass rates was +20 to +66.7 percentage points. Five scenarios offer limited generalization.

The routing policy retains a single synthesis for ordinary live investigations and separate review for competing headings. The owner-deferred voice and usefulness scores remain unknown. The replication predates the guard on unsolicited feedback and the default HUD change. Some immediate replies contained unrequested advice. The later guard can fall back to a generic question. No claim of full release qualification follows from these results.

## Replay

With the local live profile benchmarked, run the following commands from the checkout. Use a new output directory. The replication commands run synthetic inputs in temporary profiles. The desktop application does not need these commands for normal use.

~~~powershell
uv run nyx evaluate --profile live --suite replication --out outputs/replication
uv run python eval/ablation_report.py outputs/replication --out outputs/replication/audit.json
~~~
