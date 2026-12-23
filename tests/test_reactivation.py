"""Evidence events may revise a result without creating a polling loop."""

import json
import time

import pytest

from nyx.core import Settings, uid
from nyx.runtime import Runtime


class FrozenClock:
    now = staticmethod(lambda: 1_800_000_000.0)
    elapsed = staticmethod(time.monotonic)


@pytest.fixture
def cfg(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "guide.md").write_text(
        "Calibration formerly required a compass.", encoding="utf8"
    )
    return Settings(home=tmp_path / "instance", roots=[root], context=8192, high=100)


def enqueue(rt, topic="calibration"):
    with rt.s.tx():
        ref = rt.mem.add(f"The {topic} checklist keeps failing.")
        return rt.relay.create(
            topic,
            f"Review {topic} checklist",
            "Repeated concern",
            [ref],
            topic,
            "Prepare a comparison and a test",
            5,
        )


async def drain(rt):
    for _ in range(32):
        task = rt.s.claim()
        if task is None:
            return
        await rt.dispatch(task)
    pytest.fail("Relay did not reach idle")


def goals(rt):
    return rt.s.rows("select * from intentions order by rowid")


async def test_index_wakes_one_revision_even_with_frozen_clock(cfg):
    rt = Runtime(cfg, clock=FrozenClock)
    try:
        key = enqueue(rt)
        rt.refresh()  # First project index after the request.
        await drain(rt)
        original = rt.s.get("intentions", key)
        assert original["status"] == "completed"
        await rt.close()
        rt = Runtime(cfg, clock=FrozenClock)
        rt.refresh()
        root = cfg.roots[0]
        (root / "other.md").write_text("Unrelated apple orchard", encoding="utf8")
        rt.refresh()
        assert goals(rt) == [original]
        assert not rt.wake.is_set()
        addition = "Calibration now checks the bubble level."
        (root / "new.md").write_text(addition, encoding="utf8")
        rt.refresh()
        assert rt.wake.is_set()
        rt.refresh()
        old, revision = goals(rt)
        assert old == original
        assert revision["previous"] == key
        assert revision["status"] == "queued"
        assert revision["goal_key"] == old["goal_key"]
        assert "receipt" not in json.loads(revision["state"])
        await drain(rt)
        assert rt.s.get("intentions", revision["id"])["status"] == "completed"
        assert len(rt.s.rows("select id from deliveries")) == 2
        (root / "copy.md").write_text(addition, encoding="utf8")
        rt.refresh()
        assert len(goals(rt)) == 2
        assert rt.s.claim() is None
    finally:
        await rt.close()


async def test_replaced_source_without_search_term_supplies_current_evidence(cfg):
    rt = Runtime(cfg, clock=FrozenClock)
    try:
        rt.refresh()
        key = enqueue(rt)
        await drain(rt)
        guide = cfg.roots[0] / "guide.md"
        guide.unlink()
        rt.refresh()
        assert rt.s.claim() is None
        assert enqueue(rt) is None  # A repeated concern cannot reuse stale evidence.
        guide.write_text("Use a spirit level instead.", encoding="utf8")
        rt.refresh()
        _, revision = goals(rt)
        assert revision["previous"] == key
        await drain(rt)
        state = json.loads(rt.s.get("intentions", revision["id"])["state"])
        current = [rt.mem.read(k)["text"] for k in state["sources"]]
        assert "Use a spirit level instead." in current
        assert "compass" not in " ".join(current)
        rt.refresh()
        assert rt.s.claim() is None
    finally:
        await rt.close()


async def test_new_evidence_cannot_be_crowded_out_by_existing_matches(cfg):
    root = cfg.roots[0]
    for i in range(101):
        (root / f"prior{i}.md").write_text("Calibration calibration.", encoding="utf8")
    rt = Runtime(cfg, clock=FrozenClock)
    try:
        rt.refresh()
        key = enqueue(rt)
        await drain(rt)
        new = "Calibration details with additional notes and field measurements."
        (root / "late.md").write_text(new, encoding="utf8")
        rt.refresh()
        _, revision = goals(rt)
        assert revision["previous"] == key
        (fresh,) = json.loads(revision["state"])["sources"]
        assert rt.mem.read(fresh)["text"] == new
    finally:
        await rt.close()


@pytest.mark.parametrize("withdraw", ["request", "file", "archive", "cancel"])
async def test_retired_records_and_owner_dismissals_remain_idle(cfg, withdraw):
    rt = Runtime(cfg, clock=FrozenClock)
    try:
        rt.refresh()
        key = enqueue(rt)
        await drain(rt)
        root = cfg.roots[0]
        goal = rt.s.get("intentions", key)
        if withdraw == "request":
            rt.mem.forget(json.loads(goal["refs"])[0])
        elif withdraw == "file":
            rt.mem.forget(rt.mem.recall("calibration", scope="project")[0]["id"])
        elif withdraw == "archive":
            rt.s.q("update intentions set status='archived' where id=?", (key,))
        else:
            (root / "second.md").write_text("New calibration method.", encoding="utf8")
            rt.refresh()
            _, revision = goals(rt)
            await rt.request(
                "PATCH",
                "/intentions/" + revision["id"],
                {
                    "request_id": uid(),
                    "revision": revision["revision"],
                    "action": "cancel",
                },
            )
        before = goals(rt)
        (root / "third.md").write_text("Final calibration report.", encoding="utf8")
        rt.refresh()
        assert goals(rt) == before
        assert rt.s.claim() is None
    finally:
        await rt.close()


async def test_blocked_research_resumes_in_place_only_on_new_evidence(cfg):
    rt = Runtime(cfg, clock=FrozenClock)
    try:
        rt.refresh()
        key = enqueue(rt)
        await rt.dispatch(rt.s.claim())
        task = rt.s.claim()
        rt.s.release(task, "missing evidence", "blocked")
        before = rt.s.get("intentions", key)
        rt.refresh()
        assert rt.s.claim() is None
        (cfg.roots[0] / "new.md").write_text(
            "Recent calibration warning.", encoding="utf8"
        )
        rt.refresh()
        (now,) = goals(rt)
        assert now["id"] == key
        assert now["status"] == "queued"
        assert now["tools"] == before["tools"] and now["steps"] == before["steps"]
        assert rt.s.get("tasks", task["id"])["kind"] == "research"
        await drain(rt)
        assert rt.s.get("intentions", key)["status"] == "completed"
    finally:
        await rt.close()


async def test_revision_honors_capacity_daily_limit_pause_and_dependencies(cfg):
    rt = Runtime(cfg, clock=FrozenClock)
    try:
        rt.refresh()
        parent = enqueue(rt, "orchard")
        key = enqueue(rt)
        rt.s.depend(key, parent)
        await drain(rt)
        for topic in ("altimeter", "telemetry"):
            assert enqueue(rt, topic)
        (cfg.roots[0] / "new.md").write_text(
            "Recent calibration warning.", encoding="utf8"
        )
        rt.refresh()
        assert len(goals(rt)) == 4
        await drain(rt)
        rt.s.q("update daily set tokens=?", (cfg.daily,))
        rt.refresh()
        assert rt.s.claim() is None
        rt.s.q("update daily set tokens=0")
        for action in ("pause", "resume"):
            await rt.request(
                "POST",
                "/controls",
                {
                    "request_id": uid(),
                    "revision": rt.s.control()["revision"],
                    "action": action,
                },
            )
            if action == "pause":
                rt.refresh()
                assert len(goals(rt)) == 4
        assert len(goals(rt)) == 5
        revision = goals(rt)[-1]
        assert revision["previous"] == key
        assert rt.s.rows(
            "select parent from dependencies where child=?", revision["id"]
        ) == [{"parent": parent}]
    finally:
        await rt.close()
