"""Crash and cancellation quarantine without a network service."""

import asyncio
import json
import os
import subprocess
import sys

import pytest
from test_providers import PROMPT, A, B, Fixture, host

from nyx.providers import ProviderError


def receipts(root):
    return list((root / "provider-quarantine").glob("*.json"))


async def broken(root, api, serial=True, model=B):
    p = api.adapter(serial=serial)
    report = await p.calibrate()
    p.bind_quarantine(root)
    api.mode = "eof"
    secret = "synthetic private question"
    with pytest.raises(ProviderError, match="invalid"):
        await p.generate(model, [{"role": "user", "content": secret}], role="reasoning")
    (receipt,) = receipts(root)
    record = json.loads(receipt.read_text("utf8"))
    assert set(record) == {"schema", "model", "endpoint", "serial", "digest"}
    assert record["model"] == model and record["digest"] == api.tags[model]
    assert secret not in receipt.read_text("utf8")
    api.mode = "ok"
    return report


async def test_barrier_survives_crash_and_failed_retries(tmp_path):
    api = Fixture()
    report = await broken(tmp_path, api)
    for error in (503, "eof", "long"):
        p = api.adapter(serial=True)
        p.bind_quarantine(tmp_path)
        p.load(report)
        assert p.quarantined == B
        with pytest.raises(ProviderError, match="draining"):
            await p.generate(A, PROMPT)
        api.mode = error
        assert not await p.drain()
        assert p.quarantined == B and len(receipts(tmp_path)) == 1
    p = api.adapter(serial=True)
    p.load(report)
    p.bind_quarantine(tmp_path)
    api.mode = "ok"
    assert await p.drain()
    assert api.prompts[-1]["model"] == B
    assert not p.quarantined and not receipts(tmp_path)
    assert (await p.generate(A, PROMPT)).text == "Aurora"
    assert not receipts(tmp_path)


async def test_nonserial_and_changed_authority_fail_closed(tmp_path):
    api = Fixture()
    report = await broken(tmp_path, api, serial=False)
    p = api.adapter()
    p.load(report)
    p.bind_quarantine(tmp_path)
    api.prompts.clear()
    assert p.quarantined == B and not await p.drain()
    with pytest.raises(ProviderError, match="draining"):
        p.route("conversation")
    with pytest.raises(ProviderError, match="quarantine_mismatch"):
        api.adapter(serial=True).bind_quarantine(tmp_path)
    other = api.adapter()
    other.endpoint = "http://127.0.0.1:11000"
    with pytest.raises(ProviderError, match="quarantine_mismatch"):
        other.bind_quarantine(tmp_path)
    assert not api.prompts and len(receipts(tmp_path)) == 1


async def test_new_model_cannot_drain_old_computation(tmp_path):
    api = Fixture()
    await broken(tmp_path, api)
    api.tags[B] = "c" * 64
    p = api.adapter(serial=True)
    await p.calibrate()
    p.bind_quarantine(tmp_path)
    api.prompts.clear()
    assert not await p.drain()
    assert not api.prompts and receipts(tmp_path)


async def test_independent_chat_keeps_prior_barrier_and_cancels_cleanly(
    tmp_path, monkeypatch
):
    class Paired(Fixture):
        def adapter(self, **kwargs):
            return super().adapter(dynamic=True, **kwargs)

    async def resident(_, name):
        return {"name": name, "size": 40, "size_vram": 40, "context_length": 4096}

    monkeypatch.setattr("nyx.providers.hardware", host)
    monkeypatch.setattr("nyx.providers.Provider._resident", resident)
    api = Paired()
    report = await broken(tmp_path, api)
    p = api.adapter(serial=True)
    p.load(report)
    p.bind_quarantine(tmp_path)
    assert p.separate_chat() and p.route("conversation") == A
    await p.generate(A, PROMPT)
    assert len(receipts(tmp_path)) == 1 and p.quarantined == B

    async def cancel(delta):
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await p.generate(A, PROMPT, on_delta=cancel)
    assert not p.separate_chat() and len(receipts(tmp_path)) == 2
    q = api.adapter(serial=True)
    q.load(report)
    q.bind_quarantine(tmp_path)
    assert not q.separate_chat()
    api.prompts.clear()
    assert await q.drain()
    assert sorted(m["model"] for m in api.prompts) == sorted((A, B))
    assert not receipts(tmp_path)


async def test_os_exit_during_real_dispatch(tmp_path):
    # Abrupt exit before the response finishes cannot run cancellation handlers.
    child = """
import asyncio,os,sys
from pathlib import Path
from test_providers import A, Fixture, PROMPT
async def main():
    p=Fixture().adapter(serial=True)
    await p.calibrate()
    p.bind_quarantine(Path(sys.argv[1]))
    async def kill(_):
        os._exit(73)
    await p.generate(A,PROMPT,on_delta=kill)
asyncio.run(main())
"""
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
    process = await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-c", child, str(tmp_path)],
        env=env,
        timeout=15,
        check=False,
    )
    assert process.returncode == 73
    p = Fixture().adapter(serial=True)
    await p.calibrate()
    p.bind_quarantine(tmp_path)
    assert p.quarantined == A and await p.drain()
    assert not receipts(tmp_path)


async def test_dispatch_requires_durable_storage(tmp_path, monkeypatch):
    api = Fixture()
    p = api.adapter()
    await p.calibrate()
    p.bind_quarantine(tmp_path)
    api.prompts.clear()

    def disk_full(_):
        raise OSError("disk full")

    monkeypatch.setattr("nyx.providers.os.fsync", disk_full)
    with pytest.raises(OSError):
        await p.generate(A, PROMPT)
    assert not api.prompts and not receipts(tmp_path)


async def test_rejected_request_does_not_block_restart(tmp_path):
    api = Fixture()
    p = api.adapter()
    await p.calibrate()
    p.bind_quarantine(tmp_path)
    api.mode = 503
    with pytest.raises(ProviderError, match="overloaded"):
        await p.generate(A, PROMPT)
    assert not receipts(tmp_path)


def test_demo_and_corrupt_receipts(tmp_path):
    api = Fixture()
    api.adapter(demo=True).bind_quarantine(tmp_path)
    home = tmp_path / "provider-quarantine"
    assert not home.exists()
    home.mkdir()
    (home / ("a" * 32 + ".tmp")).write_bytes(b"partial")
    api.adapter().bind_quarantine(tmp_path)
    (home / ("b" * 32 + ".json")).write_bytes(b"malformed")
    with pytest.raises(ProviderError, match="invalid"):
        api.adapter().bind_quarantine(tmp_path)


async def test_runtime_restores_quarantine_before_next_dispatch(tmp_path):
    from nyx.core import Settings
    from nyx.runtime import Runtime

    api = Fixture()
    report = await broken(tmp_path, api, serial=True)
    p = api.adapter(serial=True)
    p.load(report)
    api.prompts.clear()
    rt = Runtime(
        Settings(
            home=tmp_path, profile="live", models=[A, B], serial=True, background=False
        ),
        p,
    )
    try:
        assert rt.inspect("/status", {})["quarantine"] == B
        await rt.start()
        ticket = await rt.request(
            "POST", "/turns", {"text": "Hello", "request_id": "synthetic-reconnect"}
        )
        async with asyncio.timeout(5):
            while rt.s.get("turns", ticket["answer"])["status"] != "final":
                if rt.trace_error:
                    raise rt.trace_error
                await asyncio.sleep(0.01)
        # The recovery barrier must precede both the reasoning brief and the reply.
        assert [entry["model"] for entry in api.prompts] == [B, B, A]
        assert "format" not in api.prompts[0]
        assert "note" in api.prompts[1]["format"]["properties"]
        assert not receipts(tmp_path) and not rt.inspect("/status", {})["quarantine"]
    finally:
        await rt.close()


@pytest.mark.parametrize("other_fails", [False, True])
async def test_reclaim_borrowed_runner_does_not_wait_for_peer_or_erase_its_fence(
    tmp_path, monkeypatch, other_fails
):
    api = Fixture()
    report = await broken(tmp_path, api, model=A)
    p = api.adapter(serial=True)
    p.load(report)
    p.bind_quarantine(tmp_path)
    p.pair = (A, B)
    barrier = p._barrier

    async def complete(name):
        if other_fails:
            p._quarantine(B)
        await barrier(name)

    monkeypatch.setattr(p, "_barrier", complete)
    async with p._background_slot:
        assert await asyncio.wait_for(p.reclaim_speaker(), 2) is not other_fails
    assert p.quarantined == (B if other_fails else None)
    assert not p._pending_barriers
    assert not receipts(tmp_path)
