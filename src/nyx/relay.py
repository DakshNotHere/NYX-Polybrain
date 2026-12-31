"""Steps read durable state. Each transition is fenced by the current task lease."""

import json
import re

from . import personality
from .cognition import (
    Candidate,
    Experiment,
    Hypothesis,
    Proposal,
    Review,
    cited,
    goal_key,
    grounded_comparison,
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
        self,
        topic,
        objective,
        reason,
        refs,
        query,
        finish,
        priority,
        explicit=False,
        *,
        revision_of=None,
        evidence=(),
        owner=None,
        agenda=None,
    ):
        from datetime import datetime

        s = self.s
        norm = goal_key(topic) if revision_of is None else revision_of["goal_key"]
        all_goals = s.rows("select * from intentions order by rowid desc")
        active = [
            g
            for g in all_goals
            if g["status"] in ("queued", "running", "paused", "blocked")
        ]
        previous = None
        for g in all_goals:
            if revision_of is not None and g["goal_key"] != norm:
                continue
            common = words(g["title"]) & words(objective)
            if g["goal_key"] != norm and (
                not common
                or len(common) / max(len(words(g["title"])), len(words(objective)))
                < 0.8
            ):
                continue
            if revision_of is not None:
                # A newer revision, including a dismissal, wins over the old result.
                if g["id"] != revision_of["id"] or g["status"] != "completed":
                    return None
                previous = g["id"]
                break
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
                if not explicit:
                    prior = json.loads(g["refs"]) + json.loads(g["state"]).get(
                        "sources", []
                    )
                    if all(self.mem.valid(k) for k in prior):
                        s.event("reuse", intention=g["id"])
                        return g["id"]
                    # Never reuse a stale result or reopen it just because it is stale.
                    return None
                previous = g["id"]
                break
        if len(active) >= self.cfg.max_active and not explicit:
            s.event("candidate_parked", reason="capacity")
            return None
        day = datetime.fromtimestamp(s.now()).date().isoformat()
        if (
            not explicit
            and s.q(
                "select 1 from daily where day=? and tokens>=?", (day, self.cfg.daily)
            ).fetchone()
        ):
            s.event("candidate_parked", reason="daily allowance")
            return None
        key = uid()
        state = {
            "personality": owner or personality.active(s),
            "query": query,
            "initial_query": query,
            # Index insertions are append-only, even when a record is forgotten.
            # Use their order rather than comparing filesystem timestamps.
            "source_cursor": s.q(
                "select coalesce(max(rowid),0) from mem_records"
            ).fetchone()[0],
            "next": "research",
            "sources": list(evidence),
            "queries": [],
            "unchanged": 0,
        }
        if agenda:
            state["agenda"] = agenda
            if revision_of:
                previous_state = json.loads(revision_of["state"])
                old = previous_state.get("memory")
                if old and self.mem.valid(old):
                    state["prior"] = {
                        k: previous_state[k] for k in ("memory", "claim", "confidence")
                    }
                    state["sources"] = list(
                        dict.fromkeys([*evidence, *previous_state["sources"]])
                    )
                elif previous_state.get("missing"):
                    state["missing"] = (
                        previous_state["missing"]
                        if all(self.mem.valid(k) for k in previous_state["sources"])
                        else "Prior evidence retired. Re-evaluate from current records only."
                    )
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
        if previous is not None:
            for edge in s.rows(
                "select parent from dependencies where child=?", previous
            ):
                s.depend(key, edge["parent"])
        s.enqueue("inquiry" if agenda else "research", {}, key, priority)
        s.event("intention", intention=key)
        return key

    def reactivate(self):
        """Reopen only on newly indexed matching content, never on the passage of time."""
        from datetime import datetime

        from .memory import _tokens

        s = self.s
        if not self.cfg.background or s.control()["mode"] != "running":
            return
        day = datetime.fromtimestamp(s.now()).date().isoformat()
        if s.q(
            "select 1 from daily where day=? and tokens>=?", (day, self.cfg.daily)
        ).fetchone():
            return
        cursor = s.q(
            "select coalesce(max(rowid),0) from mem_records where kind='file'"
        ).fetchone()[0]
        statement_cursor = s.q(
            "select coalesce(max(rowid),0) from mem_records where kind in ('statement','correction')"
        ).fetchone()[0]
        if not cursor and not statement_cursor:
            return
        # Startup may index the project after the request was saved. Those files
        # are already available to the first research step.
        s.q(
            """update intentions set state=json_set(state,'$.source_cursor',?)
            where status='queued' and steps=0 and tools=0
            and coalesce(json_extract(state,'$.source_cursor'),0)<?""",
            (cursor, cursor),
        )
        for goal in s.rows(
            """select * from intentions i where scope='local' and
            (status='completed' or (status='blocked' and error in ('no progress','missing evidence','ScopeError')))
            and not exists(select 1 from intentions newer where newer.rowid>i.rowid
                and (newer.previous=i.id or (newer.scope=i.scope and newer.goal_key=i.goal_key)))
            order by priority desc,rowid"""
        ):
            state = json.loads(goal["state"])
            refs = json.loads(goal["refs"])
            old = encode(state["sources"])
            boundary = state.get("source_cursor")
            if boundary is None:
                # Existing investigations may predate the explicit cursor.
                boundary = s.q(
                    "select coalesce(max(rowid),0) from mem_records where id in (select value from json_each(?))",
                    (encode(refs + state["sources"]),),
                ).fetchone()[0]
            if (
                max(cursor, statement_cursor if state.get("agenda") else 0) <= boundary
                or not refs
                or not all(self.mem.valid(k) for k in refs)
            ):
                continue
            # Scope checks on the original request are mandatory. Only stale file
            # versions may be replaced, never a withdrawn statement or a forgotten file.
            prior = s.rows(
                """select id,kind,state from mem_records where id in (select value from json_each(?))""",
                old,
            )
            if any(
                r["state"] == "forgotten"
                or (r["kind"] != "file" and not self.mem.valid(r["id"]))
                for r in prior
            ):
                continue
            query = state.get("initial_query", state["query"])
            # Match the new rows directly. Old high-ranking results could otherwise
            # fill a bounded recall page and hide newly indexed evidence.
            match = _tokens(query + " " + state["query"]) or '""'
            updates = s.rows(
                """select r.id from mem_records r
                where r.rowid>? and r.kind='file' and r.state='current' and (
                  (r.rowid in (select rowid from mem_search where rowid>? and mem_search match ?) and not exists (
                      select 1 from mem_records seen where seen.version=r.version
                      and seen.kind='file' and seen.rowid<=?))
                  or exists (select 1 from mem_records prior
                     where prior.id in (select value from json_each(?))
                     and prior.source=r.source and prior.version!=r.version))
                order by r.rowid limit ?""",
                boundary,
                boundary,
                match,
                boundary,
                old,
                self.cfg.research_hits,
            )
            fresh = [r["id"] for r in updates if self.mem.valid(r["id"])]
            if state.get("agenda") and statement_cursor > boundary:
                # Derived summaries cannot wake their own question. A repeated
                # user statement does not constitute another observation.
                terms = words(query + " " + goal["title"])
                for row in s.rows(
                    """select id,text from mem_records r
                  where rowid>? and kind in ('statement','correction') and state='current'
                  and not exists(select 1 from mem_records old where old.version=r.version and old.rowid<=?)
                  order by rowid desc""",
                    boundary,
                    boundary,
                ):
                    if (
                        len(terms & words(row["text"])) >= min(2, len(terms))
                        and terms
                        and self.mem.valid(row["id"])
                    ):
                        fresh.append(row["id"])
                        if len(fresh) >= self.cfg.research_hits:
                            break
            if not fresh:
                continue
            with s.tx():
                if goal["status"] == "completed":
                    key = self.create(
                        goal["title"],
                        goal["title"],
                        goal["reason"],
                        refs,
                        query,
                        goal["completion"],
                        goal["priority"],
                        revision_of=goal,
                        owner=state.get("personality"),
                        evidence=fresh,
                        agenda=state.get("agenda"),
                    )
                    if key is None:
                        continue
                else:
                    key = goal["id"]
                    # Rebuild the next prompt without retired text. Keep the same
                    # intention, usage, dependencies and attempt counters.
                    agenda = state.get("agenda")
                    state = {
                        "personality": state.get("personality")
                        or personality.active(s),
                        "query": query,
                        "initial_query": query,
                        "source_cursor": cursor,
                        "next": "research",
                        "sources": fresh,
                        "queries": state["queries"],
                        "unchanged": 0,
                    }
                    if agenda:
                        state["agenda"] = agenda
                    s.q(
                        "update intentions set state=?,status='queued',error=null,revision=revision+1,updated=? where id=?",
                        (encode(state), s.now(), key),
                    )
                    s.q(
                        "update tasks set status='queued',kind=?,error=null,due=? where intention=? and status='blocked'",
                        ("inquiry" if agenda else "research", s.now(), key),
                    )
                s.event("new_evidence", intention=key, previous=goal["id"], refs=fresh)
            self.rt.wake.set()

    async def reason(self, t, schema, role, records, context):
        fake = None
        if schema is Proposal:
            schema = Experiment
        if self.cfg.demo:
            from .simulation import simulate

            fake = simulate(schema, records, context).model_dump_json()
        request = prompt(schema, records, context, t["errors"] > 0)
        return await self.rt.infer(
            t, role, request, fake, schema, maximum=550, record_count=len(records)
        )

    async def scan(self, t):
        s = self.s
        payload = json.loads(t["payload"])
        turn = s.get("turns", payload["turn"])
        owner = payload.get("personality") or personality.active(s)
        revision, identity = personality.load(s, owner)
        t["identity"] = {"id": owner, "revision": revision}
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
            self.rt._context,
        )
        if not records or records[0]["id"] != current["id"]:
            raise Limit("context allowance")
        candidate = await self.reason(
            t,
            Candidate,
            "reflection",
            records,
            {
                "scope": "read-only local project research",
                "lens": personality.project(identity, "reflection"),
            },
        )
        score, reasons = candidate.assessment(records)
        ok = not reasons
        goal = None
        with s.tx():
            refs = [
                records[i]["id"] for i in candidate.support if 0 <= i < len(records)
            ]
            if ok:
                for ref in refs:
                    self.mem.read(ref)
                goal = self.create(
                    candidate.topic,
                    candidate.objective,
                    candidate.reason,
                    refs,
                    candidate.search,
                    candidate.finish,
                    min(10, score),
                    owner=owner,
                )
            s.event(
                "selection",
                score=score,
                threshold=7,
                accepted=ok,
                reasons=reasons,
                intention=goal,
                task=t["id"],
            )
            s.finish(t, "candidate" if ok else "declined", refs)
            if refs and ok:
                personality.learn(
                    s,
                    owner,
                    revision,
                    {"pattern": 60, "curiosity": 40, "novelty": candidate.novelty * 25},
                    min(0.85, 0.35 + 0.12 * len(set(refs))),
                    "reflection",
                )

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
        if rows and len(rows) == 1 and g["tools"] + 4 < self.cfg.max_tools:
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
            self.rt._context,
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
        owner = state.setdefault("personality", personality.active(s))
        revision, identity = personality.load(s, owner)
        t["identity"] = {"id": owner, "revision": revision}
        context = {
            "objective": g["title"][:320],
            "finish": g["completion"][:200],
            "guidance": identity.profile.rules.get("correction", "")[:140],
        }
        if kind in personality.ROLES:
            context["lens"] = personality.project(identity, kind)
        following = None

        if kind == "research":
            records = self.research(t, g, state)
            refs = state["sources"]
            headings = [
                r["text"].splitlines()[0].strip().casefold()
                for r in records
                if r["kind"] == "file"
            ]
            # Even a lightweight route must review competing versions.
            needs_review = self.cfg.reviewed or len(set(headings)) < len(headings)
            following = (
                "planning"
                if self.cfg.baseline or not needs_review or state["unchanged"] >= 2
                else "reasoning"
            )
            self.rt.fault("observation")
        else:
            records = pack(
                [self.mem.read(i) for i in state["sources"]], self.rt._context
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
                comparison, refs = grounded_comparison(result, records, shared)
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
                    and getattr(result, "comparison", "").strip()
                    == known[i]["text"].strip()
                    for i in refs
                ):
                    confidence = "provisional"
                claim = re.sub(
                    r"(?i)\b(?:records?|sources?|citations?)\s*#?\d+(?:(?:,\s*(?:and\s+)?|\s+and\s+)\d+)*",
                    "",
                    getattr(result, "comparison", ""),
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
                    comparison,
                ]
                if confidence == "provisional":
                    if not groups:
                        lines.append(
                            "Project evidence is missing. Request the original and current dated examples for comparison."
                        )
                    lines.append(
                        "Historical cause remains unverified. Check dated originals before attributing it."
                    )
                if confidence == "conflicting":
                    lines.append(
                        "Check which account matches the dated original and replay the same input against each version before choosing an explanation."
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
                self.finding(key, "proposal", comparison, refs, confidence)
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
            if kind == "evaluation":
                conflict = result.disposition == "conflicting"
                personality.learn(
                    s,
                    owner,
                    revision,
                    {
                        "conflict_checks": 80 if conflict else -20,
                        "revision": 55,
                        "alternatives": 50 if conflict else 15,
                    },
                    0.75 if conflict else 0.45,
                    "review",
                )
            elif kind == "research" and records:
                personality.learn(
                    s,
                    owner,
                    revision,
                    {
                        "depth": 35,
                        "provenance": 45,
                        "breadth": min(65, len(records) * 10),
                    },
                    0.55,
                    "research",
                )
            if following:
                s.enqueue(following, {}, key, g["priority"])
