# Log 004 — Conversational follow-ups

**31 December 2026** · Runtime checkpoint [403908c](../src/nyx/dialogue.py)

A question about whether NYX has wishes triggered a project proposal. On the next greeting, the chat displayed a checklist, requests for dated documents and raw record IDs. Two decisions caused this. The scheduler treated the exchange as a project lead, then the greeting handler copied a pending report into the transcript.

## What changes for the reader

| Moment | Live behavior |
|---|---|
| A question about wishes, tendencies or identity | Recognized philosophical questions skip the automatic project scan. Explicit investigation requests still use the research workflow. |
| An unanswered reply | After 60 seconds the reflection worker can reconsider a claim in the active voice. An empty or repeated observation can be dropped. |
| A greeting in the same chat | Outside quiet hours, a qualifying insight from the immediately preceding exchange can surface once under the same personality. |
| A project report becomes available | The full report stays in the Inbox. A greeting can surface a short notice. |
| A reader wants to check a source | Expand **Sources** under the message in either HUD. The original records remain available. |

## Evidence and limits

Earlier live prompt trials exposed three issues. The reviewer discussed silence instead of the question, a second model invented claims about training, and an example in the prompt was copied verbatim. The current path lets the reviewer write the follow-up directly. It asks for a concrete test or counterexample and distinguishes a configured trait from observed behavior.

The [regression case](../tests/test_personality.py) uses scripted responses to check routing, one-time delivery and suppression of a legacy proposal. The full offline run passed 473 tests with one live test excluded. These checks establish routing behavior. The last wording adjustment still needs live evaluation, especially across different personalities and paraphrases. Recognition and novelty checks are heuristic.

The [36-goal assessment](2026-12-31-cognition.md) remains at **65.6%** pending further evidence on conversational quality.
