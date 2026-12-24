"""Deterministic synthetic responses. Never imported by a live provider."""

import re

from .cognition import Candidate, Experiment, Hypothesis, Proposal, Review, words


def simulate(schema, records, context):
    text = records[0]["text"]
    files = [i for i, r in enumerate(records) if r["kind"] == "file"]
    user = [i for i, r in enumerate(records) if r["kind"] == "statement"]
    refs = (user[:2] + files[:3]) or [0]
    if schema is Candidate:
        earlier = [i for i in user if i and words(text) & words(records[i]["text"])]
        concern = bool(
            re.search(
                r"\b(miss|worse|lost|flat|generic|terrible|inferior|breaks?|fails?|failure|broken|problem|failing|unreliable|keeps?|slow|stuck|frustrat\w*|bland|dull|weaker|lacks?|repetitive|less|used to|stopped|wrong|forgot\w*)\b",
                text,
                re.IGNORECASE,
            )
        )
        topic = (
            " ".join(
                sorted(
                    set.intersection(words(text), words(records[earlier[0]]["text"]))
                )
            )
            if earlier
            else text
        )
        return Candidate(
            pursue=concern
            and bool(earlier)
            and "don't investigate" not in text.lower(),
            topic=topic[:100] or text[:100],
            objective="Investigate the recurring concern — " + text[:180],
            reason="Related previous reports of an unresolved change.",
            gap="Which project changes explain the difference?",
            finish="A comparison with sources and a reversible test.",
            search=" ".join(sorted(words(text)))[:200] or text[:100],
            support=[0] + earlier[:2],
            relevance=2,
            usefulness=2,
            novelty=1,
            urgency=0,
            cost=1,
            diminishing=0,
        )
    if schema is Hypothesis:
        return Hypothesis(
            explanation="A single configuration change could explain the reported regression.",
            test="Check dated revisions for correlation.",
            alternative="The situations may differ between reports.",
            citations=refs,
        )
    conflicting = any(
        re.search("contradict|conflict|dispute", records[i]["text"], re.IGNORECASE)
        for i in files
    )
    if schema is Review:
        return Review(
            defect="A report alone cannot isolate cause. The comparison lacks a controlled replay.",
            change="Separate observations from attribution and test one change at a time.",
            citations=refs,
            disposition="conflicting" if conflicting else "uncertain",
            action="revise",
            query="controlled replay",
        )
    if schema is Experiment:
        proposed = simulate(Proposal, records, context)
        return Experiment(**proposed.model_dump(exclude={"comparison", "caution"}))
    if schema is Proposal:
        return Proposal(
            comparison="Records describe the reported issue, but do not establish a single cause.",
            caution="Conflicting accounts need dated originals."
            if conflicting
            else (
                "The project records are missing. Request a dated example."
                if not files
                else "The records do not control for differences in context."
            ),
            recommendations=[
                "Preserve the current setup and reproduce the earlier behavior in an isolated profile.",
                "Compare the profiles against identical inputs before adopting any change.",
            ],
            check="Blind-rate ten paired examples for the reported difference and accuracy.",
            citations=refs,
            confidence="conflicting" if conflicting else "provisional",
        )
    raise ValueError("unsupported simulation")
