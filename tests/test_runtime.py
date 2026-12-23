import asyncio

import pytest

from nyx.core import Settings, uid
from nyx.runtime import Runtime


async def settle(rt):
    async with asyncio.timeout(6):
        while rt.active or rt.s.rows(
            "select 1 from tasks where status in ('running','queued','retry-wait')"
        ):
            if rt.loop_task.done():
                await rt.loop_task
            await asyncio.sleep(0.005)
    if rt.trace_error:
        raise rt.trace_error


async def say(rt, text):
    return await rt.request("POST", "/turns", {"text": text, "request_id": uid()})


@pytest.mark.parametrize("baseline", [False, True])
async def test_demo(tmp_path, baseline, monkeypatch):
    monkeypatch.setattr("nyx.runtime.resources", lambda: {"ram_percent": 50})
    root = tmp_path / "docs"
    root.mkdir()
    (root / "a.md").write_text(
        "Synthetic report. Previous battery power lasted six hours."
    )
    cfg = Settings(home=tmp_path / "demo", roots=[root], baseline=baseline)
    rt = Runtime(cfg)
    await rt.start()
    try:
        rt.mem.add("Battery power was better before the update", "statement", "fixture")
        await say(rt, "The battery keeps failing after the update.")
        await settle(rt)
        items = rt.inspect("/intentions", {})["items"]
        assert len(items) == 1 and items[0]["status"] == "completed"
        assert items[0]["steps"] == (3 if baseline else 5)
        assert len(rt.inspect("/reviews", {})["items"]) == int(not baseline)
        assert rt.inspect("/actions", {})["items"][0]["result"]["verified"]
        deliveries = rt.inspect("/deliveries", {})["items"]
        assert len(deliveries) == 1 and "six hours" in deliveries[0]["text"]
    finally:
        await rt.close()
    rt = Runtime(cfg)
    await rt.start()
    try:
        await say(rt, "Hi")
        await settle(rt)
        assert deliveries[0]["text"] in rt.inspect("/turns", {})["items"][-1]["text"]
        await say(rt, "Hi")
        await settle(rt)
        assert (
            deliveries[0]["text"] not in rt.inspect("/turns", {})["items"][-1]["text"]
        )
    finally:
        await rt.close()
