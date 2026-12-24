import json

import pytest
from test_providers import PROMPT, A, B, Fixture

from nyx.core import Settings
from nyx.runtime import Runtime


@pytest.mark.parametrize(
    "kind,mode,baseline,reverse,expected",
    [
        ("qualification", "single", False, False, B),
        ("scan", "single", False, False, B),
        ("scan", "reviewed", False, False, B),
        ("scan", "single", False, True, A),
        ("scan", "single", True, False, A),
    ],
)
async def test_reflection_transport(tmp_path, kind, mode, baseline, reverse, expected):
    api = Fixture()
    provider = api.adapter(serial=True)
    if reverse:
        provider.models = provider.models[::-1]
    await provider.calibrate()
    runtime = Runtime(
        Settings(home=tmp_path, profile="live", coordination=mode, baseline=baseline),
        provider,
    )
    try:
        runtime.s.enqueue(kind, {})
        task = runtime.s.claim()
        await runtime.infer(task, "reflection", PROMPT, None)
        row = runtime.s.one("select * from runs")
        route = json.loads(row["route"])
        assert row["model"] == route["selected"] == api.prompts[-1]["model"] == expected
        assert route["caller_preference"] is None
        assert route["effective_preference"] == expected
        assert route["role_preference"] == (A if reverse else B)
        assert route["fixed_model"] == (A if baseline else None)
        assert json.loads(row["usage"])["confirmed_model"] == expected
        assert {v["quality"] for v in route["eligible"].values()} == {1}
        assert {v["cost"] for v in route["eligible"].values()} == {None}
    finally:
        await runtime.close()


async def test_explicit_preference_and_ineligible_worker():
    api = Fixture()
    p = api.adapter(serial=True)
    await p.calibrate()
    assert p.route("reflection", preferred=A) == A
    assert p.last_route["caller_preference"] == A
    p._report.models[B].quality["reflection"] = 0
    assert p.route("reflection") == A
    assert p.last_route["role_preference"] == B
    assert "quality" in p.last_route["excluded"][B]
