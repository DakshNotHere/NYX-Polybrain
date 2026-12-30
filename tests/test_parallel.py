"""Reproducible interleaving, interruption, budget and identity checks."""

import asyncio
import json

import pytest

from nyx import parallel, personality
from nyx.core import Settings, uid
from nyx.runtime import Runtime

PAIR = ("voice:4b", "worker:14b")


def test_measured_gate_rejects_stale_or_queued_samples(tmp_path, monkeypatch):
    from nyx.runtime import adapter

    p = adapter(Settings(home=tmp_path, models=list(PAIR), serial=True))
    monkeypatch.setattr(p, "demo", False)
    monkeypatch.setattr(p, "dynamic", True)
    doc = {
        "version": 1,
        "fingerprint": p.report["fingerprint"],
        "pair": list(PAIR),
        "passed": True,
        "samples": [
            {
                "seconds": 0.3,
                "switches": 12,
                "chunks": [15, 20],
                "ram": 70,
                "idle": 0.3,
                "first": 0.32,
            }
            for _ in range(5)
        ],
    }

    def load():
        (tmp_path / "parallel.json").write_text(json.dumps(doc))
        parallel.restore(p, tmp_path)
        return p.pair

    assert load() == PAIR
    doc["samples"][0]["switches"] = 1
    doc["samples"][1]["seconds"] = 0
    assert load() is None
    doc["samples"][0]["switches"] = 12
    doc["fingerprint"] = "other"
    assert load() is None


@pytest.mark.parametrize("interrupt", [False, True])
async def test_chat_and_research_interleave(tmp_path, monkeypatch, interrupt):
    rt = Runtime(
        Settings(
            home=tmp_path,
            models=list(PAIR),
            coordination="reviewed",
            high=100,
            context=6144,
        )
    )
    rt.provider.pair = PAIR
    entered, release = asyncio.Event(), asyncio.Event()
    original = rt.provider.generate

    async def simulate(model, messages, **kw):
        if kw.get("tick"):
            tick = kw["tick"]
            if kw["role"] == "conversation":
                tick()
                await entered.wait()
                tick()
                release.set()
                await asyncio.sleep(0.01)
                tick()
            elif kw["role"] == "research":
                assert model == PAIR[1]
                assert "working on" not in str(messages)
                tick()
                entered.set()
                await release.wait()
                if interrupt:
                    await asyncio.Event().wait()
                tick()
        return await original(model, messages, **kw)

    monkeypatch.setattr(rt.provider, "generate", simulate)
    try:
        ticket = await rt.request(
            "POST", "/turns", {"text": "Hello", "request_id": uid()}
        )
        task = rt.s.claim()
        rt.active = task
        async with asyncio.timeout(3):
            job = asyncio.create_task(rt.dispatch(task))
            await entered.wait()
            if interrupt:
                await rt.request(
                    "POST", "/turns", {"text": "Hello again", "request_id": uid()}
                )
            await job
        assert rt.s.get("turns", ticket["answer"])["status"] == "final"
        assert rt.chat_pair is None
        runs = rt.s.rows("select role,status from runs where task=?", task["id"])
        assert [r["role"] for r in runs] == ["reasoning", "conversation", "research"]
        assert runs[-1]["status"] == ("interrupted" if interrupt else "completed")
        assert rt.s.one("select tokens from daily")["tokens"] > 0
        queued = rt.s.one("select payload from tasks where kind='ponder'")
        assert json.loads(queued["payload"])["stage"] == (0 if interrupt else 1)
        if not interrupt:
            result = rt.inspect("/turns", {})["items"][-1]
            assert (
                result["overlap"]["switches"] == 4 and result["overlap"]["seconds"] > 0
            )
    finally:
        await rt.close()


async def test_strong_voice_survives_reinforcement_and_restart(tmp_path):
    cfg = Settings(home=tmp_path)
    rt = Runtime(cfg)
    try:
        s = rt.s
        owner = personality.active(s)
        rev, b = personality.load(s, owner)
        for key, score in {"irony": 95, "warmth": -95}.items():
            b.template.traits[key].baseline = score
            b.state.values[key].current = score
        with s.tx():
            personality.save(s, owner, rev, b)
            for i in range(160):
                personality.learn(
                    s,
                    owner,
                    rev + i + 1,
                    {"warmth": 100, "irony": -100},
                    1,
                    "dialogue",
                    pulse=True,
                )
        rev, current = personality.load(s, owner)
        assert rev == 161
        assert current.state.values["warmth"].current <= -75
        assert current.state.values["irony"].current >= 75
        assert current.template == b.template
        prompt = personality.voice(current, "Hello")[0]
        assert "ironic contrast" in prompt and "reserved tone" in prompt
    finally:
        await rt.close()
    other = Runtime(cfg.model_copy(update={"models": list(PAIR)}))
    try:
        assert personality.inspect(other.s)["prompt"] == prompt
    finally:
        await other.close()


@pytest.mark.parametrize("control", ["pause", "complete", "close"])
async def test_independent_leases(tmp_path, monkeypatch, control):
    monkeypatch.setattr("nyx.runtime.resources", lambda: {"ram_percent": 50})
    rt = Runtime(Settings(home=tmp_path, models=list(PAIR), lease=0.3))
    rt.provider.pair = PAIR
    entered, chat, release, answer = (asyncio.Event() for _ in range(4))
    key = rt.s.enqueue("scan", {})
    original = rt.dispatch

    async def dispatch(task):
        if task["id"] == key:
            entered.set()
            await release.wait()
            with rt.s.tx():
                rt.s.finish(task, "independent", [])
        else:
            chat.set()
            await answer.wait()
            await original(task)

    monkeypatch.setattr(rt, "dispatch", dispatch)
    await rt.start()
    try:
        async with asyncio.timeout(5):
            await entered.wait()
            ticket = await rt.request(
                "POST", "/turns", {"text": "Hi", "request_id": uid()}
            )
            await chat.wait()
            assert len(rt.workers) == 2
            assert rt.active["kind"] == "chat"
            first = rt.s.get("tasks", key)
            await asyncio.sleep(0.36)
            assert all(rt.s.current(t) for t, _ in rt.workers.values())
            assert first["expires"] < rt.s.get("tasks", key)["expires"]
            if control == "close":
                await rt.close()
                assert not rt.workers
                return
            if control == "pause":
                await rt.request(
                    "POST",
                    "/controls",
                    {
                        "action": "pause",
                        "request_id": uid(),
                        "revision": rt.s.control()["revision"],
                    },
                )
            else:
                release.set()
            while key in rt.workers:
                await asyncio.sleep(0.005)
            assert rt.s.get("tasks", key)["status"] == (
                "queued" if control == "pause" else "completed"
            )
            assert rt.s.current(rt.active)
            answer.set()
            while rt.active:
                await asyncio.sleep(0.005)
            assert rt.s.get("turns", ticket["answer"])["status"] == "final"
    finally:
        await rt.close()


def test_common_decode_window_excludes_sequential_pairs():
    # A overlaps B and B overlaps C but all three never decode together.
    serial = parallel.group_metrics([[1, 2, 3], [1, 2, 3, 4, 5, 6], [4, 5, 6]])
    assert serial["seconds"] == serial["switches"] == 0
    streams = [[i + offset for i in range(10)] for offset in (0, 0.1, 0.2)]
    row = {**parallel.group_metrics(streams), "idle": 0.25, "first": 0.3, "ram": 50}
    assert parallel.qualified([row] * 5, 3)
    assert not parallel.qualified([{**row, "server": serial}] * 5, 3)
    assert not parallel.qualified([{**row, "server": None}] * 5, 3)
    assert parallel.qualified([{**row, "server": row}] * 5, 3)
    assert not parallel.qualified([row] * 5, 2)
    assert not parallel.qualified([{**row, "pair_switches": [8, 8, 0]}] * 5, 3)


async def test_restore_three_independent_runners_and_exclusive_drain(
    tmp_path, monkeypatch
):
    from nyx.runtime import adapter

    models = [*PAIR, "critic:3b", "turbo:35b"]
    p = adapter(Settings(home=tmp_path, models=models, serial=True))
    monkeypatch.setattr(p, "demo", False)
    monkeypatch.setattr(p, "dynamic", True)
    streams = [[i + offset for i in range(10)] for offset in (0, 0.1, 0.2)]
    row = {**parallel.group_metrics(streams), "idle": 0.25, "first": 0.3, "ram": 50}
    doc = {
        "version": 2,
        "fingerprint": p.report["fingerprint"],
        "runners": models[:3],
        "passed": True,
        "samples": [row] * 5,
    }
    path = tmp_path / "parallel.json"
    path.write_text(json.dumps(doc))
    parallel.restore(p, tmp_path)
    assert p.slots == 3
    assert len({p.admission(m)[0] for m in models[:3]}) == 3
    assert p.admission(models[-1]) == p.locks
    async with p.admission(models[2])[0]:
        drain = asyncio.create_task(p.drain())
        await asyncio.sleep(0)
        assert not drain.done()
    assert await asyncio.wait_for(drain, 1)
    doc["runners"] = [*PAIR, PAIR[1]]
    path.write_text(json.dumps(doc))
    parallel.restore(p, tmp_path)
    assert p.slots == 1


@pytest.mark.parametrize("first", ["conversation", "research"])
async def test_durable_early_evidence_waits_for_complete_answer(
    tmp_path, monkeypatch, first
):
    monkeypatch.setattr("nyx.runtime.resources", lambda: {"ram_percent": 50})
    rt = Runtime(
        Settings(
            home=tmp_path, models=list(PAIR), coordination="reviewed", context=6144
        )
    )
    rt.provider.pair = PAIR
    entered = {role: asyncio.Event() for role in ("conversation", "research")}
    release = {role: asyncio.Event() for role in entered}
    original = rt.provider.generate

    async def generate(model, messages, **kw):
        role = kw["role"]
        if role in entered:
            entered[role].set()
            await release[role].wait()
        return await original(model, messages, **kw)

    monkeypatch.setattr(rt.provider, "generate", generate)
    await rt.start()
    try:
        async with asyncio.timeout(5):
            ticket = await rt.request(
                "POST", "/turns", {"text": "Hi", "request_id": uid()}
            )
            for event in entered.values():
                await event.wait()
            assert len(rt.workers) == 2
            release[first].set()
            while not rt.s.rows(
                "select id from runs where role=? and status='completed'", first
            ):
                await asyncio.sleep(0.005)
            assert not rt.s.rows("select id from runs where role='reflection'")
            if first == "conversation":
                assert rt.s.get("turns", ticket["answer"])["status"] == "final"
            for event in release.values():
                event.set()
            while rt.active or rt.s.rows("select id from tasks where status='queued'"):
                await asyncio.sleep(0.005)
            assert rt.trace_error is None
            assert len(rt.s.rows("select id from tasks where kind='ponder'")) == 1
            assert len(rt.s.rows("select id from runs where role='research'")) == 1
            assert rt.s.rows(
                "select id from runs where role='reflection' and status='completed'"
            )
    finally:
        await rt.close()


async def test_background_workers_yield_only_borrowed_lane_to_chat(
    tmp_path, monkeypatch
):
    monkeypatch.setattr("nyx.runtime.resources", lambda: {"ram_percent": 50})
    rt = Runtime(Settings(home=tmp_path, serial=True, models=list(PAIR)))
    rt.provider.pair = PAIR
    first = rt.s.enqueue("scan", {})
    second = rt.s.enqueue("ponder", {})
    borrowed = asyncio.Event()
    chat = asyncio.Event()
    release = asyncio.Event()

    async def step(t):
        if t["id"] == second and t.get("borrowed"):
            borrowed.set()
        if t["kind"] == "chat":
            chat.set()
        await release.wait()
        with rt.s.tx():
            rt.s.finish(t, "done", [])

    monkeypatch.setattr(rt, "dispatch", step)
    await rt.start()
    try:
        async with asyncio.timeout(4):
            await borrowed.wait()
            await rt.request("POST", "/turns", {"text": "Hello", "request_id": uid()})
            await chat.wait()
            assert rt.s.get("tasks", second)["status"] == "queued"
            assert rt.s.get("tasks", first)["status"] == "running"
            release.set()
            while rt.s.get("tasks", second)["status"] != "completed":
                await asyncio.sleep(0.005)
            assert rt.s.get("tasks", first)["attempts"] == 1
            assert rt.s.get("tasks", second)["attempts"] == 2
    finally:
        await rt.close()


def test_server_clock_distinguishes_buffered_delivery_from_generation():
    from nyx.timeline import server_metrics

    assert server_metrics([[0, 1, 2], [3, 4, 5]], [3, 3])["seconds"] == 0
    assert server_metrics([[0, 1, 2], [1, 2, 3]], [4, 3]) is None
    assert server_metrics([[1, 0, 2], [2, 3, 4]], [3, 3]) is None
    assert server_metrics([[0, 2, 4, 6], [1, 3, 5, 7]], [4, 4])["switches"] == 5


def test_task_local_packet_clocks_never_store_content(monkeypatch):
    from nyx import timeline

    monkeypatch.setattr(
        timeline.time, "perf_counter_ns", iter(range(0, 1000000000, 1000000)).__next__
    )
    streams = timeline.Timeline()
    state = streams.start("one", {"id": "one", "revision": 1}, "a", "conversation", 30)
    timeline.mark("dispatch")
    for i in range(6):
        timeline.created(f"2026-01-01T00:00:00.{i * 2:02d}Z")
        streams.packet()
        if not i:
            other = streams.start(
                "two", {"id": "two", "revision": 4}, "b", "research", 30
            )
            timeline.mark("dispatch")
        else:
            other = (
                timeline.current.set(streams.live["two"]),
                timeline.server.set(streams.clocks["two"]),
            )
        timeline.created(f"2026-01-01T00:00:00.{i * 2 + 1:02d}Z")
        streams.packet()
        if i < 5:
            timeline.current.reset(other[0])
            timeline.server.reset(other[1])
    summary = streams.finish("two", other)
    assert summary["overlap"]["independent"]
    assert summary["overlap"]["server"]["switches"] >= 4
    assert streams.finish("one", state)["overlap"] == summary["overlap"]
    assert not streams.live and not streams.clocks
    assert timeline.current.get() is None


def test_long_trial_rejects_high_loaded_p95_even_when_peak_ratio_passes():
    row = {
        "ram": 71,
        "seconds": 0.4,
        "switches": 10,
        "chunks": [15, 20],
        "idle": 0.1,
        "first": 0.2,
    }
    rows = [row] * 49 + [{**row, "idle": 0.3}]
    assert parallel.passed(rows)
    assert not parallel.qualified(rows, 2)
    assert parallel.statistics(rows)["latency_ratio"] == 2
    assert parallel.statistics(rows[:5])["warm_latency_gate"] is None
    assert parallel.statistics([]) == {"pairs": 0}
