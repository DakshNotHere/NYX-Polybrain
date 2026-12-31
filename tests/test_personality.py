"""Personality invariants on real temporary stores, HTTP and simulated role calls."""

import asyncio
import json
from collections import Counter
from copy import deepcopy

import httpx
import pytest

from nyx import personality as p
from nyx.api import create_app
from nyx.core import Profile, Settings, uid
from nyx.runtime import Runtime
from nyx.traits import AXES, DOMAINS


@pytest.fixture
async def rt(tmp_path):
    runtime = Runtime(Settings(home=tmp_path, high=100, context=6144))
    try:
        yield runtime
    finally:
        await runtime.close()


def change(rt, action, key=None, **args):
    key = key or p.active(rt.s)
    rev, _ = p.load(rt.s, key)
    return rt.change(
        "/personalities",
        {"action": action, "request_id": uid(), "id": key, "revision": rev, **args},
    )[0]["id"]


def develop(s, effects, n=1, reliability=0.9, source="dialogue"):
    for _ in range(n):
        key = p.active(s)
        with s.tx():
            p.learn(s, key, p.load(s, key)[0], effects, reliability, source)


def test_every_axis_changes_behavior():
    assert len(AXES) == 256 and len(DOMAINS) == 16
    assert set(Counter(a.domain for a in AXES.values()).values()) == {16}
    assert len({(a.low, a.high) for a in AXES.values()}) == 256
    b = p.blank(Profile())
    for v in b.state.values.values():
        v.current = 0
    for k, a in AXES.items():
        assert a.peer != k and AXES[a.peer].peer == k
        for value, cue in ((-100, a.low), (100, a.high)):
            b.state.values[k].current = value
            assert cue in p.project(b, "conversation")
        b.state.values[k].current = 0


def test_legacy_and_self_model():
    b = p.blank(
        Profile(
            core="[BEHAVIOURAL_PROFILE]\nCuriosity: +178 | Variability: 8\nAnalytical drive: -21 | Variability: 99\n[/BEHAVIOURAL_PROFILE]"
        )
    )
    assert b.state.values["curiosity"].current == 100
    assert b.state.values["analysis"].current == -21
    assert b.state.values["analysis"].variability == 99
    for role in ["reflection", "planning", "evaluation", "reasoning"]:
        assert 0 < len(p.project(b, role)) < 190
    for profile in (b, p.blank(Profile(core=p.OLD))):
        prompt, *_ = p.voice(profile, "Do you wish to be someone?")
        assert "interchangeable models" in prompt
        for word in (
            "BEHAVIOURAL_PROFILE",
            "provenance",
            "project companion",
            "recovered historical",
        ):
            assert word not in prompt
    assert not p.signals("I agree.")[0]
    assert not p.signals("Don't give me a shorter reply.")[0]


async def test_independent_state_reinforcement_and_recovery(rt):
    s = rt.s
    key = p.active(s)
    duplicate = change(rt, "duplicate")
    first = p.inspect(s)
    effects = {"brevity": 95, "density": 75, "continuity": 95}
    develop(s, effects)
    b = p.load(s, key)[1]
    v = b.state.values["brevity"]
    assert v.mood and v.current == b.template.traits["brevity"].baseline
    develop(s, effects, 8)
    saved = p.inspect(s)
    v = saved["body"]["state"]["values"]["brevity"]
    assert v["current"] - 28 > 10
    assert v["coupling"] != 15 and v["variability"] != 54
    assert saved["body"]["state"]["values"]["continuity"]["current"] - 57 < 5
    change(rt, "snapshot")
    change(rt, "baseline")
    assert p.inspect(s)["body"] == first["body"]
    change(rt, "restore", version=saved["revision"])
    assert p.inspect(s)["body"] == saved["body"]
    change(rt, "activate", duplicate)
    assert p.inspect(s)["body"]["state"] == first["body"]["state"]
    develop(s, effects, 8, 0.12)
    assert p.load(s, duplicate)[1].state.values["brevity"].current < v["current"]
    change(rt, "activate", key)
    assert p.inspect(s)["body"] == saved["body"]
    await rt.close()
    other = Runtime(
        rt.cfg.model_copy(update={"models": ["different-chat", "different-worker"]})
    )
    try:
        assert p.inspect(other.s)["body"] == saved["body"]
    finally:
        await other.close()


async def test_mode_lock_and_stale_edit(rt):
    key = p.active(rt.s)
    for mode in ["off", "manual"]:
        change(rt, "edit", mode=mode)
        rev, b = p.load(rt.s, key)
        assert bool(p.project(b, "conversation")) == (mode == "manual")
        develop(rt.s, {"brevity": 80}, 5)
        assert p.load(rt.s, key) == (rev, b)
    cfg = b.template.traits["brevity"].model_dump()
    change(
        rt,
        "edit",
        mode="auto",
        trait="brevity",
        config={**cfg, "lock": True},
        value={"current": -90},
    )
    with pytest.raises(RuntimeError):
        rt.change(
            "/personalities", {"request_id": uid(), "action": "baseline", "revision": 0}
        )
    develop(rt.s, {"brevity": 80}, 6)
    assert p.load(rt.s, key)[1].state.values["brevity"].current == -90
    with rt.s.tx():
        p.learn(rt.s, key, rev, {"curiosity": 85}, 1, "review")
    assert not p.load(rt.s, key)[1].state.values["curiosity"].trace


async def test_snapshots_import_and_rejection(rt):
    develop(rt.s, {"empathy": 90}, 6)
    view = p.inspect(rt.s)
    doc = view["body"]
    template = {k: v for k, v in doc.items() if k != "state"}
    fresh = change(rt, "import", document=template)
    assert p.load(rt.s, fresh)[1].state.steps == 0
    development = {
        "version": 1,
        "template_hash": view["template_hash"],
        "state": doc["state"],
    }
    change(rt, "recover", fresh, document=development)
    assert p.inspect(rt.s, fresh)["body"] == doc
    clone = change(rt, "import", document=doc)
    change(rt, "baseline", clone)
    assert p.inspect(rt.s)["body"] == doc
    alt = change(rt, "create", preset="Explorer")
    with pytest.raises(ValueError):
        change(rt, "recover", alt, document=development)
    for invalid in ("extra", "missing", "bad", "version"):
        bad = deepcopy(doc)
        if invalid == "extra":
            bad["template"]["traits"]["invented"] = bad["template"]["traits"]["humor"]
        elif invalid == "missing":
            del bad["state"]["values"]["humor"]
        elif invalid == "bad":
            bad["state"]["values"]["humor"]["current"] = 101
        else:
            bad["version"] = 2
        with pytest.raises(ValueError):
            change(rt, "import", document=bad)
    assert len(p.inspect(rt.s)["profiles"]) == 4


async def test_switch_queued_work_keeps_its_owner(rt):
    owner = p.active(rt.s)
    alt = change(rt, "create", preset="Examiner")
    submitted = await rt.request(
        "POST",
        "/turns",
        {"request_id": uid(), "text": "Please keep it concise. Who are you?"},
    )
    change(rt, "activate", alt)
    await rt.start()
    async with asyncio.timeout(4):
        while rt.active or rt.s.rows(
            "select 1 from tasks where status in ('running','queued','retry-wait')"
        ):
            await asyncio.sleep(0.005)
    assert rt.s.get("turns", submitted["answer"])["status"] == "final"
    assert p.load(rt.s, owner)[1].state.values["brevity"].trace > 0
    assert p.load(rt.s, alt)[0] == 0


async def test_mood_decays_and_drift_can_cross_zero(rt):
    s = rt.s
    key = p.active(s)
    develop(s, {"brevity": -100}, 20)
    _, b = p.load(s, key)
    v = b.state.values["brevity"]
    assert v.current < 0 and v.mood < 0
    assert AXES["brevity"].low in p.self_description(b)
    develop(s, {}, 16)
    _, later = p.load(s, key)
    assert later.state.values["brevity"].mood == 0
    assert later.state.values["brevity"].current == v.current
    assert later.template == b.template


async def test_cross_role_context_and_owner_switch(rt):
    s = rt.s
    key = p.active(s)
    other = change(rt, "create", preset="Explorer")
    original = rt.provider.generate
    observed = {}

    async def watch(model, messages, **kw):
        role = kw["role"]
        if role != "conversation":
            task = json.loads(messages[-1]["content"])["task"]
            observed[role] = task["lens"]
            assert len(task["lens"]) < 190
        return await original(model, messages, **kw)

    rt.provider.generate = watch
    rt.mem.add("The calibration checklist keeps failing.", "statement", "earlier")
    await rt.request(
        "POST",
        "/turns",
        {"request_id": uid(), "text": "The calibration checklist keeps failing again."},
    )
    change(rt, "activate", other)
    await rt.start()
    async with asyncio.timeout(5):
        while rt.active or s.rows(
            "select 1 from tasks where status in ('running','queued','retry-wait')"
        ):
            await asyncio.sleep(0.005)
    assert set(observed) == {"reflection", "reasoning", "evaluation", "planning"}
    assert len(set(observed.values())) >= 3
    assert all(
        json.loads(r["route"])["identity"]["id"] == key
        for r in s.rows("select route from runs")
    )
    assert p.load(s, other)[0] == 0
    assert {"reflection", "review", "research"} <= {
        c.source for c in p.load(s, key)[1].state.history
    }


async def test_v1_profile_upgrade_and_snapshot_validation(rt, tmp_path):
    import sqlite3
    from contextlib import closing

    from nyx.cli import UsageError, validate_snapshot

    key = p.active(rt.s)
    rt.s.q("drop table personality_versions")
    rt.s.q("drop table personalities")
    rt.s.q("update profiles set profile=?", (Profile(core=p.OLD).model_dump_json(),))
    await rt.close()
    with closing(sqlite3.connect(rt.cfg.db)) as db:
        validate_snapshot(db)
    upgraded = Runtime(rt.cfg)
    try:
        assert p.active(upgraded.s) == key
        b = p.load(upgraded.s, key)[1]
        assert b.profile.core == p.OLD and len(b.state.values) == 256
        assert "project companion" not in p.voice(b, "Who are you?")[0]
        snap = tmp_path / "upgrade.sqlite"
        upgraded.s.backup(snap)
        with closing(sqlite3.connect(snap)) as db:
            validate_snapshot(db)
            db.execute("delete from personality_versions")
            with pytest.raises(UsageError):
                validate_snapshot(db)
    finally:
        await upgraded.close()


async def test_owner_api(rt):
    origin = "http://127.0.0.1:8765"
    app = create_app(rt, "local")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url=origin,
        headers={"Origin": origin},
    ) as c:
        path = "/v1/personalities"
        assert (await c.get(path)).status_code == 401
        session = (await c.post("/v1/pair", json={"code": "local"})).json()
        c.headers.update(
            {
                "Authorization": "Bearer " + session["token"],
                "X-Nyx-CSRF": session["csrf"],
            }
        )
        view = (await c.get(path)).json()
        payload = {"request_id": uid(), "action": "import", "document": view["body"]}
        result = await c.post(path, json=payload)
        assert result.status_code == 200
        assert (await c.post(path, json=payload)).json() == result.json()
        read = (await c.get(path + "/" + result.json()["id"])).json()
        assert read["body"] == view["body"]
        assert len(json.dumps(payload)) < 131072
        assert (
            await c.post(
                path, json={"request_id": uid(), "action": "edit", "revision": 99}
            )
        ).status_code == 409


@pytest.mark.parametrize("sessions", [[], ["main"]])
async def test_personality_analysis(rt, monkeypatch, sessions):
    original = rt.provider.generate
    batches = []
    description = "Be brief and calm. " * 10 + "Question assumptions."

    async def score(model, messages, **kwargs):
        if kwargs["role"] == "reflection":
            fields = kwargs["schema"]["properties"]
            evidence = json.loads(messages[-1]["content"])
            if sessions:
                assert "Hello" in messages[-1]["content"]
                assert "Excluded" not in messages[-1]["content"]
            else:
                assert evidence["voice"] == description
                assert not evidence["recent_first"]
            batches.append(fields)
            kwargs["simulated"] = json.dumps(
                {k: 94 if k == "brevity" else 35 for k in fields}
            )
        return await original(model, messages, **kwargs)

    monkeypatch.setattr(rt.provider, "generate", score)
    await rt.start()

    async def settle():
        async with asyncio.timeout(5):
            while rt.active or rt.s.rows(
                "select 1 from tasks where status in ('running','queued','retry-wait')"
            ):
                await asyncio.sleep(0.01)

    for session, text in [("main", "Hello"), ("other", "Excluded")] if sessions else []:
        await rt.request(
            "POST", "/turns", {"request_id": uid(), "text": text, "session": session}
        )
        await settle()
    owner = change(rt, "create", preset="Explorer", core=description)
    rev, body = p.load(rt.s, owner)
    body.template.traits["directness"].lock = True
    locked = body.state.values["directness"].current
    with rt.s.tx():
        p.save(rt.s, owner, rev, body)
    await rt.request(
        "POST",
        "/analyze",
        {"request_id": uid(), "id": owner, "revision": rev + 1, "sessions": sessions},
    )
    await settle()
    job = rt.inspect("/analysis/" + owner, {})["job"]
    assert job["status"] == "completed", job
    assert len(batches) == 4
    assert p.active(rt.s) != owner
    assert p.load(rt.s, owner)[1].profile.core == description
    assert "brevity +94, variability 35" in p.inspect(rt.s, owner)["prompt"]
    assert p.load(rt.s, owner)[1].state.values["directness"].current == locked


async def test_turbo_routes(tmp_path):
    chat, worker, large = "qwen3.5:4b", "qwen3:14b", "qwen4:35b-a3b-q4_K_M"
    cfg = Settings(home=tmp_path, models=[chat, worker, large])
    rt = Runtime(cfg)
    try:
        assert rt.route("planning") == worker
        rt.change("/turbo", {"request_id": uid(), "enabled": True})
        assert rt.route("conversation") == chat
        assert rt.route("reflection") == worker
        for role in ("reasoning", "evaluation", "planning"):
            assert rt.route(role) == large
        del rt.provider._report.models[large]
        assert rt.route("planning") == worker
        assert rt.provider.last_route["turbo_requested"]
    finally:
        await rt.close()
    reopened = Runtime(cfg)
    try:
        assert reopened.turbo
    finally:
        await reopened.close()


async def test_collaborative_dialogue_and_withdrawal(tmp_path, monkeypatch):
    chat, worker, large = "qwen3.5:4b", "qwen3:14b", "qwen4:35b-a3b-q4_K_M"
    rt = Runtime(
        Settings(
            home=tmp_path,
            models=[chat, worker, large],
            context=6144,
            coordination="reviewed",
            high=100,
        )
    )
    original = rt.provider.generate
    calls = []

    async def capture(model, messages, **kwargs):
        calls.append((model, kwargs["role"], json.dumps(messages)))
        return await original(model, messages, **kwargs)

    monkeypatch.setattr(rt.provider, "generate", capture)

    async def turn(text):
        result = await rt.request(
            "POST", "/turns", {"request_id": uid(), "text": text, "session": "sample"}
        )
        async with asyncio.timeout(5):
            while rt.active or rt.s.rows(
                "select 1 from tasks where status in ('running','queued','retry-wait')"
            ):
                await asyncio.sleep(0.01)
        return result

    try:
        await rt.start()
        first = await turn("Hello")
        assert [role for _, role, _ in calls] == [
            "reasoning",
            "conversation",
            "research",
            "reflection",
            "evaluation",
            "planning",
        ]
        assert calls[0][0] == worker and calls[1][0] == chat
        answer = rt.inspect("/turns", {"session": "sample"})["items"][-1]
        assert answer["participants"] == {role: model for model, role, _ in calls}
        rt.refresh()
        assert len(rt.s.rows("select id from tasks where kind='ponder'")) == 1
        assert "Address the question directly." in calls[1][2]
        assert "Skip stock apologies" in calls[1][2]
        await rt.request("POST", "/turbo", {"request_id": uid(), "enabled": True})
        second = await turn("Hi")
        assert calls[6][0] == large and calls[7][0] == chat
        assert "A constraint was supplied." in calls[6][2]
        assert len(calls) == 11
        await rt.request(
            "POST",
            "/sessions/purge",
            {"request_id": uid(), "session": "sample", "last_turn": second["answer"]},
        )
        assert not rt.s.rows(
            "select id from tasks where kind='ponder' and payload!='{}'"
        )
        assert not rt.s.rows("select 1 from turns where id=?", first["id"])
    finally:
        await rt.close()


async def test_numeric_followup_asks_for_missing_detail(tmp_path, monkeypatch):
    rt = Runtime(
        Settings(
            home=tmp_path,
            models=["speaker:4b", "worker:14b"],
            coordination="reviewed",
            background=False,
            context=6144,
        )
    )
    original = rt.provider.generate

    async def generate(model, messages, **kwargs):
        if kwargs["role"] == "reasoning":
            kwargs["simulated"] = json.dumps({"note": "Distribute 12 units."})
        elif kwargs["role"] == "evaluation":
            kwargs["simulated"] = json.dumps(
                {"missing_information": "How many units are left?"}
            )
        else:
            kwargs["simulated"] = "Assuming 8 units remain."
        return await original(model, messages, **kwargs)

    monkeypatch.setattr(rt.provider, "generate", generate)
    try:
        await rt.start()
        for text in ["I have 12 units.", "How should I divide the rest?"]:
            ticket = await rt.request(
                "POST", "/turns", {"request_id": uid(), "text": text}
            )
            async with asyncio.timeout(5):
                while rt.s.get("turns", ticket["answer"])["status"] != "final":
                    await asyncio.sleep(0.01)
        assert rt.s.get("turns", ticket["answer"])["text"] == "How many units are left?"
        assert not rt.s.rows("select id from tasks where kind='ponder'")
    finally:
        await rt.close()


async def test_autonomous_philosophy_and_idle_review(tmp_path):
    from nyx import dialogue

    cfg = Settings(
        home=tmp_path,
        models=["voice:4b", "worker:14b", "large:35b"],
        coordination="reviewed",
        context=6144,
        high=100,
    )
    rt = Runtime(cfg)
    try:
        s = rt.s
        owner = p.active(s)
        rev, body = p.load(s, owner)
        body.template.traits["warmth"].lock = True
        with s.tx():
            p.save(s, owner, rev, body)
        ticket = await rt.request(
            "POST", "/turns", {"request_id": uid(), "text": "Is free will real?"}
        )
        task = s.claim()
        rt.active = task
        await rt.dispatch(task)
        rt.active = None
        assert [
            json.loads(x["data"])["enabled"]
            for x in s.rows(
                "select data from events where type='turbo_decision' order by id"
            )
        ] == [True, False]
        assert not rt.boosted and not rt.turbo
        assert [
            x["model"] for x in s.rows("select model from runs order by rowid")
        ] == ["worker:14b", "large:35b", "voice:4b"]
        changed = p.load(s, owner)[1]
        for k, v in body.state.values.items():
            if k == "warmth":
                assert changed.state.values[k] == v
            else:
                assert abs(changed.state.values[k].current - v.current) >= 1
        params = {
            "session": "main",
            "answer": ticket["answer"],
            "turn": ticket["id"],
            "personality": owner,
            "round": 0,
        }
        with s.tx():
            key = s.enqueue("revisit", params, priority=99)
        await dialogue.revisit(rt, s.claim())
        assert s.get("tasks", key)["due"] > s.now() + 60
        assert len(s.rows("select * from turns")) == 2
        rev2, second = p.load(s, owner)
        assert (
            second.state.values["challenge"].current
            == changed.state.values["challenge"].current + 2
        )
        assert second.state.history[-1].source == "reflection"
        s.q("update tasks set due=0 where id=?", (key,))
        await dialogue.revisit(rt, s.claim())
        assert p.load(s, owner)[0] == rev2
        await rt.request(
            "POST",
            "/turbo",
            {"request_id": uid(), "enabled": False, "automatic": False},
        )
        await rt.request(
            "POST", "/turns", {"request_id": uid(), "text": "What is consciousness?"}
        )
        assert s.get("tasks", key)["status"] == "completed"
        await rt.dispatch(s.claim())
        assert len(s.rows("select 1 from events where type='turbo_decision'")) == 2
    finally:
        await rt.close()
    rt = Runtime(cfg)
    try:
        assert not rt.auto_turbo
    finally:
        await rt.close()


async def test_unanswered_live_turn_schedules_once_across_restart(tmp_path):
    from nyx import dialogue

    cfg = Settings(home=tmp_path, profile="live", models=["speaker:4b", "worker:14b"])
    rt = Runtime(cfg)
    try:
        s = rt.s
        ticket = await rt.request(
            "POST", "/turns", {"request_id": uid(), "text": "What is identity?"}
        )
        task = s.claim()
        with s.tx():
            s.q(
                "update turns set status='final',text='A question of continuity.' where id=?",
                (ticket["answer"],),
            )
            s.finish(task, "reply", [])
        dialogue.review_latest(s)
        due = rt.inspect("/status", {})["idle_review"]
        assert 58 < due - s.now() <= 60
        assert rt.s.claim()["kind"] == "ponder"
    finally:
        await rt.close()
    rt = Runtime(cfg)
    try:
        dialogue.review_latest(rt.s)
        assert rt.inspect("/status", {})["idle_review"] == due
        assert len(rt.s.rows("select 1 from tasks where kind='revisit'")) == 1
        await rt.request(
            "POST",
            "/sessions/purge",
            {"session": "main", "last_turn": ticket["answer"], "request_id": uid()},
        )
        assert rt.inspect("/status", {})["idle_review"] is None
    finally:
        await rt.close()


@pytest.mark.parametrize(
    "text",
    [
        "do you not hold wishes or tendencies of its own",
        "what do you want",
        "if you are supposed to be cynical why apologize",
        "why do you always apologize?",
    ],
)
def test_self_inquiry(text):
    assert p.philosophical(text)
    assert not p.philosophical("What do you want me to upload?")


async def test_personal_followup(tmp_path):
    from nyx import dialogue

    rt = Runtime(
        Settings(home=tmp_path, profile="live", models=["qwen3.5:4b", "qwen3:14b"])
    )
    s = rt.s
    observed = []

    async def infer(t, role, messages, simulated, schema=None, **kw):
        observed.append(messages)
        if schema is dialogue.Revision:
            return schema(
                observation="A recurring apology could be measured across different voices.",
                trait="challenge",
                adjustment=0,
                revisit_minutes=2,
            )
        if schema:
            return schema.model_validate_json(simulated)
        return "I have no wishes."

    rt.infer = infer

    async def send(text):
        item = await rt.request("POST", "/turns", {"request_id": uid(), "text": text})
        await rt.dispatch(s.claim())
        return s.get("turns", item["answer"])

    try:
        answer = await send("do you not hold wishes or tendencies of its own")
        assert answer["status"] == "final"
        assert not s.rows("select id from tasks where kind='scan'")
        s.q("update tasks set due=0,priority=99 where kind='revisit'")
        await dialogue.revisit(rt, s.claim())
        assert "counterexample" in observed[-1][1]["content"]
        greeting = await send("hello")
        assert greeting["status"] == "final"
        assert "recurring apology" in greeting["text"]
        source = s.one(
            "select source from turns where role='user' order by rowid limit 1"
        )["source"]
        with s.tx():
            goal = rt.relay.create(
                "personal wishes",
                "personal wishes",
                "legacy",
                [source],
                "personal wishes",
                "check",
                9,
                owner=p.active(s),
            )
            s.q(
                "insert into deliveries values(?,?,?,?,'pending',?)",
                (uid(), goal, "## Provisional proposal", json.dumps([source]), s.now()),
            )
        again = await send("hi")
        assert again["status"] == "final"
        assert "recurring apology" not in again["text"]
        assert "proposal" not in again["text"]
        assert s.one("select status from deliveries")["status"] == "pending"
    finally:
        await rt.close()
