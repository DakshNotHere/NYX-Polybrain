"""Application boundary shared by local HTTP and unattended evaluation."""

import json
import re

from . import analysis, personality
from .core import Profile, digest, encode, uid
from .execution import safe_text
from .providers import ProviderError, resources
from .routing import ROLES
from .timeline import Timeline


def decode_rows(rows):
    for row in rows:
        for key in ("data", "profile", "state", "refs", "route", "result", "usage"):
            if row.get(key):
                row[key] = json.loads(row[key])
    return rows


class Views:
    def __init__(self, store, memory, provider):
        self.s = store
        self.mem = memory
        self.provider = provider
        self.active = None
        self.timeline = Timeline()
        self.problem = None
        self.pressure = False
        previous = store.q(
            "select data from events where type='turbo' order by id desc limit 1"
        ).fetchone()
        self.turbo = bool(previous and json.loads(previous[0])["enabled"])
        policy = store.q(
            "select data from events where type='auto_turbo' order by id desc limit 1"
        ).fetchone()
        self.auto_turbo = not policy or json.loads(policy[0])["enabled"]
        self.boosted = False
        self.chat_pair = None
        self.last_overlap = None

    def boost(self, enabled, task):
        if self.boosted == enabled:
            return
        self.boosted = enabled
        self.s.event(
            "turbo_decision",
            "nyx",
            enabled=enabled,
            task=task["id"],
            reason="philosophy",
        )

    def observations(self):
        return {
            "runtime": "NYX local",
            "mode": self.s.control()["mode"],
            "memory_pressure": self.pressure,
            "turbo": self.turbo or self.boosted,
            "completed_calls": self.s.q(
                "select count(*) from runs where status='completed'"
            ).fetchone()[0],
            "stored_turns": self.s.q(
                "select count(*) from turns where status='final'"
            ).fetchone()[0],
            "recent_workers": [
                list(row)
                for row in self.s.q(
                    "select role,model from runs where status='completed' order by rowid desc limit 4"
                )
            ],
            "controls": ["review own reply", "change adaptive traits"]
            + (["request temporary Turbo"] if self.auto_turbo else []),
        }

    def route(self, role, size=0, maximum=256, **options):
        p = self.provider
        deep = role in ("reasoning", "evaluation", "planning")
        if role == "conversation" or self.s.cfg.baseline or options.get("fixed"):
            return p.route(role, size, maximum, **options)
        # Only calibrated candidates may run. In particular, do not load an
        # oversized worker just because the owner requested a faster tier.
        worker = next(
            (m for m in p.models if re.search(r":14b(?:$|-)", m, re.IGNORECASE)), None
        )
        large = next(
            (m for m in p.models if re.search(r":35b(?:$|-)", m, re.IGNORECASE)), None
        )
        if not large:
            return p.route(role, size, maximum, **options)
        requested = (self.turbo or self.boosted) and deep
        for model in [large, worker] if requested else [worker]:
            if not model:
                continue
            try:
                chosen = p.route(role, size, maximum, fixed=model)
            except ProviderError as exc:
                if exc.code != "unsupported":
                    raise
                continue
            p.last_route.update(
                turbo_requested=requested, turbo_selected=chosen == large
            )
            return chosen
        return p.route(role, size, maximum, **options)

    def scan_status(self):
        """Expose the most recent candidate decision without the source conversation."""
        row = self.s.q(
            "select ts,data from events where type='selection' order by id desc limit 1"
        ).fetchone()
        if not row:
            return None
        decision = json.loads(row["data"])
        worker = self.s.q(
            """select model from runs where task=? and role='reflection'
               and status='completed' order by rowid desc limit 1""",
            (decision.get("task"),),
        ).fetchone()
        return {
            "timestamp": row["ts"],
            "worker": worker["model"] if worker else None,
            "score": decision.get("score"),
            "threshold": decision.get("threshold"),
            "accepted": decision.get("accepted"),
            "reasons": decision.get("reasons", []),
            "linked": bool(decision.get("intention"))
            if "intention" in decision
            else None,
        }

    def inspect(self, path, data):
        s = self.s
        if path.startswith("/analysis/"):
            return {"job": analysis.progress(s, path.split("/")[-1])}
        if path == "/sessions":
            return {
                "items": s.rows(
                    """select session, count(*) as messages, id as last_turn, max(rowid) as newest
                from turns group by session order by newest desc"""
                )
            }
        if path == "/personalities" or path.startswith("/personalities/"):
            return personality.inspect(
                s, path.removeprefix("/personalities").strip("/")
            )
        limit = data.get("limit", 50)
        offset = data.get("offset", 0)
        if path == "/status":
            models = {}
            for role in ROLES:
                try:
                    models[role] = self.route(role)
                except ProviderError:
                    models[role] = None
            return {
                **s.control(),
                "profile": s.cfg.profile,
                "inference": list(self.timeline.live.values()),
                "parallel_pair": self.provider.pair,
                "qualified_runners": self.provider.runners,
                "last_overlap": self.last_overlap,
                "parallel_active": bool(
                    sum("dispatch" in r for r in self.timeline.live.values()) > 1
                    or self.chat_pair
                    and self.chat_pair.job
                    and not self.chat_pair.job.done()
                ),
                "models": models,
                "turbo": self.turbo or self.boosted,
                "auto_turbo": self.auto_turbo,
                "boosted": self.boosted,
                "idle_review": self.s.q(
                    "select min(due) from tasks where kind='revisit' and status in ('queued','retry-wait')"
                ).fetchone()[0],
                "turbo_available": any(
                    ":35b" in key.lower()
                    for key in self.provider.report.get("models", {})
                ),
                "worker": self.active.get("role", self.active["kind"])
                if self.active
                else "idle",
                "collaborative": s.cfg.collaborative,
                "background": s.cfg.background,
                "last_scan": self.scan_status(),
                "project_roots": len(s.cfg.roots),
                "unavailable_roots": self.mem.missing,
                "resources": resources(),
                "pressure": self.pressure,
                "quarantine": self.provider.quarantined,
                "error": self.problem,
                "configuration": digest(s.cfg.model_dump(mode="json"))[:12],
                "usage": s.rows("select * from daily order by day desc limit 1"),
            }
        if path == "/events":
            rows = s.rows(
                "select * from events where id>? order by id limit 100",
                data.get("cursor", 0),
            )
            for event in decode_rows(rows):
                if event["type"] == "delta":
                    matches = s.rows(
                        "select * from turns where id=?", event["data"]["id"]
                    )
                    turn = matches[0] if matches else None
                    event["data"]["text"] = (
                        turn["text"]
                        if turn
                        and all(self.mem.valid(k) for k in json.loads(turn["refs"]))
                        else ""
                    )
            return {"items": rows}
        if path.startswith("/sources/"):
            return self.mem.read(path.split("/")[-1])
        if path == "/memories":
            return {"items": self.mem.list(limit, offset)}
        if path == "/turns":
            rows = s.rows(
                "select * from turns where session=? order by rowid desc limit ? offset ?",
                data.get("session", "main"),
                limit,
                offset,
            )
            rows.reverse()
            answers = {
                r["id"]: r
                for r in rows
                if r["role"] == "assistant" and r["status"] == "final"
            }
            if answers:
                for run in s.rows(
                    """select json_extract(t.payload,'$.answer') as answer,r.model,r.role,
                    json_extract(r.usage,'$.overlap') as overlap
                    from tasks t join runs r on t.id=r.task
                    where t.kind in ('chat','ponder') and r.status='completed'
                    and json_extract(t.payload,'$.answer') in (select value from json_each(?))
                    order by r.rowid""",
                    encode(list(answers)),
                ):
                    if run["overlap"]:
                        answers[run["answer"]]["overlap"] = json.loads(run["overlap"])
                    answers[run["answer"]].setdefault("participants", {})[
                        run["role"]
                    ] = run["model"]
        elif path in (
            "/profiles",
            "/actions",
            "/intentions",
            "/findings",
            "/deliveries",
            "/runs",
            "/reviews",
            "/checkpoints",
        ):
            rows = s.rows(
                f"select * from {path[1:]} order by rowid desc limit ? offset ?",
                limit,
                offset,
            )
        else:
            raise LookupError
        for r in decode_rows(rows):
            refs = r.get("refs", [])
            if path == "/intentions":
                # The original request can still be current while a later
                # document embedded in a draft or review has been revoked.
                refs = refs + r["state"].get("sources", [])
            if path in (
                "/findings",
                "/deliveries",
                "/turns",
                "/intentions",
                "/reviews",
            ) and not all(self.mem.valid(ref) for ref in refs):
                keep = {
                    k: r[k]
                    for k in ("id", "revision", "refs", "role", "priority")
                    if k in r
                }
                r.clear()
                r.update(keep, status="stale", text="[Evidence unavailable]")
        return {"items": rows}

    def mutate(self, path, data):
        s = self.s
        ctrl = s.control()
        parts = path.strip("/").split("/")
        if ctrl["mode"] == "stopped" and path != "/controls":
            raise RuntimeError("stopped")
        if path == "/personalities":
            return personality.manage(s, data)
        if path == "/analyze":
            return analysis.enqueue(self, data)
        if path == "/turbo":
            if "automatic" in data:
                s.event("auto_turbo", "owner", enabled=data["automatic"])
            s.event("turbo", "owner", enabled=data["enabled"])
            return {"enabled": data["enabled"]}
        if path == "/sessions/purge":
            return self.purge_chat(data["session"], data["last_turn"])
        if path == "/turns":
            session = data.get("session", "main")
            key, answer = uid(), uid()
            text = data["text"].strip()
            if not text:
                raise ValueError("empty turn")
            # No further idle inference on a reply that has received a response.
            for old in s.rows(
                "select * from tasks where kind='revisit' and status in ('running','retry-wait','queued')"
            ):
                if old["status"] == "running":
                    s.release(old, "new conversation input")
                s.q(
                    "update tasks set status='completed',error=null where id=?",
                    (old["id"],),
                )
            ref = self.mem.add(text, "statement", "turn/" + key)
            s.q("insert or ignore into sessions values(?,?,null)", (session, s.now()))
            for id, role, msg, status, source in (
                (key, "user", text, "final", ref),
                (answer, "assistant", "", "queued", None),
            ):
                s.q(
                    "insert into turns(id,session,role,text,status,ts,source) values(?,?,?,?,?,?,?)",
                    (id, session, role, msg, status, s.now(), source),
                )
            s.enqueue(
                "chat",
                {
                    "turn": key,
                    "answer": answer,
                    "session": session,
                    "tone": data.get("tone"),
                    "personality": personality.active(s),
                },
            )
            return {"id": key, "answer": answer, "status": "accepted"}
        if path == "/controls":
            if data["revision"] != ctrl["revision"]:
                raise RuntimeError("stale")
            mode = {"pause": "paused", "stop": "stopped", "resume": "running"}[
                data["action"]
            ]
            if ctrl["mode"] == "stopped" and mode != "running":
                raise RuntimeError("stopped")
            for t in s.rows("select * from tasks where status='running'"):
                if t["kind"] != "chat" or mode == "stopped":
                    s.release(t, "control")
            s.q("update controls set mode=?,revision=revision+1,epoch=epoch+1", (mode,))
            return s.control()
        if path == "/profiles":
            profile = Profile.model_validate(data["profile"])
            if not safe_text(profile.model_dump_json()):
                raise PermissionError
            key = uid()
            s.q(
                "insert into profiles select ?,?,0,max(revision)+1,? from profiles",
                (key, profile.model_dump_json(), s.now()),
            )
            personality.attach(
                s,
                key,
                personality.blank(
                    profile, "Profile " + str(s.get("profiles", key)["revision"])
                ),
            )
            return {"id": key}
        key = parts[1]
        if parts[0] == "profiles":
            s.get("profiles", key)
            s.q("update profiles set active=0")
            s.q("update profiles set active=1 where id=?", (key,))
            return {"id": key, "active": True}
        if parts[0] == "deliveries":
            s.get("deliveries", key)
            s.q("update deliveries set status='acknowledged' where id=?", (key,))
            return {"id": key, "status": "acknowledged"}

        if parts[0] == "intentions":
            item = s.get("intentions", key)
            if item["revision"] != data["revision"] or item["status"] in (
                "completed",
                "cancelled",
                "archived",
            ):
                raise RuntimeError("inactive")
            action = data["action"]
            if action == "reprioritize":
                priority = data["priority"]
                s.q(
                    "update intentions set priority=?,revision=revision+1 where id=?",
                    (priority, key),
                )
                s.q("update tasks set priority=? where intention=?", (priority, key))
            else:
                if action == "resume" and item["status"] not in ("paused", "blocked"):
                    raise RuntimeError("already active")
                status = {"pause": "paused", "resume": "queued", "cancel": "cancelled"}[
                    action
                ]
                for t in s.rows(
                    "select * from tasks where intention=? and status='running'", key
                ):
                    s.release(t, action, status)
                s.q(
                    "update intentions set status=?,error=null,revision=revision+1 where id=?",
                    (status, key),
                )
                s.q(
                    "update tasks set status=?,due=?,errors=0 where intention=? and status!='completed'",
                    (status, s.now(), key),
                )
            return {"id": key, "revision": s.get("intentions", key)["revision"]}
        if parts[0] == "memories":
            forget = parts[2] == "forget"
            affected = self.mem.affected(key, forget=forget)
            result = {"affected": affected}
            if not data.get("preview", True):
                if forget:
                    self.mem.forget(key)
                else:
                    result["id"] = self.mem.correct(key, data["text"])
                self.invalidate(affected)
            return result
        raise LookupError("unknown operation")

    def purge_chat(self, session, last_turn):
        """Called inside change's transaction. Reject a stale confirmation."""
        s = self.s
        rows = s.rows(
            "select id,source from turns where session=? order by rowid", session
        )
        if not rows or rows[-1]["id"] != last_turn:
            raise RuntimeError("chat changed")
        affected = set()
        for row in rows:
            ref = row["source"]
            if (
                ref
                and ref not in affected
                and s.q(
                    "select 1 from mem_records where id=? and state!='forgotten'",
                    (ref,),
                ).fetchone()
            ):
                affected.update(self.mem.forget(ref))
        if affected:
            self.invalidate(affected)
        s.q(
            """update tasks set status='cancelled',token=null,expires=null
            where status in ('queued','retry-wait','running','paused','blocked')
            and json_extract(payload,'$.turn') in (select id from turns where session=?)""",
            (session,),
        )
        s.q("delete from turns where session=?", (session,))
        s.q("delete from sessions where id=?", (session,))
        return {"removed": len(rows)}

    def invalidate(self, affected):
        s = self.s
        bad = set(affected)
        for t in s.rows("select * from tasks where status='running'"):
            s.release(t, "memory changed")
        for job in s.rows(
            "select id,payload from tasks where kind in ('ponder','revisit','discover')"
        ):
            if bad.intersection(json.loads(job["payload"]).get("refs", [])):
                s.q(
                    "update tasks set payload='{}',status='cancelled',token=null,expires=null where id=?",
                    (job["id"],),
                )
        for r in s.rows("select * from turns"):
            if r["source"] in bad or bad.intersection(json.loads(r["refs"])):
                s.q(
                    "update turns set text='',status='withdrawn' where id=?", (r["id"],)
                )
                s.q(
                    "update tasks set status='cancelled' where json_extract(payload,'$.turn')=?",
                    (r["id"],),
                )
        for r in s.rows("select * from intentions"):
            if bad.intersection(
                json.loads(r["refs"]) + json.loads(r["state"]).get("sources", [])
            ):
                k = r["id"]
                s.q(
                    "update intentions set title='Withdrawn',reason='',state='{}',completion='',status='archived',revision=revision+1 where id=?",
                    (k,),
                )
                s.q("update tasks set status='cancelled' where intention=?", (k,))
                for table in ("findings", "reviews", "deliveries"):
                    s.q(f"delete from {table} where intention=?", (k,))

    def change(self, path, data):
        s = self.s
        with s.tx():
            rid = data["request_id"]
            signature = digest([path, data])
            saved = s.rows("select * from requests where id=?", rid)
            if saved:
                if saved[0]["signature"] != signature:
                    raise RuntimeError("request id reused")
                return json.loads(saved[0]["response"]), False
            result = self.mutate(path, data)
            s.q("insert into requests values(?,?,?)", (rid, signature, encode(result)))
            s.event("mutation", "owner", resource=path.split("/")[1])
        if path == "/turbo":
            self.turbo = result["enabled"]
            self.auto_turbo = data.get("automatic", self.auto_turbo)
            if self.boosted and self.active:
                self.boost(False, self.active)
        return result, True
