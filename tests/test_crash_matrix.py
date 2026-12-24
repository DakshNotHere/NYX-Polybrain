"""Kill a real runtime process, then restart against its actual SQLite WAL."""

from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

from nyx.core import Settings
from nyx.runtime import Runtime

QUESTION = {
    "text": "I miss the old NYX personality. The current replies feel flat and generic.",
    "request_id": "synthetic-concern",
}
ACK = {"request_id": "acknowledge-result"}


def input_for(phase):
    if phase == "generation":
        # A direct question streams. Unsolicited feedback is held for validation.
        return {
            **QUESTION,
            "text": QUESTION["text"] + " What did I prefer about the earlier replies?",
        }
    return QUESTION


def settings(base: Path) -> Settings:
    return Settings(
        home=base / "instance", roots=[base / "evidence"], high=100, context=8192
    )


async def child(base: Path, phase: str):
    cfg = settings(base)
    cfg.roots[0].mkdir()
    (cfg.roots[0] / "fixture.md").write_text(
        "Synthetic record. Earlier NYX replies used dry wit when invited.",
        encoding="utf-8",
    )
    rt = Runtime(cfg)
    rt.mem.add(
        "I liked the earlier NYX personality and distinctive replies.",
        "statement",
        "synthetic-history",
    )
    generating = False

    def freeze():
        # Handshake with the independent killer, without gracefully closing
        # connections, cancelling tasks or unwinding transactions.
        (base / "at-boundary").touch()
        time.sleep(90)
        raise AssertionError("parent failed to terminate child")

    def fault(where):
        nonlocal generating
        if phase == "buffered" and where == "generation":
            generating = True
            return
        if where != phase:
            return
        if where == "generation":
            generating = True
            return
        if where == "claim" and not rt.active["intention"]:
            return
        freeze()

    generate = rt.provider.generate

    async def stream(*args, **kwargs):
        # Kill mid-generation, after a genuine partial turn is durably visible.
        if generating and kwargs.get("on_delta"):
            callback = kwargs["on_delta"]

            async def first_delta(text):
                await callback(text)
                freeze()

            kwargs["on_delta"] = first_delta
        result = await generate(*args, **kwargs)
        if generating and phase == "buffered":
            assert kwargs.get("on_delta") is None and result.text
            freeze()
        return result

    rt.provider.generate = stream
    rt.fault = fault
    await rt.start()
    await rt.request("POST", "/turns", input_for(phase))
    async with asyncio.timeout(8):
        while not rt.s.rows("SELECT id FROM deliveries"):
            if rt.trace_error:
                raise rt.trace_error
            await asyncio.sleep(0.002)
    delivery = rt.s.one("SELECT id FROM deliveries")
    await rt.request("POST", f"/deliveries/{delivery['id']}/ack", ACK)
    raise AssertionError(f"Fault hook {phase} did not fire")


if __name__ == "__main__":
    asyncio.run(child(Path(sys.argv[1]), sys.argv[2]))
    sys.exit(1)


import pytest


def kill_at(base: Path, phase: str):
    with subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), str(base), phase],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    ) as process:
        try:
            timeout = time.monotonic() + 20
            while not (base / "at-boundary").exists():
                if process.poll() is not None:
                    pytest.fail(process.communicate()[0].decode(errors="replace"))
                if time.monotonic() >= timeout:
                    pytest.fail(f"Child never reached {phase}")
                time.sleep(0.01)
            process.kill()
            assert process.wait(timeout=10) != 0
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)


def snapshot(db):
    tables = (
        "profiles",
        "mem_records",
        "turns",
        "tasks",
        "intentions",
        "runs",
        "actions",
        "findings",
        "reviews",
        "deliveries",
        "events",
        "checkpoints",
        "requests",
    )
    return {
        name: {row[0] for row in db.execute(f"SELECT id FROM {name}")}
        for name in tables
    }


@pytest.mark.parametrize(
    "phase", ["claim", "generation", "buffered", "observation", "published", "ack"]
)
@pytest.mark.parametrize("_trial", range(10))
async def test_hard_termination_at_durable_boundaries(tmp_path, phase, _trial):
    await asyncio.to_thread(kill_at, tmp_path, phase)
    cfg = settings(tmp_path)
    db = sqlite3.connect(cfg.db)
    db.row_factory = sqlite3.Row
    output = cfg.home / "outputs"
    try:
        before = snapshot(db)
        committed = {
            table: {tuple(row) for row in db.execute(f"SELECT * FROM {table}")}
            for table in (
                "profiles",
                "mem_records",
                "actions",
                "findings",
                "reviews",
                "events",
                "checkpoints",
                "requests",
            )
        }
        assert before["mem_records"] and before["turns"]
        old = [
            dict(r) for r in db.execute("SELECT * FROM tasks WHERE status='running'")
        ]
        if phase == "generation":
            partial = db.execute(
                "SELECT text FROM turns WHERE status='streaming'"
            ).fetchone()[0]
            assert partial
        if phase == "buffered":
            assert not db.execute(
                "SELECT text FROM turns WHERE role='assistant' AND text!=''"
            ).fetchall()
        if phase == "claim":
            assert len(old) == 1 and old[0]["intention"]
        if phase == "observation":
            assert before["actions"]
        if phase == "published":
            assert len(list(output.glob("*.md"))) == 1
        if phase == "ack":
            assert len(before["deliveries"]) == 1
            assert (
                db.execute("SELECT status FROM deliveries").fetchone()[0] == "pending"
            )
        identity = db.execute("SELECT profile FROM profiles WHERE active=1").fetchone()[
            0
        ]
    finally:
        db.close()

    rt = Runtime(cfg)
    try:
        for previous in old:
            assert not rt.s.current(previous)
            with pytest.raises(RuntimeError, match="stale"):
                rt.s.finish(previous, "late", [])
        await rt.start()
        ready = time.monotonic()
        async with asyncio.timeout(5):
            while not rt.s.rows("SELECT id FROM deliveries"):
                if rt.trace_error:
                    raise rt.trace_error
                await asyncio.sleep(0.002)
        assert time.monotonic() - ready < 5
        assert (
            rt.s.one("SELECT profile FROM profiles WHERE active=1")["profile"]
            == identity
        )
        result = await rt.request("POST", "/turns", input_for(phase))
        answer = rt.s.get("turns", result["answer"])
        assert answer["status"] == "final"
        if phase == "generation":
            assert (
                answer["text"].startswith(partial)
                and answer["text"].count(partial) == 1
            )
            assert rt.s.rows("SELECT id FROM runs WHERE status='interrupted'")
        assert (
            len(
                rt.s.rows(
                    "SELECT id FROM turns WHERE role='user' AND text=?",
                    input_for(phase)["text"],
                )
            )
            == 1
        )

        (delivery,) = rt.s.rows("SELECT * FROM deliveries")
        assert delivery["text"] and all(
            rt.mem.valid(k) for k in json.loads(delivery["refs"])
        )
        url = f"/deliveries/{delivery['id']}/ack"
        ack = await rt.request("POST", url, ACK)
        assert ack["status"] == "acknowledged"
        assert await rt.request("POST", url, ACK) == ack
        assert (
            rt.s.one(
                "SELECT count(*) AS n FROM deliveries WHERE status='acknowledged'"
            )["n"]
            == 1
        )
        after = snapshot(rt.s.db)
        for table in before:
            assert before[table] <= after[table], table
        for table, rows in committed.items():
            assert rows <= {tuple(row) for row in rt.s.q(f"SELECT * FROM {table}")}, (
                table
            )
        assert len(after["intentions"]) == 1
        assert rt.s.one("SELECT status FROM intentions")["status"] == "completed"
        assert not rt.s.rows("SELECT id FROM tasks WHERE status!='completed'")
        assert not rt.s.rows("SELECT id FROM runs WHERE status='running'")
        assert not rt.s.rows(
            "SELECT task FROM checkpoints GROUP BY task HAVING count(*)>1"
        )
        assert not rt.s.rows(
            "SELECT signature FROM findings GROUP BY signature HAVING count(*)>1"
        )
        assert not rt.s.rows("SELECT id FROM checkpoints WHERE decision='late'")
        (artifact,) = output.glob("*.md")
        (receipt,) = rt.s.rows("SELECT * FROM mem_artifacts")
        assert receipt["state"] == "verified"
        assert receipt["sha256"] == hashlib.sha256(artifact.read_bytes()).hexdigest()
        assert rt.s.q("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not rt.s.rows("PRAGMA foreign_key_check")
    finally:
        await rt.close()
