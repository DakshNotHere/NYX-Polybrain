"""Tests at the boundary between generative text, durable state and user control."""

import asyncio
import json

import pytest

from nyx.cognition import Proposal
from nyx.core import Settings, uid
from nyx.runtime import Runtime


@pytest.fixture
async def rt(tmp_path):
    instance = Runtime(Settings(home=tmp_path / "test", high=100))
    try:
        yield instance
    finally:
        await instance.close()


async def turn(rt, text):
    item = await rt.request(
        "POST", "/turns", {"session": "a", "text": text, "request_id": uid()}
    )
    async with asyncio.timeout(4):
        while rt.active or rt.s.rows(
            "select id from tasks where status in ('queued','running','retry-wait')"
        ):
            if rt.loop_task.done():
                await rt.loop_task
            await asyncio.sleep(0.005)
    return rt.s.get("turns", item["answer"])


@pytest.mark.parametrize(
    "chunks",
    [
        ["First ", "pass", "word:", " dangerous-content"],
        ["First s", "k-", "partial-data", "-dangerous-content"],
        ["First ", "api_", "key = ", "dangerous-content"],
    ],
)
async def test_no_secret_in_hud_or_replay(rt, chunks):
    snapshots = []

    async def fake(*args, on_delta, **kwargs):
        for part in chunks:
            await on_delta(part)
            snapshots.append(json.dumps(rt.inspect("/turns", {"session": "a"})))
            snapshots.append(json.dumps(rt.inspect("/events", {})))
        raise AssertionError("unfiltered credential")

    rt.provider.generate = fake
    await rt.start()
    result = await turn(rt, "Hello")
    assert result["status"] == "failed"
    assert isinstance(rt.trace_error, PermissionError)
    assert not any("dangerous-content" in s or "partial-data" in s for s in snapshots)
    assert "dangerous-content" not in json.dumps(rt.inspect("/events", {}))


async def test_short_question_not_displaced_and_ack_does_not_repeat(rt):
    await rt.start()
    await turn(rt, "Investigate battery longevity")
    assert rt.s.one("select status from deliveries")["status"] == "pending"
    assert "follow-up" not in (await turn(rt, "What is 2+2?"))["text"]
    assert rt.s.one("select status from deliveries")["status"] == "pending"
    assert "follow-up" in (await turn(rt, "Hello NYX!"))["text"]
    assert rt.s.one("select status from deliveries")["status"] == "surfaced"
    assert "follow-up" not in (await turn(rt, "Hi!"))["text"]


async def test_invented_quantities_cannot_be_published(rt, monkeypatch):
    async def invent(*args, **kwargs):
        return Proposal(
            comparison="500 trials showed an increase to 99 hours.",
            caution="Unverified.",
            recommendations=["Repeat the trial."],
            check="Review the result.",
            citations=[0],
            confidence="supported",
        )

    ref = rt.mem.add("One battery trial measured six hours.", "observation", "lab")
    k = rt.relay.create(
        "battery",
        "Study battery results",
        "Requested",
        [ref],
        "battery",
        "Report result",
        4,
    )
    for _ in range(3):
        await rt.dispatch(rt.s.claim())
    monkeypatch.setattr(rt.relay, "reason", invent)
    task = rt.s.claim()
    with pytest.raises(ValueError, match="ungrounded"):
        await rt.dispatch(task)
    assert rt.s.get("intentions", k)["steps"] == 3
    assert not rt.s.rows("select id from deliveries")
    assert not rt.s.rows("select id from findings where kind='proposal'")


async def test_purge_scoped_stale_and_queued(rt):
    async def send(session, text):
        return await rt.request(
            "POST", "/turns", {"request_id": uid(), "session": session, "text": text}
        )

    first = await send("remove", "Violet damselfly")
    kept = await send("keep", "Copper kestrel")
    ref = rt.s.get("turns", first["id"])["source"]
    active = rt.s.profile()
    data = {"session": "remove", "last_turn": first["answer"], "request_id": uid()}
    extra = await send("remove", "Jade frog")
    with pytest.raises(RuntimeError):
        await rt.request("POST", "/sessions/purge", data)
    assert rt.mem.valid(ref)
    data["last_turn"] = extra["answer"]
    for _ in range(2):
        assert await rt.request("POST", "/sessions/purge", data) == {"removed": 4}
    assert not rt.mem.valid(ref)
    assert not rt.mem.recall("damselfly", 10)
    assert not rt.inspect("/turns", {"session": "remove"})["items"]
    assert rt.s.profile() == active
    assert [r["session"] for r in rt.inspect("/sessions", {})["items"]] == ["keep"]
    await rt.start()
    async with asyncio.timeout(3):
        while rt.s.get("turns", kept["answer"])["status"] != "final":
            await asyncio.sleep(0.01)
    assert rt.mem.valid(rt.s.get("turns", kept["id"])["source"])


async def test_profile_rollback_and_turn_idempotence(rt):
    original = rt.inspect("/profiles", {})["items"][0]
    candidate = {**original["profile"], "core": "Speak in short sentences."}
    saved = await rt.request(
        "POST", "/profiles", {"request_id": uid(), "profile": candidate}
    )
    assert rt.s.profile() == original["profile"]
    for profile in (saved, original):
        await rt.request(
            "POST", "/profiles/" + profile["id"] + "/activate", {"request_id": uid()}
        )
        assert rt.s.profile() == (
            candidate if profile is saved else original["profile"]
        )
    request = {"session": "demo", "text": "Hi", "request_id": uid()}
    first = await rt.request("POST", "/turns", request)
    assert await rt.request("POST", "/turns", request) == first
    with pytest.raises(RuntimeError):
        await rt.request("POST", "/turns", {**request, "text": "Different"})
    assert len(rt.s.rows("select id from tasks")) == 1


async def test_temporary_tone_is_scoped_to_current_request(rt, monkeypatch):
    prompts = []
    original = rt.infer

    async def watch(t, role, messages, *args, **kwargs):
        prompts.append(messages[0]["content"])
        return await original(t, role, messages, *args, **kwargs)

    monkeypatch.setattr(rt, "infer", watch)
    profile = rt.s.profile()
    await rt.start()
    await rt.request(
        "POST",
        "/turns",
        {"session": "tone", "text": "Hi", "tone": "formal", "request_id": uid()},
    )
    await turn(rt, "Hello")
    assert "Temporary tone for this session only: formal" in prompts[0]
    assert "Temporary tone" not in prompts[-1]
    assert rt.s.profile() == profile


def test_only_explicit_configured_chat_models():
    from nyx.providers import ProviderError
    from nyx.runtime import requested_chat_model

    models = ["qwen3.5:4b", "qwen3:14b"]
    assert requested_chat_model("Use 14B. Solve this.", models) == models[1]
    assert requested_chat_model("Are you using 14B?", models) is None
    assert requested_chat_model("Don't try using 14B", models) is None
    with pytest.raises(ProviderError):
        requested_chat_model("Use 14B", models[:1])


async def test_explicit_chat_model_survives_retry_only_for_this_turn(tmp_path):
    from nyx.providers import ProviderError

    models = ["qwen3.5:4b", "qwen3:14b"]
    instance = Runtime(Settings(home=tmp_path / "test", high=100, models=models))
    calls = []
    original = instance.provider.generate

    async def generate(model, messages, **kw):
        if kw["role"] == "conversation":
            calls.append(model)
            if len(calls) == 1:
                raise ProviderError("output_limit")
        return await original(model, messages, **kw)

    instance.provider.generate = generate
    try:
        await instance.start()
        result = await turn(instance, "attempt somet hing using 14b")
        assert result["status"] == "final"
        await turn(instance, "Hello")
        assert calls == [models[1], models[1], models[0]]
    finally:
        await instance.close()


@pytest.mark.parametrize("recover", [True, False])
async def test_length_repair(rt, recover):
    from nyx.providers import ProviderError

    attempts = []
    original = rt.provider.generate

    async def limited(model, messages, **kw):
        attempts.append(kw["max_tokens"])
        if not recover or len(attempts) == 1:
            await kw["on_delta"]("partial")
            raise ProviderError("output_limit")
        return await original(model, messages, **kw)

    rt.provider.generate = limited
    await rt.start()
    result = await turn(rt, "Hi")
    assert len(attempts) == 2 and 768 < attempts[0] < attempts[1] <= 3072
    assert result["status"] == ("final" if recover else "interrupted")
    if recover:
        assert "partial" not in result["text"]
    else:
        assert result["text"] == "partial"

        async def resume(model, messages, **kw):
            assert messages[-2] == {"role": "assistant", "content": "partial"}
            assert messages[-1]["content"] == "Continue"
            return await original(model, messages, **kw)

        rt.provider.generate = resume
        assert (await turn(rt, "Continue"))["status"] == "final"
    assert rt.s.rows("select * from runs where error='output_limit'")


@pytest.mark.parametrize(
    "text",
    [
        "Keep it short.",
        "Can you try that again?",
        "Write a story about a lost key.",
        "I used to live in Paris.",
    ],
)
def test_requests_and_small_talk_are_not_complaints(text):
    from nyx.cognition import feedback_report

    assert not feedback_report(text)


@pytest.mark.parametrize(
    "draft",
    [
        "The recent update is known for slow navigation.",
        "Try running a command in a terminal.",
        "I’ll change the navigation today.",
    ],
)
async def test_no_unrequested_operations_in_feedback(rt, draft):
    original = rt.provider.generate

    async def generate(*args, **kwargs):
        if kwargs["role"] == "conversation":
            assert kwargs["on_delta"] is None
            kwargs["simulated"] = draft
        return await original(*args, **kwargs)

    rt.provider.generate = generate
    await rt.start()
    reply = await turn(rt, "The slow navigation is getting worse.")
    assert reply["status"] == "final" and draft not in reply["text"]
    assert rt.s.rows("select 1 from events where type='selection'")
