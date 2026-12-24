import pytest

from nyx.cognition import Proposal, grounded_comparison
from nyx.core import Settings
from nyx.runtime import Runtime


def draft(**kwargs):
    return Proposal(
        **{
            "comparison": "Record 0 proves the hardware was defective.",
            "caution": "User claims are not measurements.",
            "recommendations": ["Replay both configurations."],
            "check": "Compare the same jobs.",
            "citations": [0],
            "confidence": "provisional",
            **kwargs,
        }
    )


def test_history_is_extractive_and_references_exist():
    records = [
        {"kind": kind, "text": text, "id": str(i)}
        for i, (kind, text) in enumerate(
            [
                ("statement", "The build seems slower."),
                ("file", "Compiler A\nUse two cores."),
                ("file", "Compiler B\nUse one core."),
                ("file", "Compiler A\nUse four cores."),
            ]
        )
    ]
    comparison, refs = grounded_comparison(draft(), records, [[1, 3]])
    assert refs == ["0", "1", "2", "3"]
    assert "hardware" not in comparison and "seems" not in comparison
    assert all(" ".join(r["text"].split()) in comparison for r in records[1:])
    with pytest.raises(ValueError, match="citation"):
        grounded_comparison(draft(check="Review records 1, 2 and 99."), records, [])
    text, refs = grounded_comparison(draft(), records[:1], [])
    assert "seems slower" in text and "defective" not in text and refs == ["0"]


@pytest.mark.parametrize(
    "policy,competing,baseline,expected",
    [
        ("single", False, False, "planning"),
        ("reviewed", False, False, "reasoning"),
        ("single", True, False, "reasoning"),
        ("reviewed", True, True, "planning"),
    ],
)
async def test_lightweight_review_exception(
    tmp_path, policy, competing, baseline, expected
):
    project = tmp_path / "project"
    project.mkdir()
    (project / "first.md").write_text("Compiler A\nCompile with one core.")
    if competing:
        (project / "copy.md").write_text("Compiler A\nCompile with four cores.")
    rt = Runtime(
        Settings(
            home=tmp_path / "state",
            roots=[project],
            coordination=policy,
            baseline=baseline,
        )
    )
    try:
        rt.refresh()
        ref = rt.mem.add("Compiler performance dropped.", "statement", "test")
        rt.relay.create(
            "compiler",
            "Investigate compiler",
            "Regression",
            [ref],
            "compiler",
            "Test",
            5,
        )
        await rt.dispatch(rt.s.claim())
        assert rt.s.claim()["kind"] == expected
    finally:
        await rt.close()


async def test_rejection_explains_empty_queue_and_limits_support(tmp_path):
    import asyncio
    import json

    from nyx.core import uid

    rt = Runtime(Settings(home=tmp_path, high=100))
    generate = rt.provider.generate
    captured = []

    async def record(*args, **kwargs):
        if kwargs.get("schema"):
            captured.append(kwargs["schema"]["properties"]["support"]["items"]["enum"])
        return await generate(*args, **kwargs)

    rt.provider.generate = record
    try:
        await rt.start()
        await rt.request(
            "POST",
            "/turns",
            {"text": "Describe the green meadow.", "request_id": uid()},
        )
        async with asyncio.timeout(4):
            while not rt.s.rows("select 1 from events where type='selection'"):
                await asyncio.sleep(0.01)
        data = json.loads(
            rt.s.one("select data from events where type='selection'")["data"]
        )
        assert not data["accepted"] and "worker_declined" in data["reasons"]
        assert data["threshold"] == 7 and data["intention"] is None
        status = rt.inspect("/status", {})
        assert status["project_roots"] == status["unavailable_roots"] == 0
        assert status["last_scan"]["score"] == data["score"]
        assert status["last_scan"]["linked"] is False
        assert (
            status["last_scan"]["worker"]
            == rt.s.one("select model from runs where role='reflection'")["model"]
        )
        assert "green meadow" not in json.dumps(status)
        assert not rt.s.rows("select 1 from intentions")
        assert captured == [[0]]
    finally:
        await rt.close()
