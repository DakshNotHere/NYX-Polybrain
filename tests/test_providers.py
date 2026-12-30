"""Synthetic in-process Ollama transport. No quality measurements."""

import asyncio
import json

import httpx
import pytest

from nyx.provider_hardware import GIB, recommend
from nyx.providers import Provider, ProviderError, estimate
from nyx.routing import Capability, PressureGate, choose

HOST = "http://127.0.0.1:11434"
A, B = "tiny:1b", "worker:4b"
PROMPT = [{"role": "user", "content": "synthetic"}]


class NoProgress(httpx.AsyncByteStream):
    async def __aiter__(self):
        yield (
            json.dumps(
                {"model": A, "message": {"content": "A"}, "done": False}
            ).encode()
            + b"\n"
        )
        await asyncio.sleep(60)


class Fixture:
    def __init__(self):
        self.tags = {A: "a" * 64, B: "b" * 64}
        self.version = "simulated"
        self.cloud = False
        self.prompts = []
        self.mode: int | str = "ok"
        self.structured = {"pens": 6, "confirmed": False}

    def adapter(self, **kw):
        kw.setdefault("dynamic", False)
        return Provider(HOST, [A, B], transport=httpx.MockTransport(self), **kw)

    async def __call__(self, req):
        assert req.url.host == "127.0.0.1"
        path = req.url.path
        if path == "/api/tags":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {"name": name, "digest": digest, "size": 40}
                        for name, digest in self.tags.items()
                    ]
                },
            )
        if path == "/api/version":
            return httpx.Response(200, json={"version": self.version})
        if path == "/api/ps":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {"name": m, "size": 40, "size_vram": 20, "context_length": 4096}
                        for m in self.tags
                    ]
                },
            )
        body = json.loads(req.content)
        name = body["model"]
        if path == "/api/show":
            return httpx.Response(
                200,
                json={
                    "remote_host": "external" if self.cloud else "",
                    "model_info": {
                        "general.file_type": 4,
                        "general.architecture": "tiny",
                        "tiny.context_length": 8192,
                    },
                    "capabilities": ["completion"],
                },
            )
        assert path == "/api/chat"
        self.prompts.append(body)
        assert body["stream"]
        if isinstance(self.mode, int):
            return httpx.Response(
                self.mode,
                headers={"location": "https://outside.invalid/"},
                json={"error": "PRIVATE"},
            )
        if self.mode == "stall":
            return httpx.Response(200, stream=NoProgress())
        if self.mode == "broken":
            return httpx.Response(200, content=b"not JSON")
        text = json.dumps(self.structured) if "format" in body else "Aurora"
        stream = [
            {
                "model": name,
                "message": {"content": text[:1], "thinking": "PRIVATE"},
                "done": False,
            },
            {"model": name, "message": {"content": text[1:]}, "done": False},
            {
                "model": name,
                "message": {"content": ""},
                "done": True,
                "done_reason": "length" if self.mode == "long" else "stop",
                "eval_count": 3,
                "prompt_eval_count": 11,
                "eval_duration": 100_000_000,
                "load_duration": 1_000_000,
            },
        ]
        if self.mode == "eof":
            stream.pop()
        elif self.mode == "missing":
            del stream[-1]["eval_count"]
        elif self.mode == "oversized":
            stream[-1]["prompt_eval_count"] = 99999
        return httpx.Response(200, content="\n".join(json.dumps(s) for s in stream))


async def test_calibrate_and_stream():
    api = Fixture()
    p = api.adapter(serial=True)
    with pytest.raises(ProviderError, match="uncalibrated"):
        p.route("conversation")
    report = await p.calibrate()
    assert report["errors"] == {}
    for entry in report["models"].values():
        assert entry["vram_bytes"] == 20 and entry["model_bytes"] == 40
        assert entry["tokens_per_second"] == 30
        assert entry["probes"]["cancellation"] == "stream_closed_serial_barrier_passed"
    p = api.adapter(serial=True)
    p.load(json.loads(json.dumps(report)))
    assert await p.verify()
    assert p.route("conversation") == A
    assert p.route("research") == B
    assert p.route("evaluation", fixed=A) == A
    chunks = []

    async def capture(s):
        chunks.append(s)

    result = await p.generate(A, PROMPT, on_delta=capture)
    assert "".join(chunks) == result.text == "Aurora"
    assert result.first_seconds <= result.total_seconds and result.load_seconds == 0.001
    assert (result.input_tokens, result.output_tokens) == (11, 3)
    chunks.clear()
    result = await p.generate(B, PROMPT, schema={"type": "object"}, on_delta=capture)
    assert not chunks and json.loads(result.text) == api.structured
    assert "PRIVATE" not in json.dumps(report)


async def test_discovery_no_pull():
    api = Fixture()
    api.tags = {A: "a" * 64, "remote:cloud": "e" * 64}
    p = api.adapter()
    assert await p.discover() == [A]
    assert (await p.calibrate())["errors"] == {B: "unavailable"}
    assert p.route("research") == A


@pytest.mark.parametrize(
    "setting", ["cloud", "version", "digest", "serial", "deadline", "context"]
)
async def test_fingerprint(setting):
    api = Fixture()
    report = await api.adapter().calibrate()
    api.prompts.clear()
    if setting == "cloud":
        api.cloud = True
    if setting == "version":
        api.version = "new"
    if setting == "digest":
        api.tags[A] = "e" * 64
    kw = {"serial": True, "deadline": 67, "context": 8192}
    p = api.adapter(**({setting: kw[setting]} if setting in kw else {}))
    with pytest.raises(ProviderError, match="uncalibrated|unsupported"):
        p.load(report)
        await p.generate(A, PROMPT)
    assert not api.prompts


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://api.example",
        "http://127.0.0.1.evil/",
        "http://user@localhost:1234",
        "http://127.0.0.1:80/?x=3",
        "http://[::2]:80",
        "http://0.0.0.0:11434",
        "http://localhost:0",
    ],
)
def test_loopback(endpoint):
    with pytest.raises(ValueError):
        Provider(endpoint, [A])


@pytest.mark.parametrize(
    "model", ["x:cloud", "x:2b-cloud", "../x", "abc.def?key=3", "//x"]
)
def test_model_ids(model):
    with pytest.raises(ValueError):
        Provider(HOST, [model])


@pytest.mark.parametrize(
    "mode,code,retryable,draining",
    [
        (503, "overloaded", True, False),
        (500, "unavailable", True, False),
        (302, "denied", False, False),
        (400, "unsupported", False, False),
        ("stall", "stall", True, True),
        ("broken", "invalid", False, True),
        ("long", "output_limit", False, False),
        ("eof", "invalid", False, True),
        ("missing", "invalid", False, False),
        ("oversized", "context", False, False),
    ],
)
async def test_errors(mode, code, retryable, draining):
    api = Fixture()
    p = api.adapter(stall=0.05)
    await p.calibrate()
    api.mode = mode
    with pytest.raises(ProviderError) as caught:
        await p.generate(A, PROMPT)
    assert caught.value.code == code and caught.value.retryable == retryable
    assert "PRIVATE" not in str(caught.value)
    assert bool(p.quarantined) == draining
    if draining:
        assert not await p.drain()
        with pytest.raises(ProviderError, match="draining"):
            p.route("conversation")


async def test_cancel():
    api = Fixture()
    p = api.adapter(serial=True)
    await p.calibrate()
    first = asyncio.Event()

    async def pause(delta):
        first.set()
        await asyncio.Event().wait()

    task = asyncio.create_task(p.generate(A, PROMPT, on_delta=pause))
    await asyncio.wait_for(first.wait(), 2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert p.quarantined == A
    with pytest.raises(ProviderError, match="draining"):
        await p.generate(B, PROMPT)
    api.mode = 500
    assert not await p.drain()
    api.mode = "ok"
    assert await p.drain() and p.quarantined is None
    assert api.prompts[-1]["model"] == A
    assert p.route("conversation") == A


async def test_invalid_and_unsupported_requests():
    api = Fixture()
    api.structured = {"pens": 1}
    p = api.adapter()
    await p.calibrate()
    with pytest.raises(ProviderError, match="unsupported"):
        p.route("research")
    assert p.route("conversation") == A
    api.prompts.clear()
    cases: list[tuple[list, dict, str]] = [
        ([{"role": "user", "content": "x" * 4500}], {}, "context"),
        ([{"role": "user", "content": "x", "images": ["blob"]}], {}, "invalid"),
        (PROMPT, {"max_tokens": -2}, "context"),
        (PROMPT, {"simulated": "private"}, "denied"),
        (PROMPT, {"schema": {"type": "object"}}, "unsupported"),
    ]
    for messages, kwargs, reason in cases:
        with pytest.raises(ProviderError, match=reason):
            await p.generate(A, messages, **kwargs)
    assert not api.prompts


async def test_offline_demo():
    def fail(_):
        pytest.fail("network attempted")

    p = Provider(HOST, [], demo=True, transport=httpx.MockTransport(fail))
    report = await p.calibrate()
    assert report["demo"] and await p.verify()
    assert p.route("research") == "demo-worker"
    chunks = []

    async def capture(s):
        chunks.append(s)

    result = await p.generate(
        "demo-chat", PROMPT, on_delta=capture, simulated="a b c" * 5
    )
    assert result.simulated and "".join(chunks) == result.text and len(chunks) > 1
    assert result.input_tokens == estimate(PROMPT)


def test_pressure_hysteresis():
    gate = PressureGate()
    assert gate.available(80, 0)
    assert not gate.available(85, 1)
    assert not gate.available(76, 20)
    assert not gate.available(74, 21)
    assert not gate.available(74, 30)
    assert gate.available(74, 31)
    assert not gate.available(None, 50)


@pytest.mark.parametrize("role", ["conversation", "evaluation", "planning"])
@pytest.mark.parametrize(
    "options,selected,reason",
    [
        ({"capacity": False}, None, "capacity"),
        ({"modality": "video"}, None, "modality"),
        ({"scope": "private"}, None, "scope"),
        ({"budget": 99}, None, "budget"),
        ({"fixed": "a"}, "a", "fixed_model"),
        ({"available_bytes": 60}, "a", "memory"),
        ({"max_cost": 0.2}, "a", "cost"),
        ({"max_first_seconds": 0.5}, "a", "latency"),
        ({"deadline": 1.5}, "a", "deadline"),
        ({"quality_floor": 0.95}, "b", "quality"),
        ({"quality_floor": 0.95, "max_first_seconds": 0.2}, None, "latency"),
        ({"structured": True}, "b", None),
        ({"streaming": True}, "b", None),
    ],
)
def test_router(role, options, selected, reason):
    def profile(seconds, speed, cost, size, quality):
        return Capability(
            digest="fixture",
            context=4096,
            structured=True,
            streaming=True,
            first_seconds=seconds,
            total_seconds=seconds + 2,
            tokens_per_second=speed,
            cost_per_1k=cost,
            model_bytes=size,
            quality={role: quality},
        )

    pool = {"a": profile(0.1, 100, 1, 50, 0.8), "b": profile(1, 10, 4, 80, 1)}
    result = choose(pool, role, 50, 50, **options)
    assert result["selected"] == selected
    if reason:
        assert any(reason in reasons for reasons in result["excluded"].values())
    assert choose(pool, role, 4090, 50)["selected"] is None


def host(gpu_free=12):
    return {
        "cores": 8,
        "ram": 32 * GIB,
        "available": 16 * GIB,
        "gpus": [
            {
                "name": "fixture",
                "free": gpu_free * GIB,
                "total": 16 * GIB,
                "driver": "demo",
            }
        ],
    }


def test_hardware_bounds():
    specs = {
        n: {"weights": 3 * GIB, "cache": 256 * 1024, "context": 8192} for n in (A, B)
    }
    assert recommend(host(16), [A, B], specs, 4096)["parallel"] == 2
    assert recommend(host(16), [A, B], specs, 4096, serial=True)["parallel"] == 1
    assert recommend(host(0), [A], specs, 4096)["num_gpu"][A] == 0
    specs[B]["weights"] = 11 * GIB
    settings = recommend(host(12), [A, B], specs, 4096)
    assert settings["parallel"] == 1 and settings["keep_alive"][B] == "0s"
    settings = recommend(host(0), [A, B], specs, 8192)
    assert settings["contexts"][B] < 8192
    specs[B]["weights"] = 64 * GIB
    assert recommend(host(), [A, B], specs, 4096)["blocked"][B] == "capacity"


async def test_adaptive_benchmark(monkeypatch):
    monkeypatch.setattr("nyx.providers.hardware", host)
    api = Fixture()
    p = api.adapter(dynamic=True, thinking=True)
    result = await p.benchmark(repeats=2)
    assert await p.verify()
    assert result["summary"][A]["completed"] == 2
    assert result["summary"][B]["p95_tokens_per_second"] == 30
    assert all(r["think"] is False for r in api.prompts)
    assert api.prompts[0]["keep_alive"] == "10m"
    await p.generate(B, PROMPT, role="evaluation")
    assert api.prompts[-1]["think"] is True
    monkeypatch.setattr("nyx.providers.hardware", lambda: {**host(), "gpus": []})
    assert not await p.verify()


async def test_serialized_report_preserves_dynamic_settings(monkeypatch):
    monkeypatch.setattr("nyx.providers.hardware", host)
    api = Fixture()
    p = api.adapter(dynamic=True)
    report = await p.calibrate()
    assert "overlap" in report["settings"]
    assert p.slots == 1
    copy = api.adapter(dynamic=True)
    copy.load(json.loads(json.dumps(report, sort_keys=True)))
    assert await copy.verify()
    assert copy.context_for(A) == report["settings"]["contexts"][A]
    report["settings"]["contexts"][A] = 12345
    with pytest.raises(ProviderError, match="uncalibrated"):
        copy.load(report)


async def test_stress_pass_unlocks_an_independent_lane(monkeypatch):
    monkeypatch.setattr("nyx.providers.hardware", host)

    async def successful(*args):
        return {"passed": True}

    api = Fixture()
    p = api.adapter(dynamic=True)
    monkeypatch.setattr(p, "_capacity_trial", successful)
    await p.calibrate()
    assert p.slots == 2
    started, release = asyncio.Event(), asyncio.Event()

    async def block(_):
        started.set()
        await release.wait()

    task = asyncio.create_task(p.generate(B, PROMPT, role="reasoning", on_delta=block))
    try:
        await asyncio.wait_for(started.wait(), 1)
        result = await asyncio.wait_for(p.generate(A, PROMPT), 1)
        assert result.text == "Aurora"
    finally:
        release.set()
        await task


async def test_unknown_memory_blocks_oversize_and_preserves_chat(monkeypatch):
    monkeypatch.setattr("nyx.providers.hardware", host)
    api = Fixture()
    p = api.adapter(dynamic=True)

    async def tags():
        p._sizes = {A: 3 * GIB, B: 60 * GIB}
        return api.tags

    monkeypatch.setattr(p, "_tags", tags)
    report = await p.calibrate()
    assert report["errors"][B] == "capacity"
    assert p.route("conversation") == A
    assert {packet["model"] for packet in api.prompts} == {A}
    with pytest.raises(ProviderError, match="unsupported"):
        p.route("planning", fixed=B)


@pytest.mark.live
async def test_local_live_chat_and_structured_generation(monkeypatch):
    import os

    name = os.environ.get("NYX_TEST_MODEL")
    if not name:
        pytest.skip("Set NYX_TEST_MODEL to an installed local model ID")
    provider = Provider(os.environ.get("NYX_TEST_ENDPOINT", HOST), [name])
    report = await provider.calibrate()
    assert not report["demo"] and not report["errors"]
    assert await provider.verify()
    seen = []

    async def capture(s):
        seen.append(s)

    result = await provider.generate(
        provider.route("conversation"), PROMPT, on_delta=capture
    )
    assert not result.simulated and result.text == "".join(seen)
    assert result.input_tokens and result.output_tokens
    result = await provider.generate(
        provider.route("reasoning"),
        [{"role": "user", "content": "Extract the count from 7 pens. Return JSON."}],
        role="reasoning",
        schema={
            "type": "object",
            "properties": {"count": {"type": "integer"}},
            "required": ["count"],
        },
    )
    assert json.loads(result.text) == {"count": 7}


async def test_turbo_trial_measures_only_capacity_exclusion(monkeypatch):
    monkeypatch.setattr("nyx.providers.hardware", host)
    large = "worker:35b-a3b"
    api = Fixture()
    api.tags[large] = "c" * 64
    p = Provider(HOST, [A, large], transport=httpx.MockTransport(api))
    suggest = p.suggest

    async def constrained():
        rec = await suggest()
        rec["settings"]["blocked"][large] = "capacity"
        return rec

    monkeypatch.setattr(p, "suggest", constrained)
    assert large not in (await p.calibrate())["models"]
    report = await p.calibrate(probe_turbo=True)
    assert report["models"][large]["structured"]
    assert report["settings"]["keep_alive"][large] == "10s"
    assert report["settings"]["parallel"] == 1
    assert await p.verify()
    assert any(msg["model"] == large for msg in api.prompts)
    api.cloud = True
    assert large not in (await p.calibrate(probe_turbo=True))["models"]


def test_dynamic_layer_budget_protects_speech_and_host_reserve():
    specs = {
        n: {"weights": 3 * GIB, "cache": 256 * 1024, "context": 8192, "blocks": 40}
        for n in (A, B)
    }
    specs[B]["weights"] = 8 * GIB
    low = recommend(host(10), [A, B], specs, 4096, serial=True)
    high = recommend(host(13), [A, B], specs, 4096, serial=True)
    assert low["num_gpu"][A] is None
    assert 0 < low["num_gpu"][B] < high["num_gpu"][B] < 40
    assert recommend(host(16), [A, B], specs, 4096, serial=True)["num_gpu"][B] is None
    tight = host(10)
    tight["available"] = 6 * GIB
    assert recommend(tight, [A, B], specs, 4096, serial=True)["num_gpu"][B] is None


async def test_memory_reclaim_skips_active_unverified_and_quarantined_runners(
    monkeypatch,
):
    api = Fixture()
    p = api.adapter(serial=True)
    await p.calibrate()
    p.pair = (A, B)
    calls = []
    digests = api.tags.copy()

    async def metadata(path, payload=None):
        if path == "/api/ps":
            return {
                "models": [
                    {"name": model, "digest": value} for model, value in digests.items()
                ]
            }
        assert (
            path == "/api/chat"
            and payload["keep_alive"] == 0
            and not payload["messages"]
        )
        calls.append(payload["model"])
        return {"done": True, "done_reason": "unload"}

    monkeypatch.setattr(p, "_metadata", metadata)
    async with p._slot:
        assert await p.shed_idle() == [B]
    digests[B] = "changed"
    assert await p.shed_idle() == [A]
    p._quarantine(B)
    assert await p.shed_idle() == []
    assert calls == [B, A]
