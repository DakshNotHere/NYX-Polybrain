"""One SQLite writer. No await or model call inside a transaction."""

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from filelock import FileLock

from . import personality
from .core import Clock, Profile, Settings, encode, uid


class Limit(RuntimeError):
    pass


def install_event_indexes(db):
    """Additive indexes shared by v1 migration and backup validation."""
    db.execute(
        "CREATE INDEX IF NOT EXISTS selection_event ON events(id) "
        "WHERE type='selection'"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS reflection_run ON runs(task) "
        "WHERE role='reflection' AND status='completed'"
    )


class Store:
    def __init__(self, cfg: Settings, clock=Clock):
        self.cfg = cfg
        self.clock = clock
        self.now = clock.now
        cfg.home.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Windows may still be releasing a terminated writer's file handles.
        # Wait briefly for the OS lock, never remove or bypass a live lock.
        self.lock = FileLock(
            str(cfg.db) + ".lock",
            timeout=1 if os.name == "nt" else 0,
            thread_local=False,
        )
        self.lock.acquire()
        try:
            self.db = sqlite3.connect(cfg.db, isolation_level=None)
            self.db.row_factory = sqlite3.Row
            self.q = self.db.execute
            self.q("PRAGMA foreign_keys=ON")
            self.q("PRAGMA synchronous=FULL")
            self.q("PRAGMA secure_delete=ON")
            self.q("PRAGMA journal_mode=WAL")
            self.migrate()
            with self.tx():
                personality.install(self.db)
                personality.bootstrap(self)
                for row in self.rows("select * from tasks where status='running'"):
                    self.release(row, "restart")
                self.q(
                    "update runs set status='interrupted',error='restart' where status='running'"
                )
        except BaseException:
            if hasattr(self, "db"):
                self.db.close()
            self.lock.release()
            raise

    def close(self):
        self.db.close()
        self.lock.release()

    def migrate(self):
        v = self.q("pragma user_version").fetchone()[0]
        if v > 1:
            raise RuntimeError("database newer than this application")
        if v == 0:
            if self.q("select 1 from sqlite_master where type='table'").fetchone():
                self.backup(self.cfg.home / ("before-v1-" + uid() + ".sqlite"))
            script = Path(__file__).with_name("001.sql").read_text("utf8")
            self.db.executescript("BEGIN IMMEDIATE;" + script)
            self.q(
                "insert into profiles values(?,?,1,1,?)",
                (uid(), Profile().model_dump_json(), self.now()),
            )
            self.q("commit")

        # These additive indexes are safe for existing v1 snapshots. A status
        # refresh should not walk every token event since the last scan.
        install_event_indexes(self.db)

    def backup(self, path):
        if path.exists():
            raise ValueError("backup destination exists")
        out = sqlite3.connect(path)
        try:
            self.db.backup(out)
            if out.execute("pragma integrity_check").fetchone()[0] != "ok":
                raise RuntimeError("backup failed")
        finally:
            out.close()

    @contextmanager
    def tx(self):
        self.q("begin immediate")
        try:
            yield
            self.q("commit")
        except BaseException:
            if self.db.in_transaction:
                self.q("rollback")
            raise

    def rows(self, sql, *args):
        return [dict(r) for r in self.q(sql, args)]

    def one(self, sql, *args):
        row = self.q(sql, args).fetchone()
        if row is None:
            raise LookupError("record not found")
        return dict(row)

    def get(self, table, id):
        return self.one(f"select * from {table} where id=?", id)

    def event(self, kind, actor="runtime", **data):
        return self.q(
            "insert into events(type,data,ts,actor) values(?,?,?,?)",
            (kind, encode(data), self.now(), actor),
        ).lastrowid

    def control(self):
        return self.one("select * from controls")

    def profile(self):
        return json.loads(
            self.one("select profile from profiles where active=1")["profile"]
        )

    def enqueue(self, kind, payload, intention=None, priority=5):
        key = uid()
        self.q(
            "insert into tasks(id,intention,kind,payload,priority,status,ts,due) values(?,?,?,?,?,'queued',?,?)",
            (key, intention, kind, encode(payload), priority, self.now(), self.now()),
        )
        self.event("queued", task=key, kind_name=kind)
        return key

    def depend(self, child, parent):
        if self.q(
            """WITH RECURSIVE upstream(id) AS (SELECT ? UNION SELECT parent FROM dependencies JOIN upstream ON child=id)
         SELECT 1 FROM upstream WHERE id=?""",
            (parent, child),
        ).fetchone():
            raise ValueError("cyclic dependency")
        self.q("insert or ignore into dependencies values(?,?)", (child, parent))

    def claim(self, background=True, *, explicit=False, capacity=1, borrow=False):
        with self.tx():
            ctrl = self.control()
            if ctrl["mode"] == "stopped":
                return None
            for old in self.rows(
                "select * from tasks where status='running' and expires<=?", self.now()
            ):
                self.release(old, "expired")
            running = self.rows("select kind from tasks where status='running'")
            if len(running) >= capacity:
                return None
            # Preserve transcript order. One model lane stays available for speech.
            chat = any(t["kind"] == "chat" for t in running)
            room = not running or len(running) - int(chat) < capacity - 1
            eligible = self.rows(
                """select t.* from tasks t left join intentions i on i.id=t.intention
             where t.status in ('queued','retry-wait') and t.due<=? and ((t.kind='chat' and ?) or
                 (t.kind!='chat' and (? or (? and t.kind='ponder')) and (? or (? and t.kind='analyze'))))
             and (t.kind!='discover' or
                 (select count(*) from intentions where status in ('queued','running','paused','blocked')) < ?)
             and (t.kind!='ponder' or json_extract(t.payload,'$.early') is null
                  or json_extract(t.payload,'$.stage')=0
                  or exists(select 1 from turns a where a.id=json_extract(t.payload,'$.answer') and a.status='final'))
             and (t.intention is null or i.status='queued')
             and not exists (select 1 from dependencies d join intentions p on p.id=d.parent
             where d.child=t.intention and p.status not in ('completed','archived'))
             order by (t.kind='chat') desc,case when t.kind!='chat' then t.priority+cast((?-t.ts)/60 as int) else 0 end desc,t.rowid limit 1""",
                self.now(),
                not chat,
                room,
                borrow and not chat and capacity > 1,
                background and ctrl["mode"] == "running",
                explicit and ctrl["mode"] == "running",
                self.cfg.max_active,
                self.now(),
            )
            if not eligible:
                return None
            task = eligible[0]
            self.q(
                """update tasks set status='running',revision=revision+1,token=?,expires=?,started=?,epoch=?,attempts=attempts+1 where id=?""",
                (
                    uid(),
                    self.now() + self.cfg.lease,
                    self.now(),
                    ctrl["epoch"],
                    task["id"],
                ),
            )
            self.set_goal(task, "running")
            self.event("claimed", task=task["id"])
            claimed = self.get("tasks", task["id"])
            if not room and claimed["kind"] != "chat":
                claimed["borrowed"] = True
            return claimed

    def set_goal(self, t, status, error=None):
        if t["intention"]:
            self.q(
                "update intentions set revision=revision+1,status=?,updated=?,error=? where id=?",
                (status, self.now(), error, t["intention"]),
            )

    def current(self, t):
        return bool(
            self.q(
                """select 1 from tasks t,controls c where t.id=? and t.status='running' and t.token=? and t.revision=?
            and t.kind=? and t.intention is ?
            and (t.intention is null or exists(select 1 from intentions i where i.id=t.intention and i.status='running'))
            and t.expires>? and (t.kind='chat' and c.mode!='stopped' or t.epoch=c.epoch and c.mode='running')""",
                (
                    t["id"],
                    t["token"],
                    t["revision"],
                    t["kind"],
                    t["intention"],
                    self.now(),
                ),
            ).fetchone()
        )

    def renew(self, t):
        if not self.current(t):
            return False
        self.q(
            "update tasks set expires=? where id=?",
            (self.now() + self.cfg.lease, t["id"]),
        )
        return True

    def release(self, t, reason, status="queued", delay=0, failed=False):
        row = self.q(
            """update tasks set status=?,error=?,due=?,token=null,expires=null,errors=errors+?
          where id=? and token=? and revision=? and status='running'""",
            (
                status,
                reason,
                self.now() + delay,
                int(failed),
                t["id"],
                t["token"],
                t["revision"],
            ),
        )
        if row.rowcount:
            if t["intention"] and reason in ("restart", "expired"):
                # A hard exit skips the scheduler's monotonic accounting. The
                # previous lease gives an upper bound without charging downtime
                # after expiry. A recovered lease is released exactly once.
                end = min(self.now(), t["expires"])
                if end < t["started"]:
                    end = t["expires"]
                self.q(
                    "update intentions set seconds=seconds+? where id=?",
                    (max(0.0, end - t["started"]), t["intention"]),
                )
            self.set_goal(t, "queued" if status == "retry-wait" else status, reason)
            self.q(
                "update runs set status='interrupted',error=? where task=? and status='running'",
                (reason, t["id"]),
            )
            self.event("released", task=t["id"], reason=reason, status=status)
            if t["kind"] == "chat":
                self.q(
                    "update turns set status=?,text='' where id=?",
                    (
                        "interrupted" if status == "queued" else status,
                        json.loads(t["payload"])["answer"],
                    ),
                )

    def finish(self, t, decision, refs, status="completed"):
        if not self.current(t):
            raise RuntimeError("stale task")
        self.q(
            "insert into checkpoints values(?,?,?,?,?,?,?)",
            (
                uid(),
                t["id"],
                t["revision"],
                t["intention"],
                self.now(),
                decision,
                encode(refs),
            ),
        )
        self.q(
            "update tasks set status='completed',token=null,expires=null where id=?",
            (t["id"],),
        )
        self.set_goal(t, status)
        self.event("checkpoint", task=t["id"], decision=decision, status=status)

    def reserve(self, t, role, model, route, amount):
        if type(amount) is not int or amount < 1:
            raise ValueError("invalid token reservation")
        day = datetime.fromtimestamp(self.now()).date().isoformat()
        key = uid()
        with self.tx():
            if not self.current(t):
                raise RuntimeError("stale task")
            if t["kind"] != "chat" or role == "research":
                self.q("insert or ignore into daily(day) values(?)", (day,))
                if not self.q(
                    "update daily set tokens=tokens+? where day=? and tokens+?<=?",
                    (amount, day, amount, self.cfg.daily),
                ).rowcount:
                    raise Limit("daily allowance")
                if (
                    t["intention"]
                    and not self.q(
                        """update intentions set attempts=attempts+1,tokens=tokens+?
                    where id=? and attempts<? and tokens+?<=?""",
                        (
                            amount,
                            t["intention"],
                            self.cfg.max_attempts,
                            amount,
                            self.cfg.tokens,
                        ),
                    ).rowcount
                ):
                    raise Limit("investigation allowance")
            self.q(
                "insert into runs values(?,?,?,?,?,?,'running',?,?,?,null,null,null)",
                (
                    key,
                    t["id"],
                    t["revision"],
                    role,
                    model,
                    self.now(),
                    encode(route),
                    day,
                    amount,
                ),
            )
            self.event("run", run=key, model=model, role=role)
        return key

    def settle(self, t, key, status, elapsed, usage, error=None):
        with self.tx():
            run = self.get("runs", key)
            if run["task"] != t["id"] or run["revision"] != t["revision"]:
                raise RuntimeError("run belongs to a different task revision")
            if run["status"] != "running":
                return
            if self.get("tasks", run["task"])["token"] != t["token"]:
                raise RuntimeError("stale run lease")
            current = self.current(t)
            if not current:
                status = "stale"
            self.q(
                "update runs set usage=?,status=?,elapsed=?,error=? where id=?",
                (encode(usage), status, elapsed, error, key),
            )
            if (
                current
                and (t["kind"] != "chat" or run["role"] == "research")
                and usage
                and all(
                    type(usage.get(k)) is int and usage[k] >= 0
                    for k in ("input_tokens", "output_tokens")
                )
            ):
                refund = (
                    run["reserved"] - usage["input_tokens"] - usage["output_tokens"]
                )
                self.q(
                    "update daily set tokens=tokens-? where day=?", (refund, run["day"])
                )
                self.q(
                    "update intentions set tokens=tokens-? where id=?",
                    (refund, t["intention"]),
                )
            self.event("run_end", run=key, status=status)
