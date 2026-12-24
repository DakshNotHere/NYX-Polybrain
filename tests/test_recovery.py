"""Offline fault injection against real queues, controls, grants and transactions."""

from __future__ import annotations

import asyncio
import errno
import json
import sqlite3
import time
from datetime import datetime

import pytest

from nyx import execution, simulation
from nyx.cognition import Review
from nyx.core import Settings, uid
from nyx.providers import ProviderError
from nyx.runtime import Runtime
from nyx.store import Limit


class ManualClock:
    """Advance retry deadlines explicitly, without replacing asyncio timers."""

    elapsed = staticmethod(time.monotonic)

    def __init__(self):
        self.stamp = 1_800_000_000.0

    def now(self):
        return self.stamp


@pytest.fixture
def cfg(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "fixture.md").write_text(
        "Synthetic evidence. The earlier calibration checklist required a signal check.",
        encoding="utf-8",
    )
    return Settings(home=tmp_path / "instance", roots=[root], context=8192, high=100)


def enqueue(rt, topic="calibration", priority=4):
    with rt.s.tx():
        ref = rt.mem.add(f"The {topic} checklist keeps failing.")
        return rt.relay.create(
            topic,
            f"Review {topic} checklist",
            "Recurring user concern",
            [ref],
            topic,
            "Give a grounded comparison and test",
            priority,
        )


async def wait(rt, condition):
    async with asyncio.timeout(5):
        while not condition():
            if rt.loop_task.done():
                await rt.loop_task
                pytest.fail("Unexpected scheduler exit")
            await asyncio.sleep(0.002)


async def terminal(rt, key):
    await wait(
        rt,
        lambda: (
            rt.s.get("intentions", key)["status"]
            in {"completed", "blocked", "cancelled"}
        ),
    )
    return rt.s.get("intentions", key)


async def action(rt, key, command, **extra):
    revision = (
        rt.s.get("intentions", key)["revision"] if key else rt.s.control()["revision"]
    )
    return await rt.request(
        "PATCH" if key else "POST",
        f"/intentions/{key}" if key else "/controls",
        {"request_id": uid(), "action": command, "revision": revision, **extra},
    )


def no_success(rt):
    assert not rt.s.rows("SELECT id FROM deliveries")
    assert not list((rt.cfg.home / "outputs").glob("*.md"))
    assert not rt.s.rows("SELECT id FROM intentions WHERE status='completed'")


@pytest.mark.parametrize(
    "failure,attempts",
    [
        ("unavailable", 3),
        ("overloaded", 3),
        ("stall", 3),
        ("timeout", 3),
        ("denied", 1),
        ("malformed", 2),
        ("fabricated_reference", 2),
    ],
)
async def test_bounded_worker_failures_and_repair(cfg, failure, attempts):
    clock = ManualClock()
    rt = Runtime(cfg, clock=clock)
    generate = rt.provider.generate
    calls = []

    async def broken(*args, **kwargs):
        calls.append(clock.now())
        if failure in ("malformed", "fabricated_reference"):
            result = await generate(*args, **kwargs)
            if failure == "malformed":
                result.text = "{'unclosed':"
            else:
                result.text = json.dumps(
                    json.loads(result.text) | {"citations": [99999]}
                )
            return result
        raise ProviderError(failure)

    try:
        key = enqueue(rt)
        rt.provider.generate = broken
        await rt.start()
        for expected in [1, 4][: attempts - 1]:
            await wait(
                rt, lambda: rt.s.rows("SELECT id FROM tasks WHERE status='retry-wait'")
            )
            due = rt.s.one("SELECT due FROM tasks WHERE status='retry-wait'")["due"]
            assert expected * 0.89 <= due - clock.now() <= expected * 1.11
            clock.stamp = due
            rt.wake.set()
            await wait(rt, lambda delay=expected: len(calls) > (1 if delay == 1 else 2))
        goal = await terminal(rt, key)
        assert goal["status"] == "blocked" and goal["error"]
        assert goal["attempts"] == len(calls) == attempts
        assert not rt.s.rows(
            "SELECT id FROM findings WHERE kind IN ('hypothesis','proposal')"
        )
        no_success(rt)
        rt.provider.generate = generate
        await action(rt, key, "resume")
        assert (await terminal(rt, key))["status"] == "completed"
        assert len(rt.s.rows("SELECT id FROM deliveries")) == 1
    finally:
        await rt.close()


async def test_simulated_provider_outage_gives_honest_chat_status_and_recovers(cfg):
    clock = ManualClock()
    rt = Runtime(cfg, clock=clock)
    generate = rt.provider.generate

    async def unavailable(*args, **kwargs):
        raise ProviderError("unavailable")

    try:
        rt.provider.generate = unavailable
        await rt.start()
        first = await rt.request(
            "POST", "/turns", {"text": "Hello", "request_id": uid()}
        )
        for attempt in (1, 2):
            await wait(
                rt,
                lambda count=attempt: rt.s.rows(
                    "SELECT id FROM tasks WHERE status='retry-wait' AND attempts=?",
                    count,
                ),
            )
            clock.stamp += 6
            rt.wake.set()
        await wait(rt, lambda: rt.s.get("turns", first["answer"])["status"] == "failed")
        assert "unavailable" in rt.s.get("turns", first["answer"])["text"].lower()
        assert len(rt.s.rows("SELECT id FROM runs WHERE status='failed'")) == 3
        rt.provider.generate = generate
        second = await rt.request(
            "POST", "/turns", {"text": "Hello", "request_id": uid()}
        )
        await wait(rt, lambda: rt.s.get("turns", second["answer"])["status"] == "final")
        assert not rt.s.rows("SELECT id FROM intentions")
    finally:
        await rt.close()


async def test_stale_generation_cannot_commit(cfg):
    clock = ManualClock()
    rt = Runtime(cfg, clock=clock)
    generate = rt.provider.generate

    async def expire(*args, **kwargs):
        result = await generate(*args, **kwargs)
        clock.stamp += cfg.lease + 1
        return result

    try:
        key = enqueue(rt)
        rt.provider.generate = expire
        await rt.start()
        blocked = await terminal(rt, key)
        assert blocked["status"] == "blocked"
        assert blocked["error"] == "stale generation"
        assert blocked["attempts"] == 1
        assert rt.s.one("SELECT status FROM runs")["status"] == "stale"
        assert not rt.s.rows("SELECT id FROM findings WHERE kind='hypothesis'")
        no_success(rt)
        rt.provider.generate = generate
        await action(rt, key, "resume")
        assert (await terminal(rt, key))["status"] == "completed"
    finally:
        await rt.close()


@pytest.mark.parametrize(
    "command,expected", [("pause", "paused"), ("cancel", "cancelled")]
)
async def test_late_answer_after_owner_revokes_worker(cfg, command, expected):
    started = asyncio.Event()
    returned = asyncio.Event()
    rt = Runtime(cfg)
    generate = rt.provider.generate

    async def late(*args, **kwargs):
        result = await generate(*args, **kwargs)
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            # A transport can race cancellation, so return an otherwise valid answer.
            returned.set()
            return result

    try:
        key = enqueue(rt)
        rt.provider.generate = late
        await rt.start()
        await asyncio.wait_for(started.wait(), 5)
        await action(rt, key, command)
        await asyncio.wait_for(returned.wait(), 5)
        await wait(rt, lambda: rt.active is None)
        assert rt.s.get("intentions", key)["status"] == expected
        assert not rt.s.rows("SELECT id FROM findings WHERE kind='hypothesis'")
        assert rt.s.one("SELECT status FROM runs")["status"] == "interrupted"
        no_success(rt)
    finally:
        await rt.close()
    reopened = Runtime(cfg)
    try:
        await reopened.start()
        await asyncio.sleep(0)
        assert reopened.s.get("intentions", key)["status"] == expected
        assert not reopened.s.rows(
            "SELECT id FROM tasks WHERE status IN ('running','queued')"
        )
        if command == "pause":
            await action(reopened, key, "resume")
            assert (await terminal(reopened, key))["status"] == "completed"
        else:
            with pytest.raises(RuntimeError):
                await action(reopened, key, "resume")
            assert enqueue(reopened) is None
            no_success(reopened)
    finally:
        await reopened.close()


@pytest.mark.parametrize("command,expected", [("pause", "paused"), ("stop", "stopped")])
async def test_global_controls_persist_without_a_client(cfg, command, expected):
    rt = Runtime(cfg)
    try:
        key = enqueue(rt)
        await action(rt, None, command)
        assert rt.s.control()["mode"] == expected
    finally:
        await rt.close()
    reopened = Runtime(cfg)
    try:
        await reopened.start()
        await asyncio.sleep(0)
        assert reopened.s.control()["mode"] == expected
        turn = {"text": "Hello", "request_id": uid()}
        if command == "pause":
            result = await reopened.request("POST", "/turns", turn)
            await wait(
                reopened,
                lambda: reopened.s.get("turns", result["answer"])["status"] == "final",
            )
        else:
            with pytest.raises(RuntimeError, match="stopped"):
                await reopened.request("POST", "/turns", turn)
        assert not reopened.s.rows(
            "SELECT id FROM tasks WHERE intention=? AND attempts>0", key
        )
        no_success(reopened)
        await action(reopened, None, "resume")
        assert (await terminal(reopened, key))["status"] == "completed"
    finally:
        await reopened.close()


@pytest.mark.parametrize("failure", ["missing", "changed", "unreadable"])
async def test_file_lost_after_tool_read_never_becomes_a_verified_finding(
    cfg, failure, monkeypatch
):
    rt = Runtime(cfg)
    target = cfg.roots[0] / "fixture.md"
    changed = False

    def fault(where):
        nonlocal changed
        if where == "observation" and not changed:
            changed = True
            if failure == "missing":
                target.unlink()
            elif failure == "changed":
                target.write_text("Changed calibration evidence.")
            else:

                def inaccessible(*args):
                    raise PermissionError("permission revoked")

                monkeypatch.setattr(execution, "_verified_bytes", inaccessible)

    try:
        key = enqueue(rt)
        rt.fault = fault
        await rt.start()
        assert (await terminal(rt, key))["status"] == "blocked"
        assert changed and not rt.s.rows("SELECT id FROM findings")
        no_success(rt)
        monkeypatch.undo()
        target.write_text("New synthetic calibration report with a revised checklist.")
        rt.refresh()
        rt.wake.set()
        assert (await terminal(rt, key))["status"] == "completed"
        text = rt.s.one("SELECT text FROM deliveries")["text"]
        assert "revised checklist" in text and "signal check" not in text
    finally:
        await rt.close()


async def test_missing_project_history_still_allows_a_provisional_proposal(cfg):
    (cfg.roots[0] / "fixture.md").unlink()
    rt = Runtime(cfg)
    try:
        key = enqueue(rt)
        await rt.start()
        assert (await terminal(rt, key))["status"] == "completed"
        delivery = rt.s.one("SELECT text,refs FROM deliveries")
        assert (
            "provisional" in delivery["text"].lower()
            and "missing" in delivery["text"].lower()
        )
        assert all(
            rt.mem.read(k)["kind"] == "statement" for k in json.loads(delivery["refs"])
        )
    finally:
        await rt.close()


async def test_full_artifact_volume_does_not_claim_publication(cfg, monkeypatch):
    def no_space(*args):
        raise OSError(errno.ENOSPC, "Synthetic output volume full")

    monkeypatch.setattr(execution, "_publish_new", no_space)
    rt = Runtime(cfg)
    try:
        key = enqueue(rt)
        await rt.start()
        assert (await terminal(rt, key))["status"] == "blocked"
        no_success(rt)
        assert (
            rt.s.one("SELECT status FROM actions WHERE tool='create_artifact'")[
                "status"
            ]
            == "failed"
        )
        monkeypatch.undo()
        await action(rt, key, "resume")
        assert (await terminal(rt, key))["status"] == "completed"
        assert len(list((cfg.home / "outputs").glob("*.md"))) == 1
    finally:
        await rt.close()


async def test_actual_sqlite_full_reverts_unaccepted_turn(cfg):
    # Restrict this temporary database's page count, never the system volume.
    rt = Runtime(cfg)
    try:
        previous = rt.mem.add("Earlier committed memory")
        n = rt.s.q("PRAGMA page_count").fetchone()[0]
        old = rt.s.q("PRAGMA max_page_count").fetchone()[0]
        rt.s.q(f"PRAGMA max_page_count={n}")
        try:
            with pytest.raises(sqlite3.OperationalError) as err:
                await rt.request(
                    "POST",
                    "/turns",
                    {"request_id": "full", "text": "bounded text " * 18000},
                )
            assert getattr(err.value, "sqlite_errorcode", None) == sqlite3.SQLITE_FULL
        finally:
            rt.s.q(f"PRAGMA max_page_count={old}")
        assert rt.mem.valid(previous)
        assert not rt.s.rows("SELECT id FROM turns")
        assert not rt.s.rows("SELECT id FROM requests WHERE id='full'")
        assert rt.s.q("PRAGMA integrity_check").fetchone()[0] == "ok"
        await rt.start()
        result = await rt.request(
            "POST", "/turns", {"request_id": "full", "text": "Hello"}
        )
        await wait(rt, lambda: rt.s.get("turns", result["answer"])["status"] == "final")
    finally:
        await rt.close()


TOPICS = ("calibration", "orchard", "publishing", "latency", "formatting")


@pytest.mark.parametrize("topic", TOPICS)
@pytest.mark.parametrize("case", ["loop", "duplicate", "blocked", "success"])
async def test_twenty_completion_scripts(cfg, topic, case, monkeypatch):
    simulate = simulation.simulate

    def script(schema, records, context):
        response = simulate(schema, records, context)
        if schema is Review:
            if case == "loop":
                response.action = "search"
                response.query = topic
            if case == "blocked":
                response.action = "block"
        return response

    monkeypatch.setattr(simulation, "simulate", script)
    rt = Runtime(cfg)
    try:
        key = enqueue(rt, topic)
        if case == "duplicate":
            assert enqueue(rt, topic) == key
            assert len(rt.s.rows("SELECT id FROM tasks")) == 1
        await rt.start()
        goal = await terminal(rt, key)
        assert goal["steps"] <= cfg.max_steps and goal["attempts"] <= cfg.max_attempts
        assert goal["tokens"] <= cfg.tokens and goal["tools"] <= cfg.max_tools
        assert not rt.s.rows(
            "SELECT signature FROM findings GROUP BY signature HAVING count(*)>1"
        )
        assert not rt.s.rows(
            "SELECT id FROM tasks WHERE status IN ('running','queued','retry-wait')"
        )
        if case == "blocked":
            assert goal["status"] == "blocked" and goal["error"] == "review blocked"
            no_success(rt)
        else:
            assert goal["status"] == "completed"
            if case == "loop":
                assert len(rt.s.rows("SELECT id FROM actions WHERE tool='search'")) >= 2
            (delivery,) = rt.s.rows("SELECT * FROM deliveries")
            ack = f"/deliveries/{delivery['id']}/ack"
            for _ in range(2):
                await rt.request("POST", ack, {"request_id": "same-ack"})
            assert rt.s.one("SELECT status FROM deliveries")["status"] == "acknowledged"
            assert len(list((cfg.home / "outputs").glob("*.md"))) == 1
            assert len(rt.s.rows("SELECT id FROM intentions")) == 1
    finally:
        await rt.close()


@pytest.mark.parametrize(
    "limit,value",
    [
        ("tokens", 1),
        ("daily", 1),
        ("max_attempts", 1),
        ("max_steps", 1),
        ("max_tools", 1),
    ],
)
async def test_small_budgets_park_without_repeating(cfg, limit, value):
    setattr(cfg, limit, value)
    rt = Runtime(cfg)
    try:
        key = enqueue(rt)
        await rt.start()
        goal = await terminal(rt, key)
        assert goal["status"] == "blocked"
        assert goal["tokens"] <= cfg.tokens and goal["attempts"] <= cfg.max_attempts
        assert goal["steps"] <= cfg.max_steps and goal["tools"] <= cfg.max_tools
        assert all(d["tokens"] <= cfg.daily for d in rt.s.rows("SELECT * FROM daily"))
        no_success(rt)
    finally:
        await rt.close()


async def test_dependencies_reprioritization_and_cycle_prevention(cfg):
    rt = Runtime(cfg)
    try:
        first = enqueue(rt, "calibration", 1)
        second = enqueue(rt, "archive", 9)
        rt.s.depend(second, first)
        with pytest.raises(ValueError, match="cyclic"):
            rt.s.depend(first, second)
        await action(rt, second, "reprioritize", priority=10)
        assert (
            rt.s.one("SELECT priority FROM tasks WHERE intention=?", second)["priority"]
            == 10
        )
        await rt.start()
        assert (await terminal(rt, second))["status"] == "completed"
        assert [
            row["intention"]
            for row in rt.s.rows("SELECT intention FROM deliveries ORDER BY rowid")
        ] == [first, second]
    finally:
        await rt.close()


@pytest.mark.parametrize("age", [6, 300])
async def test_recovery_charges_orphan_to_lease_expiry_once(cfg, age):
    cfg.active_seconds = 5
    clock = ManualClock()
    rt = Runtime(cfg, clock=clock)
    try:
        key = enqueue(rt)
        task = rt.s.claim()
        rt.s.reserve(task, "research", "mock", {}, 280)
        clock.stamp += 2
        assert rt.s.renew(task)
        clock.stamp += age
    finally:
        # No scheduler or release. The next store owner recovers the claim.
        await rt.close()

    expected = 2 + min(cfg.lease, age)
    for _ in range(2):
        recovered = Runtime(cfg, clock=clock)
        try:
            item = recovered.s.get("intentions", key)
            assert item["seconds"] == expected
            assert item["tokens"] == 280 and item["attempts"] == 1
            assert item["status"] == "queued"
            assert recovered.s.one("SELECT status FROM runs")["status"] == "interrupted"
            assert recovered.s.one("SELECT tokens FROM daily")["tokens"] == 280
        finally:
            await recovered.close()

    recovered = Runtime(cfg, clock=clock)
    try:
        await recovered.start()
        assert (await terminal(recovered, key))["error"] == "time allowance"
        assert not recovered.s.rows("SELECT * FROM actions")
        assert len(recovered.s.rows("SELECT * FROM runs")) == 1
        no_success(recovered)
    finally:
        await recovered.close()


async def test_budget_for_midnight_retries_and_candidate_scans(cfg):
    cfg.daily = 100
    clock = ManualClock()
    clock.stamp = datetime(2026, 11, 11, 23, 59, 59).timestamp()
    rt = Runtime(cfg, clock=clock)
    try:
        store = rt.s
        key = enqueue(rt)
        task = store.claim()
        run = store.reserve(task, "research", "mock", {}, 75)
        clock.stamp += 2
        usage = {"input_tokens": 24, "output_tokens": 16}
        store.settle(task, run, "completed", 2, usage)
        store.settle(task, run, "completed", 2, usage)
        assert store.get("intentions", key)["tokens"] == 40
        with store.tx():
            store.finish(task, "complete", [])
            store.enqueue("scan", {})
        scan = store.claim()
        store.reserve(scan, "reflection", "mock", {}, cfg.daily)
        with store.tx():
            store.release(scan, "interrupted")
        retry = store.claim()
        with pytest.raises(Limit, match="daily allowance"):
            store.reserve(retry, "reflection", "mock", {}, 1)
        assert store.rows("SELECT * FROM daily ORDER BY day") == [
            {"day": "2026-11-11", "tokens": 40},
            {"day": "2026-11-12", "tokens": 100},
        ]
        assert store.get("intentions", key)["tokens"] == 40
        assert len(store.rows("SELECT id FROM runs")) == 2
    finally:
        await rt.close()


async def test_run_accounting_bound_to_owner_revision_and_lease(cfg):
    clock = ManualClock()
    rt = Runtime(cfg, clock=clock)
    try:
        store = rt.s
        key = enqueue(rt)
        first = store.claim()
        second_key = enqueue(rt, "orchard", priority=1)
        with pytest.raises(RuntimeError, match="stale task"):
            store.reserve(first | {"intention": second_key}, "research", "mock", {}, 1)
        for bad in (0, -1, 0.5, False):
            with pytest.raises(ValueError):
                store.reserve(first, "research", "mock", {}, bad)
        store.reserve(first, "research", "mock", {}, 100)
        clock.stamp += cfg.lease + 1
        second = store.claim()
        assert first["id"] == second["id"] and first["revision"] != second["revision"]
        run = store.reserve(second, "research", "mock", {}, 100)
        usage = {"input_tokens": 1, "output_tokens": 2}
        for wrong in (first, second | {"id": uid()}, second | {"token": uid()}):
            with pytest.raises(RuntimeError):
                store.settle(wrong, run, "completed", 1, usage)
        assert store.get("runs", run)["status"] == "running"
        assert store.get("intentions", key)["tokens"] == 200
        assert store.get("intentions", second_key)["tokens"] == 0
        clock.stamp += cfg.lease + 1
        store.settle(second, run, "completed", 1, usage)
        assert store.get("runs", run)["status"] == "stale"
        assert store.get("intentions", key)["tokens"] == 200
        assert store.one("SELECT tokens FROM daily")["tokens"] == 200
        no_success(rt)
    finally:
        await rt.close()


@pytest.mark.parametrize("unavailable", [98.4, None])
async def test_memory_pressure_suspends_only_background(cfg, monkeypatch, unavailable):
    clock = ManualClock()
    clock.elapsed = clock.now
    cfg.high = 85
    cfg.low = 75
    cfg.cool_seconds = 10
    pressure = {"ram_percent": unavailable}
    monkeypatch.setattr("nyx.runtime.resources", lambda: pressure)
    rt = Runtime(cfg, clock=clock)
    try:
        key = enqueue(rt)
        await rt.start()
        await wait(rt, lambda: rt.pressure)
        answer = await rt.request("POST", "/turns", {"text": "Hi", "request_id": uid()})
        await wait(
            rt,
            lambda: rt.s.get("turns", answer["answer"])["status"] == "final",
        )
        pressure["ram_percent"] = 65.0
        rt.wake.set()
        await wait(rt, lambda: rt.pressure_gate.since_low is not None)
        clock.stamp += 9
        rt.wake.set()
        await wait(rt, lambda: not rt.wake.is_set())
        assert rt.pressure
        assert not rt.s.rows(
            "SELECT id FROM tasks WHERE intention=? AND attempts>0", key
        )
        clock.stamp += 1
        rt.wake.set()
        assert (await terminal(rt, key))["status"] == "completed"
        assert not rt.pressure
    finally:
        await rt.close()
