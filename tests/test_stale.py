"""Regressions at the evidence and artifact boundaries of the relay."""

import json

import pytest

from nyx.core import Settings
from nyx.runtime import Runtime
from nyx.store import Limit


async def draft(rt):
    # Drive the normal relay one claim at a time to inspect the durable draft
    # before the scheduler publishes it.
    rt.refresh()
    request = rt.mem.add("My calibration checklist keeps failing.")
    key = rt.relay.create(
        "calibration",
        "Review the calibration checklist",
        "Repeated reports",
        [request],
        "calibration",
        "Compare the available evidence",
        5,
    )
    for expected in ("research", "reasoning", "evaluation", "planning"):
        task = rt.s.claim()
        assert task["kind"] == expected
        await rt.dispatch(task)
    return key


@pytest.mark.parametrize("change", ["edit", "removal", "revoke"])
async def test_inspector_hides_draft_if_research_evidence_is_stale(tmp_path, change):
    root = tmp_path / "project"
    root.mkdir()
    evidence = root / "calibration.md"
    marker = "earlier-procedure-42"
    evidence.write_text(f"Synthetic calibration checklist {marker}", encoding="utf8")
    cfg = Settings(home=tmp_path / "state", roots=[root])
    rt = Runtime(cfg)
    try:
        await draft(rt)
        (item,) = rt.inspect("/intentions", {})["items"]
        assert marker in item["state"]["body"]
        assert marker not in item["title"]
        if change == "edit":
            evidence.write_text("Changed calibration checklist", encoding="utf8")
        elif change == "removal":
            evidence.unlink()
        else:
            await rt.close()
            rt = Runtime(cfg.model_copy(update={"roots": []}))
        assert all(rt.mem.valid(ref) for ref in item["refs"])
        assert not all(rt.mem.valid(ref) for ref in item["state"]["sources"])
        for path in ("/intentions", "/findings", "/reviews", "/deliveries", "/events"):
            page = await rt.request("GET", path, {})
            assert marker not in json.dumps(page)
        (stale,) = rt.inspect("/intentions", {})["items"]
        assert stale["status"] == "stale"
        assert stale["id"] == item["id"]
        assert "state" not in stale
        assert not list((cfg.home / "outputs").glob("*.md"))
    finally:
        await rt.close()


class SimulatedExit(Exception):
    pass


@pytest.mark.parametrize("state", ["intact", "edited", "removed", "unlogged"])
async def test_restart_after_last_budgeted_publication(tmp_path, state, monkeypatch):
    cfg = Settings(home=tmp_path, max_tools=2)
    rt = Runtime(cfg)

    def stop_after_export(phase):
        if phase == "published":
            raise SimulatedExit

    try:
        key = await draft(rt)
        publish = rt.s.claim()
        assert publish["kind"] == "publish"
        rt.fault = stop_after_export
        if state == "unlogged":
            # Crash before the action row, after journal verification.
            original = rt.mem.publish

            def exit_before_log(*args, **kwargs):
                original(*args, **kwargs)
                raise SimulatedExit

            monkeypatch.setattr(rt.mem, "publish", exit_before_log)
        with pytest.raises(SimulatedExit):
            await rt.dispatch(publish)
        assert rt.s.get("intentions", key)["tools"] == cfg.max_tools
        assert not rt.s.rows("SELECT id FROM deliveries")
        (artifact,) = (tmp_path / "outputs").glob("*.md")
        before = artifact.stat()
    finally:
        await rt.close()

    if state == "edited":
        artifact.write_text("Untrusted replacement", encoding="utf8")
    elif state == "removed":
        artifact.unlink()

    rt = Runtime(cfg)
    try:
        rt.mem.reconcile()
        retry = rt.s.claim()
        assert retry["id"] == publish["id"]
        if state in ("edited", "removed"):
            with pytest.raises(Limit, match="tool denied"):
                await rt.dispatch(retry)
            assert not rt.s.rows("SELECT id FROM deliveries")
            if state == "edited":
                assert artifact.read_text(encoding="utf8") == "Untrusted replacement"
            else:
                assert not artifact.exists()
        else:
            await rt.dispatch(retry)
            assert rt.s.get("intentions", key)["status"] == "completed"
            (delivery,) = rt.s.rows("SELECT text FROM deliveries")
            assert artifact.read_bytes() == delivery["text"].encode()
            assert artifact.stat().st_mtime_ns == before.st_mtime_ns
            assert (
                len(rt.s.rows("SELECT id FROM actions WHERE tool='create_artifact'"))
                == 1
            )
        assert rt.s.get("intentions", key)["tools"] == cfg.max_tools
    finally:
        await rt.close()
