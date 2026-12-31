"""Evidence-driven idle research. Reuse intention leases, budgets and provenance."""

import json
import re
from typing import Literal

from pydantic import Field

from . import dialogue, personality
from .cognition import Short, goal_key, words
from .core import Strict, encode, uid
from .providers import estimate
from .store import Limit


class Opportunity(Strict):
    kind: Literal["contradiction", "uncertainty", "open_question", "none"]
    question: str = Field(max_length=190)
    query: str = Field(max_length=100)
    reason: str = Field(max_length=220)
    value: int = Field(ge=0, le=5)
    cost: int = Field(ge=0, le=5)


class Move(Strict):
    action: Literal["test", "search", "sleep"]
    claim: str = Field(max_length=260)
    query: str = Field(max_length=100)
    missing: str = Field(max_length=180)
    support: list[int] = Field(max_length=6)


class Review(Strict):
    decision: Literal["retain", "conflict", "search", "sleep"]
    reason: Short
    query: str = Field(max_length=100)
    notify: bool


def similar(a, b):
    left, right = words(a), words(b)
    return bool(left and right and len(left & right) / len(left | right) >= 0.72)


def verify(rt, t, refs):
    if not rt.s.current(t) or not refs or not all(rt.mem.valid(k) for k in refs):
        raise Limit("source withdrawn")


def identity(rt, t, owner):
    revision, body = personality.load(rt.s, owner)
    t["identity"] = {"id": owner, "revision": revision}
    return body


async def discover(rt, t):
    s = rt.s
    d = json.loads(t["payload"])
    owner = d["personality"]
    body = identity(rt, t, owner)
    sample, links = dialogue.recent(rt, d["session"], d["answer"])
    if not sample or s.get("turns", d["answer"])["status"] != "final":
        raise Limit("source withdrawn")
    old, prior = dialogue.previous(rt, d["session"], owner)
    refs = list(dict.fromkeys(links + prior + d.get("refs", [])))
    verify(rt, t, refs)
    # Earlier grounded conclusions are hypotheses, never independent evidence.
    related = [
        r
        for r in rt.mem.recall(sample[-2][1] if len(sample) > 1 else sample[-1][1], 4)
        if r["kind"] in ("summary", "statement", "correction") and r["id"] not in refs
    ]
    context = {
        "chat": sample,
        "reflection": d.get("observation", ""),
        "previous": old,
        "related": [r["text"][:160] for r in related],
    }
    refs.extend(r["id"] for r in related)
    msgs = dialogue.prompt(
        rt,
        body,
        "planning",
        "Identify the single most valuable unresolved question that can be investigated using local records. "
        "Look for a contradiction or a decision resting on an uncertain claim. Prefer falsifiable questions. "
        "Use none for greetings, settled questions, speculation about the user or no useful work. "
        "Give literal search terms from the records, expected value and investigation cost from 0 to 5.",
        context,
        256,
    )
    result = await rt.infer(
        t,
        "planning",
        msgs,
        Opportunity(
            kind="none", question="", query="", reason="", value=0, cost=0
        ).model_dump_json(),
        Opportunity,
        maximum=256,
    )
    query = result.query.strip()
    question = result.question.strip()
    score = result.value - result.cost + int(result.kind == "contradiction")
    with s.tx():
        verify(rt, t, refs)
        reason = "low value"
        key = None
        if (
            result.kind != "none"
            and score > 0
            and question
            and words(query) & words(encode(context))
        ):
            existing = s.rows("select title,state from intentions")
            if any(
                similar(row["title"], question)
                or goal_key(json.loads(row["state"]).get("initial_query", ""))
                == goal_key(query)
                for row in existing
            ):
                reason = "duplicate"
            else:
                key = rt.relay.create(
                    question,
                    question,
                    result.reason,
                    [s.get("turns", d["turn"])["source"]],
                    query,
                    "Retain only a reviewed, source-linked observation or record the remaining uncertainty.",
                    min(10, score + 2),
                    owner=owner,
                    agenda=result.kind,
                    evidence=refs,
                )
                reason = "selected" if key else "deferred or declined"
        s.event(
            "curiosity", "nyx", task=t["id"], intention=key, score=score, reason=reason
        )
        s.finish(t, reason, refs)


def evidence(rt, t, g, state, refs):
    query = state["query"]
    hits = rt.relay.tool(
        t,
        {
            "tool": "search",
            "query": query,
            "scope": "all",
            "limit": min(rt.cfg.research_hits, 15),
        },
    )
    raw = [
        r
        for r in hits
        if r["kind"] in ("file", "statement", "correction", "observation")
    ]
    ids = list(dict.fromkeys(state["sources"] + [r["id"] for r in raw] + refs))
    ids.sort(
        key=lambda k: (k in state.get("examined", []), rt.mem.read(k)["kind"] != "file")
    )
    return [
        r
        for k in ids
        if (r := rt.mem.read(k))["kind"]
        in ("file", "statement", "correction", "observation")
    ]


def pack(rt, body, role, instruction, context, records, saved):
    msgs = dialogue.prompt(rt, body, role, instruction, {"chat": [], **context}, 320)
    visible: list[dict] = []
    for r in records:
        item = {"index": len(visible), "kind": r["kind"], "text": r["text"][:500]}
        msgs[1]["content"] = encode({**context, "records": [*visible, item]})
        if estimate(msgs) + 320 <= rt._context:
            visible.append(item)
            saved.append(r["id"])
    msgs[1]["content"] = encode({**context, "records": visible})
    return msgs, visible


def grounded(claim, records):
    text = " ".join(r["text"] for r in records)
    numbers = lambda x: set(re.findall(r"\b\d+(?:\.\d+)?%?", x))
    return bool(words(claim) & words(text)) and numbers(claim) <= numbers(text)


async def investigate(rt, t):
    s = rt.s
    key = t["intention"]
    g = s.get("intentions", key)
    state = json.loads(g["state"])
    refs = json.loads(g["refs"])
    verify(rt, t, refs + state["sources"])
    body = identity(rt, t, state["personality"])
    review = state["next"] == "evaluation"
    context = {
        "question": g["title"],
        "reason": g["reason"],
        "prior": state.get("prior"),
        "missing": state.get("missing", ""),
        "queries": state.get("terms", []),
    }
    selected: list[str] = []
    result = None
    candidate = state.get("candidate")
    if review:
        context["candidate"] = candidate["claim"]
        records = [
            rt.mem.read(k)
            for k in dict.fromkeys(candidate["refs"] + candidate["context"])
        ]
        msgs, visible = pack(
            rt,
            body,
            "evaluation",
            "Independently try to disprove the candidate. Retain only if supported by these records. "
            "Use conflict if sources disagree and the claim describes their disagreement. Search with a different query for missing evidence or sleep. "
            "Notify only for a consequential change or decision. Give a short reason.",
            context,
            records,
            selected,
        )
        if not set(candidate["refs"]).issubset(selected):
            raise Limit("context allowance")
        result = await rt.infer(
            t,
            "evaluation",
            msgs,
            Review(
                decision="sleep", reason="Uncertain", query="", notify=False
            ).model_dump_json(),
            Review,
            maximum=320,
        )
    else:
        records = evidence(rt, t, g, state, refs)
        msgs, visible = pack(
            rt,
            body,
            "reasoning",
            "Investigate the question from the supplied records. You have ALREADY searched for these records. "
            "If evidence answers any part, choose action test. Give the concrete answer as claim and cite the record indices in support. "
            "Preserve literal quantities as written. Include contradictions, distinguish observations from causes, and reconsider any prior conclusion. "
            "Only choose search if a different query could uncover a missing source. Sleep if new data is needed. Never invent evidence.",
            context,
            records,
            selected,
        )
        fresh = set(selected) - set(state.get("examined", []))
        if fresh:
            result = await rt.infer(
                t,
                "reasoning",
                msgs,
                Move(
                    action="sleep",
                    claim="",
                    query="",
                    missing="No evidence",
                    support=[],
                ).model_dump_json(),
                Move,
                maximum=320,
                record_count=len(selected),
            )
    with s.tx():
        refs = list(dict.fromkeys(refs + state["sources"] + selected))
        verify(rt, t, refs)
        state["sources"] = list(dict.fromkeys(state["sources"] + selected))
        state["next"] = None
        reason = "no new evidence"
        query = ""
        if isinstance(result, Move):
            state.setdefault("terms", []).append(state["query"])
            state["examined"] = list(
                dict.fromkeys(state.get("examined", []) + selected)
            )
            state["missing"] = result.missing
            reason = "waiting for evidence"
            if result.action == "test":
                indices = list(dict.fromkeys(result.support))
                if (
                    not indices
                    or not all(0 <= i < len(selected) for i in indices)
                    or not grounded(result.claim, [visible[i] for i in indices])
                ):
                    reason = "unsupported candidate"
                else:
                    cited = [selected[i] for i in indices]
                    state["candidate"] = {
                        "claim": result.claim,
                        "refs": cited,
                        "context": selected,
                    }
                    rt.relay.finding(key, "hypothesis", result.claim, refs, "untested")
                    state["next"] = "evaluation"
                    reason = "independent review"
            elif result.action == "search":
                query = result.query
        elif isinstance(result, Review):
            state["missing"] = result.reason
            s.q(
                "insert into reviews values(?,?,?,?,?,?)",
                (uid(), key, result.reason, result.decision, encode(refs), s.now()),
            )
            reason = "review declined"
            if result.decision == "search":
                query = result.query
            elif result.decision in ("retain", "conflict"):
                reason = consolidate(rt, g, state, refs, result)
        if query.strip():
            reason = "repeated query"
            if (
                words(query)
                and not any(similar(query, q) for q in state["terms"])
                and words(query) & words(encode(context) + encode(visible))
            ):
                state["query"] = query
                state["next"] = "research"
                reason = "follow evidence"
        if state["next"] and g["steps"] + 1 >= rt.cfg.max_steps:
            state["next"] = None
            reason = "step allowance"
        state["stop"] = None if state["next"] else reason
        s.q(
            "update intentions set state=?,steps=steps+1 where id=?",
            (encode(state), key),
        )
        s.finish(t, reason, refs, "queued" if state["next"] else "completed")
        if state["next"]:
            s.enqueue("inquiry", {}, key, g["priority"])
        s.event(
            "inquiry", "nyx", intention=key, decision=reason, following=state["next"]
        )


def consolidate(rt, g, state, refs, review):
    s = rt.s
    claim = state["candidate"]["claim"]
    prior = state.get("prior") or {}
    confidence = "conflicting" if review.decision == "conflict" else "provisional"
    if (
        prior
        and confidence == prior["confidence"]
        and claim.casefold() == prior["claim"].casefold()
    ):
        state.update(prior)
        return "unchanged conclusion"
    key = g["id"]
    memory = rt.mem.add(
        claim, "summary", "inquiry/" + key, refs=refs, confidence=confidence
    )
    state.update(memory=memory, confidence=confidence, claim=claim)
    if prior.get("memory") and rt.mem.valid(prior["memory"]):
        rt.mem._retire([prior["memory"]])
    rt.relay.finding(key, "summary", claim, refs, confidence)
    if review.notify and (confidence == "conflicting" or prior):
        delivery = uid()
        s.q(
            "insert into deliveries values(?,?,?,?,'pending',?)",
            (delivery, key, confidence.title() + ": " + claim, encode(refs), s.now()),
        )
        s.event("delivery", id=delivery)
    return "consolidated"
