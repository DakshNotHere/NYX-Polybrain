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
