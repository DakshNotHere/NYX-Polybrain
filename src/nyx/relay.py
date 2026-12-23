"""Steps read durable state. Each transition is fenced by the current task lease."""

import json
import re

from .cognition import (
    Candidate,
    Hypothesis,
    Proposal,
    Review,
    cited,
    goal_key,
    pack,
    prompt,
    words,
)
from .core import digest, encode, uid
from .execution import execute, safe_text
from .store import Limit


class Relay:
    def __init__(self, runtime):
        self.rt = runtime
        self.s = runtime.s
        self.cfg = runtime.cfg
        self.mem = runtime.mem

    def create(
        self, topic, objective, reason, refs, query, finish, priority, explicit=False
    ):
        s = self.s
        norm = goal_key(topic)
        all_goals = s.rows("select * from intentions order by rowid desc")
        active = [
            g
            for g in all_goals
            if g["status"] in ("queued", "running", "paused", "blocked")
        ]
        previous = None
        for g in all_goals:
            common = words(g["title"]) & words(objective)
            if g["goal_key"] != norm and (
                not common
                or len(common) / max(len(words(g["title"])), len(words(objective)))
                < 0.8
            ):
                continue
            if g in active:
                merged = list(dict.fromkeys(json.loads(g["refs"]) + refs))
                s.q(
                    "update intentions set refs=?,revision=revision+1 where id=?",
                    (encode(merged), g["id"]),
                )
                s.event("merged", intention=g["id"])
                return g["id"]
            if not explicit and g["status"] in ("cancelled", "archived"):
                return None
            if g["status"] == "completed":
                if not explicit and all(
                    self.mem.valid(k) for k in json.loads(g["refs"])
                ):
                    s.event("reuse", intention=g["id"])
                    return g["id"]
                previous = g["id"]
                break
        if len(active) >= self.cfg.max_active and not explicit:
            s.event("candidate_parked", reason="capacity")
            return None
        key = uid()
        state = {
            "query": query,
            "next": "research",
            "sources": [],
            "queries": [],
            "unchanged": 0,
        }
        s.q(
            """insert into intentions(id,title,reason,goal_key,priority,status,refs,completion,state,ts,updated,previous)
        values(?,?,?,?,?,'queued',?,?,?,?,?,?)""",
            (
                key,
                objective,
                reason,
                norm,
                priority,
                encode(refs),
                finish,
                encode(state),
                s.now(),
                s.now(),
                previous,
            ),
        )
        s.enqueue("research", {}, key, priority)
        s.event("intention", intention=key)
        return key

    def reactivate(self):
        s = self.s
        for goal in s.rows(
            "select * from intentions where status='blocked' and error in ('no progress','missing evidence','ScopeError')"
        ):
            state = json.loads(goal["state"])
            rows = self.mem.recall(state["query"], 15, scope="project")
            if any(h["id"] not in state["sources"] for h in rows):
                with s.tx():
                    state.update(next="research", unchanged=0)
                    s.q(
                        "update intentions set state=?,status='queued',error=null,revision=revision+1 where id=?",
                        (encode(state), goal["id"]),
                    )
                    s.q(
                        "update tasks set status='queued',kind='research' where intention=? and status='blocked'",
                        (goal["id"],),
                    )

    async def reason(self, t, schema, role, records, context):
        fake = None
        if self.cfg.demo:
            from .simulation import simulate

            fake = simulate(schema, records, context).model_dump_json()
        request = prompt(schema, records, context, t["errors"] > 0)
        return await self.rt.infer(t, role, request, fake, schema, maximum=550)

    async def scan(self, t):
        s = self.s
        turn = s.get("turns", json.loads(t["payload"])["turn"])
        current = self.mem.read(turn["source"])
        earlier = self.mem.recall(turn["text"], 12, scope="memory")
        # Add recent statements when a paraphrase has no lexical match.
        earlier.extend(self.mem.list(8))
        records = pack(
            [current]
            + [
                r
                for r in earlier
                if r["kind"] in ("statement", "correction")
                and s.q(
                    "select 1 from mem_records where id=? and rowid < (select rowid from mem_records where id=?)",
                    (r["id"], current["id"]),
                ).fetchone()
            ],
            self.rt.provider.context,
        )
        if not records or records[0]["id"] != current["id"]:
            raise Limit("context allowance")
        candidate = await self.reason(
            t,
            Candidate,
            "reflection",
            records,
            {"scope": "read-only local project research"},
        )
        score, ok = candidate.score(records)
        with s.tx():
            refs = [
                records[i]["id"] for i in candidate.support if 0 <= i < len(records)
            ]
            if ok:
                for ref in refs:
                    self.mem.read(ref)
                self.create(
                    candidate.topic,
                    candidate.objective,
                    candidate.reason,
                    refs,
                    candidate.search,
                    candidate.finish,
                    min(10, score),
                )
            s.event("selection", score=score, accepted=ok, task=t["id"])
            s.finish(t, "candidate" if ok else "declined", refs)

    def tool(self, t, request):
        from .execution import publication_recorded

        s = self.s
        if not s.current(t):
            raise RuntimeError("expired")
        # Recovery may find the export already verified before the checkpoint
        # was committed. Re-read and validate it, without spending a second call.
        replay = request["tool"] == "create_artifact" and publication_recorded(
            self.mem, t["id"]
        )
        if (
            not replay
            and not s.q(
                "update intentions set tools=tools+1 where id=? and tools<?",
                (t["intention"], self.cfg.max_tools),
            ).rowcount
        ):
            raise Limit("tool allowance")
        start = self.rt.clock.elapsed()
        result = execute(
            self.mem,
            request,
            operation_id=t["id"],
            authorize=lambda: (
                s.current(t)
                and self.rt.clock.elapsed() - start < self.cfg.tool_deadline
            ),
        )
        value = result["observation"]
        refs = (
            [r["id"] for r in value]
            if isinstance(value, list)
            else [value["id"]]
            if value and "id" in value
            else []
        )
        seconds = self.rt.clock.elapsed() - start
        if (
            replay
            and result["ok"]
            and s.q(
                "SELECT 1 FROM actions WHERE task=? AND tool=? AND status='verified'",
                (t["id"], request["tool"]),
            ).fetchone()
        ):
            if seconds > self.cfg.tool_deadline:
                raise TimeoutError
            return value
        summary = (
            value
            if request["tool"] == "create_artifact"
            else {"count": len(refs), "error": result["error"]}
        )
        s.q(
            "insert into actions values(?,?,?,?,?,?,?,?)",
            (
                uid(),
                t["id"],
                request["tool"],
                "verified" if result["ok"] else "failed",
                s.now(),
                encode(refs),
                encode(summary),
                seconds,
            ),
        )
        if seconds > self.cfg.tool_deadline:
            raise TimeoutError
        if not result["ok"]:
            raise Limit("tool " + result["error"])
        return value

    def finding(self, key, kind, conclusion, refs, uncertainty):
        signature = digest([kind, sorted(words(conclusion)), sorted(refs)])
        self.s.q(
            "insert or ignore into findings values(?,?,?,?,?,?,?,?)",
            (
                uid(),
                key,
                conclusion,
                encode(refs),
                uncertainty,
                kind,
                self.s.now(),
                signature,
            ),
        )

    def research(self, t, g, state):
        base = [self.mem.read(i) for i in json.loads(g["refs"]) if self.mem.valid(i)]
        query = " ".join(
            [state["query"], *(r["text"][:180] for r in base[:3]), g["title"]]
        )
        rows = self.tool(
            t,
            {
                "tool": "search",
                "query": query[:2000],
                "limit": min(self.cfg.research_hits, 15),
                "scope": "project",
            },
        )
        # A revision often shares only its heading with the matching version.
        if (
            rows
            and len(rows) < min(self.cfg.research_hits, 8)
            and g["tools"] + 4 < self.cfg.max_tools
        ):
            headings = " ".join(r["text"].splitlines()[0][:100] for r in rows[:3])
            related = self.tool(
                t,
                {
                    "tool": "search",
                    "scope": "project",
                    "query": headings,
                    "limit": min(15, self.cfg.research_hits),
                },
            )
            rows += [r for r in related if r["id"] not in {x["id"] for x in rows}]
        known = [self.mem.read(i) for i in state["sources"] if self.mem.valid(i)]
        records = pack(
            base[:1]
            + rows
            + known
            + base[1:]
            + self.mem.recall(query, 10, scope="memory"),
            self.rt.provider.context,
        )
        if not records:
            raise Limit("missing evidence")
        for r in records:
            if r["kind"] == "file":
                self.tool(
                    t,
                    {
                        "tool": "read",
                        **{k: r[k] for k in ("id", "version", "start", "end")},
                    },
                )
                break
        new = [r["id"] for r in records]
        if set(new) <= set(state["sources"]):
            state["unchanged"] += 1
            if state["unchanged"] >= 3:
                raise Limit("no progress")
        else:
            state["unchanged"] = 0
        state["queries"].append(goal_key(state["query"] + " " + g["title"]))
        state["sources"] = new
        return records

    async def step(self, t):
        s = self.s
        key = t["intention"]
        g = s.get("intentions", key)
        if g["steps"] >= self.cfg.max_steps:
            raise Limit("step allowance")
        state = json.loads(g["state"])
        kind = t["kind"]
        context = {
            "objective": g["title"][:320],
            "finish": g["completion"][:200],
            "guidance": s.profile()["rules"].get("correction", "")[:140],
        }
        following = None

        if kind == "research":
            records = self.research(t, g, state)
            refs = state["sources"]
            following = (
                "planning"
                if self.cfg.baseline or state["unchanged"] >= 2
                else "reasoning"
            )
            self.rt.fault("observation")
        else:
            records = pack(
                [self.mem.read(i) for i in state["sources"]], self.rt.provider.context
            )
            if not records:
                raise Limit("missing evidence")
            if kind == "publish":
                refs = state["sources"]
                receipt = self.tool(
                    t, {"tool": "create_artifact", "content": state["body"]}
                )
                if not receipt["verified"]:
                    raise Limit("unverified output")
                self.rt.fault("published")
            else:
                # Match revision headings without accepting claims in them as truth.
                groups: dict[str, list[int]] = {}
                for index, record in enumerate(records):
                    if record["kind"] == "file":
                        header = record["text"].splitlines()[0].strip().casefold()
                        groups.setdefault(header, []).append(index)
                shared = [indexes for indexes in groups.values() if len(indexes) > 1]
                context["document_groups_with_identical_heading"] = shared
                context["scope_note"] = (
                    "Compare these matching headings for differences within a version. Cite both if incompatible."
                    if shared
                    else "No repeated document heading found. Distinguish version changes from contradictions."
                )
                if kind == "evaluation":
                    context["hypothesis"] = state["hypothesis"]
                if kind == "planning":
                    context["review"] = state.get("review")
                result = await self.reason(
                    t,
                    {
                        "reasoning": Hypothesis,
                        "evaluation": Review,
                        "planning": Proposal,
                    }[kind],
                    kind,
                    records,
                    context,
                )
                refs = cited(result, records)
        with s.tx():
            for ref in state["sources"]:
                self.mem.read(ref)
            if kind == "research":
                for row in records:
                    self.finding(
                        key,
                        "observation",
                        row["text"],
                        [row["id"]],
                        "recorded " + row["kind"] + ", unverified content",
                    )
            elif kind == "reasoning":
                state["hypothesis"] = result.model_dump()
                self.finding(key, "hypothesis", result.explanation, refs, "untested")
                following = "evaluation"
            elif kind == "evaluation":
                if result.action == "block":
                    raise Limit("review blocked")
                state["review"] = result.model_dump()
                s.q(
                    "insert into reviews values(?,?,?,?,?,?)",
                    (uid(), key, result.defect, result.change, encode(refs), s.now()),
                )
                following = "planning"
                if result.action in ("search", "branch"):
                    if goal_key(result.query + " " + g["title"]) in state["queries"]:
                        state["unchanged"] += 1
                    if state["unchanged"] < 2 and g["steps"] + 5 < self.cfg.max_steps:
                        state["query"] = result.query
                        following = "research"
                    else:
                        state["review"]["change"] = (
                            "No additional evidence gained. Limit proposal to observed records and a test."
                        )
            elif kind == "planning":
                known = {r["id"]: r for r in records}
                confidence = result.confidence
                if (
                    state.get("review", {}).get("disposition") == "conflicting"
                    and shared
                ):
                    confidence = "conflicting"
                if not groups:
                    confidence = "provisional"
                # A critique of a hypothesis cannot certify a later generated comparison.
                # Only literal verified observations can carry the stronger label.
                if confidence == "supported" and not any(
                    known[i]["kind"] in ("verified", "observation")
                    and result.comparison.strip() == known[i]["text"].strip()
                    for i in refs
                ):
                    confidence = "provisional"
                claim = re.sub(
                    r"(?i)\b(?:records?|sources?|citations?)\s*#?\d+(?:(?:,\s*(?:and\s+)?|\s+and\s+)\d+)*",
                    "",
                    result.comparison,
                )
                numbers = set(re.findall(r"\b\d+(?:\.\d+)?%?", claim))
                observed = set(
                    re.findall(
                        r"\b\d+(?:\.\d+)?%?", " ".join(known[i]["text"] for i in refs)
                    )
                )
                if numbers - observed:
                    raise ValueError("comparison includes ungrounded quantities")
                lines = [
                    "## " + confidence.title() + " proposal",
                    result.comparison,
                    result.caution,
                ]
                if confidence == "provisional":
                    lines.append(
                        "Historical cause remains unverified. Check dated originals before attributing it."
                    )
                if confidence == "conflicting":
                    lines.append(
                        "Resolve conflicting accounts against dated originals before choosing an explanation."
                    )
                lines += [f"- {x}" for x in result.recommendations] + [
                    "Check — " + result.check,
                    "Sources",
                ]
                if confidence == "conflicting":
                    refs = list(
                        dict.fromkeys(
                            refs + [records[i]["id"] for group in shared for i in group]
                        )
                    )
                for ref in refs:
                    lines.append(
                        f"- Record {list(known).index(ref)} [{ref}] {known[ref]['origin']} — {known[ref]['text'][:360]}"
                    )
                state["body"] = "\n\n".join(lines)
                if not safe_text(state["body"]):
                    raise PermissionError
                self.finding(key, "proposal", result.comparison, refs, confidence)
                following = "publish"
            else:
                state["receipt"] = receipt
                delivery = uid()
                s.q(
                    "insert into deliveries values(?,?,?,?,'pending',?)",
                    (delivery, key, state.pop("body"), encode(refs), s.now()),
                )
                s.event("delivery", id=delivery)
            state["next"] = following
            s.q(
                "update intentions set state=?,steps=steps+1 where id=?",
                (encode(state), key),
            )
            s.finish(t, kind, refs, "queued" if following else "completed")
            if following:
                s.enqueue(following, {}, key, g["priority"])
