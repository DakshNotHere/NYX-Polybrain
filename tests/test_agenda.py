"""Inquiry decisions, provenance, dormancy and revision across restarts."""

import asyncio
import json

import pytest

from nyx import agenda, personality
from nyx.core import Settings, uid
from nyx.runtime import Runtime
from nyx.store import Limit


def config(tmp_path, **options):
    root = tmp_path / "records"
    root.mkdir(exist_ok=True)
    (root / "lab.md").write_text("Orion battery sampling interval was ten minutes.")
    return Settings(
        home=tmp_path / "state",
        roots=[root],
        coordination="reviewed",
        models=["a", "b"],
        **options,
    )


async def seed(rt):
    rt.refresh()
    s = rt.s
    ticket = await rt.request(
        "POST",
        "/turns",
        {
            "text": "The Orion battery sampling interval is disputed.",
            "request_id": uid(),
        },
    )
    t = s.claim()
    with s.tx():
        s.q(
            "update turns set status='final',text='Check the records.' where id=?",
            (ticket["answer"],),
        )
        s.finish(t, "reply", [])
        key = s.enqueue(
            "discover",
            {
                "session": "main",
                "turn": ticket["id"],
                "answer": ticket["answer"],
                "personality": personality.active(s),
            },
        )
    return key, ticket


def propose(**kwargs):
    data = {
        "kind": "uncertainty",
        "question": "What was the Orion sampling interval?",
        "query": "Orion sampling interval",
        "reason": "Check conflicting measurements",
        "value": 5,
        "cost": 1,
    }
    return agenda.Opportunity(**(data | kwargs))


def move(**kwargs):
    return agenda.Move(
        **(
            {
                "action": "test",
                "query": "",
                "missing": "",
                "claim": "Orion battery sampling interval was ten minutes.",
                "support": [0],
            }
            | kwargs
        )
    )


def review(**kwargs):
    return agenda.Review(
        **(
            {
                "decision": "retain",
                "reason": "Matches the record.",
                "query": "",
                "notify": False,
            }
            | kwargs
        )
    )


def script(rt, *responses):
    pending = list(responses)
    history = []

    async def infer(t, role, msgs, simulated, schema, **kw):
        history.append((role, json.loads(msgs[1]["content"])))
        result = pending.pop(0)
        assert isinstance(result, schema)
        return result

    rt.infer = infer
    return history


async def next_job(rt):
    t = rt.s.claim()
    assert t
    await rt.dispatch(t)
    return t


@pytest.mark.parametrize("wake", ["file", "statement"])
async def test_restart_review_and_revision(tmp_path, wake):
    cfg = config(tmp_path)
    rt = Runtime(cfg)
    try:
        _, ticket = await seed(rt)
        script(rt, propose(), move())
        await next_job(rt)
        key = (await next_job(rt))["intention"]
        assert json.loads(rt.s.get("intentions", key)["state"])["next"] == "evaluation"
    finally:
        await rt.close()
    rt = Runtime(cfg)
    try:
        history = script(
            rt,
            review(),
            move(claim="Orion sampling interval corrected to two minutes."),
            review(decision="conflict", notify=True),
        )
        await next_job(rt)
        old = json.loads(rt.s.get("intentions", key)["state"])["memory"]
        assert rt.mem.read(old)["refs"]
        assert rt.s.claim() is None
        rt.relay.reactivate()
        assert rt.s.claim() is None
        correction = "Orion sampling interval corrected to two minutes."
        if wake == "file":
            (cfg.roots[0] / "update.md").write_text(correction)
            rt.mem.index()
        else:
            rt.mem.add(correction, "statement")
        rt.relay.reactivate()
        new = (await next_job(rt))["intention"]
        assert history[1][1]["prior"]["claim"].endswith("ten minutes.")
        await next_job(rt)
        assert not rt.mem.valid(old)
        assert rt.s.get("intentions", new)["previous"] == key
        assert rt.s.one("select status from deliveries")["status"] == "pending"
        current = json.loads(rt.s.get("intentions", new)["state"])["memory"]
        assert rt.mem.read(current)["confidence"] == "conflicting"
        rt.relay.reactivate()
        assert rt.s.claim() is None
        await rt.request(
            "POST",
            "/sessions/purge",
            {"request_id": uid(), "session": "main", "last_turn": ticket["answer"]},
        )
        assert not rt.mem.valid(current)
        assert not rt.s.rows("select id from deliveries")
    finally:
        await rt.close()


@pytest.mark.parametrize(
    "proposal",
    [propose(value=0), propose(kind="none"), propose(query="unrelated topic")],
)
async def test_no_worthwhile_question(tmp_path, proposal):
    rt = Runtime(config(tmp_path))
    try:
        await seed(rt)
        script(rt, proposal)
        await next_job(rt)
        assert not rt.s.rows("select id from intentions")
        assert not rt.s.claim()
    finally:
        await rt.close()


@pytest.mark.parametrize(
    "decision,reason",
    [
        (move(action="search", query="Orion sampling interval"), "repeated query"),
        (
            move(action="search", query="Orion battery measurements disputed"),
            "no new evidence",
        ),
        (move(support=[123]), "unsupported candidate"),
        (move(claim="Orion lasted 530 hours."), "unsupported candidate"),
        (move(action="sleep"), "waiting for evidence"),
    ],
)
async def test_stagnation_is_terminal_until_evidence_changes(
    tmp_path, decision, reason
):
    rt = Runtime(config(tmp_path))
    try:
        await seed(rt)
        history = script(rt, propose(), decision)
        await next_job(rt)
        await next_job(rt)
        if reason == "no new evidence":
            await next_job(rt)
        assert len(history) == 2
        assert not rt.s.claim()
        assert (
            json.loads(rt.s.one("select state from intentions")["state"])["stop"]
            == reason
        )
        assert not rt.s.rows("select id from mem_records where kind='summary'")
    finally:
        await rt.close()


async def test_source_withdrawal_during_evaluation_cannot_publish(tmp_path):
    rt = Runtime(config(tmp_path))
    try:
        await seed(rt)
        script(rt, propose(), move())
        await next_job(rt)
        await next_job(rt)

        async def withdraw(*args, **kwargs):
            (rt.cfg.roots[0] / "lab.md").unlink()
            return review()

        rt.infer = withdraw
        with pytest.raises(Limit, match="source withdrawn"):
            await next_job(rt)
        assert not rt.s.rows("select id from mem_records where kind='summary'")
        assert not rt.s.rows("select id from deliveries")
    finally:
        await rt.close()


async def test_capacity_and_daily_budget_hold_exact_work(tmp_path):
    rt = Runtime(config(tmp_path, max_active=1))
    try:
        key, ticket = await seed(rt)
        s = rt.s
        with s.tx():
            other = rt.relay.create(
                "other",
                "different question",
                "owner request",
                [s.get("turns", ticket["id"])["source"]],
                "other",
                "done",
                1,
            )
        assert s.claim()["intention"] == other
        assert s.get("tasks", key)["attempts"] == 0
        await rt.request(
            "POST",
            "/intentions/" + other + "/cancel",
            {
                "request_id": uid(),
                "revision": s.get("intentions", other)["revision"],
                "action": "cancel",
            },
        )
        task = s.claim()
        assert task["id"] == key
        rt.fail(task, Limit("daily allowance"))
        held = s.get("tasks", key)
        assert held["status"] == "retry-wait" and held["due"] > s.now()
        assert not s.claim()
    finally:
        await rt.close()


async def test_pause_restart_and_duplicate_event(tmp_path):
    cfg = config(tmp_path)
    rt = Runtime(cfg)
    try:
        await seed(rt)
        s = rt.s
        script(rt, propose(), move())
        discovery = await next_job(rt)
        key = (await next_job(rt))["intention"]
        with s.tx():
            s.enqueue("discover", json.loads(discovery["payload"]), priority=99)
        script(rt, propose())
        await next_job(rt)
        assert len(s.rows("select id from intentions")) == 1
        await rt.request(
            "POST",
            "/intentions/" + key + "/pause",
            {
                "request_id": uid(),
                "revision": s.get("intentions", key)["revision"],
                "action": "pause",
            },
        )
        assert not s.claim()
    finally:
        await rt.close()
    rt = Runtime(cfg)
    try:
        s = rt.s
        assert s.get("intentions", key)["status"] == "paused"
        assert not s.claim()
        await rt.request(
            "POST",
            "/intentions/" + key + "/resume",
            {
                "request_id": uid(),
                "revision": s.get("intentions", key)["revision"],
                "action": "resume",
            },
        )
        history = script(rt, review())
        await next_job(rt)
        assert [role for role, _ in history] == ["evaluation"]
    finally:
        await rt.close()


async def test_dormant_scheduler_wakes_for_new_evidence_only(tmp_path, monkeypatch):
    monkeypatch.setattr("nyx.runtime.resources", lambda: {"ram_percent": 40})
    cfg = config(tmp_path)
    rt = Runtime(cfg)
    try:
        await seed(rt)
        history = script(
            rt,
            propose(),
            move(),
            review(),
            move(claim="Orion battery interval was changed to five minutes."),
            review(),
        )
        for _ in range(3):
            await next_job(rt)
        # Mark the exchange's normal chat review complete before idle catch-up.
        with rt.s.tx():
            completed = rt.s.enqueue(
                "ponder",
                json.loads(
                    rt.s.one("select payload from tasks where kind='chat'")["payload"]
                ),
            )
            rt.s.q("update tasks set status='completed' where id=?", (completed,))
        await rt.start()
        await asyncio.sleep(0.1)
        assert len(history) == 3
        (cfg.roots[0] / "new.md").write_text(
            "Orion battery interval was changed to five minutes."
        )
        async with asyncio.timeout(6):
            while len(history) < 5:
                await asyncio.sleep(0.02)
        assert rt.s.one("select count(*) n from intentions")["n"] == 2
        assert [role for role, _ in history[3:]] == ["reasoning", "evaluation"]
        rt.refresh()
        await asyncio.sleep(0.05)
        assert len(history) == 5
    finally:
        await rt.close()
