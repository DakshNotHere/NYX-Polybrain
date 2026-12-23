"""Local synthetic trials. No model service required."""

import json

import pytest

from nyx import resilience
from nyx.core import Settings
from nyx.providers import Provider, ProviderError
from nyx.runtime import adapter


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    # Keep tests independent of host memory pressure and of real retry waits.
    monkeypatch.setattr("nyx.runtime.resources", lambda: {"ram_percent": 50.0})
    monkeypatch.setattr("nyx.runtime.random.uniform", lambda *_: 0.01)
    return Settings(
        home=tmp_path / "unused",
        roots=[tmp_path / "no-read"],
        context=6144,
        active_seconds=10,
    )


async def test_three_switches_and_outage(cfg, tmp_path, monkeypatch):
    probes = []
    calibrated = Provider.calibrate

    async def record(self):
        probes.append(self)
        return await calibrated(self)

    monkeypatch.setattr(Provider, "calibrate", record)
    p = adapter(cfg)
    summary = await resilience.replacement(cfg, p, tmp_path)
    report = json.loads((tmp_path / "replacement.json").read_text("utf8"))
    assert (
        summary
        == report["summary"]
        == {
            "assigned": 3,
            "completed": 3,
            "outage": True,
            "simulated": True,
            "mechanical_checks": True,
        }
    )
    assert len(set(probes)) == 3 and all(
        worker.models == ["demo-chat"] for worker in probes
    )
    assert p.models == ["demo-chat", "demo-worker"]
    assert len(report["samples"]) == 3
    for trial in report["samples"]:
        assert (
            trial["original"] == "demo-worker" and trial["replacement"] == "demo-chat"
        )
        assert trial["before"]["profile"] == trial["after"]["profile"]
        assert len(trial["before"]["memories"]) >= 5
        assert trial["before"]["checkpoints"][-1]["decision"] == "reasoning"
        assert trial["after"]["checkpoints"][-1]["decision"] == "publish"
        assert trial["passed"] and all(trial["checks"].values())
        assert (
            trial["runs"][0]["model"] == "demo-worker"
            and trial["runs"][-1]["model"] == "demo-chat"
        )
        assert len(trial["hashes"]) == 1
    assert not cfg.home.exists() and not cfg.roots[0].exists()
    outage = report["outage"]
    assert outage["method"] == "injected"
    assert outage["error"] == "unavailable"
    assert outage["attempts"] == 3
    assert outage["failed_status"] == "failed" and outage["recovered_status"] == "final"
    assert outage["honest_failure"] and outage["recovered"]
    assert [r["status"] for r in outage["runs"]] == ["failed"] * 3 + ["completed"]


async def test_no_second_model_preserves_denominator(cfg, tmp_path):
    cfg.models = ["one"]
    result = await resilience.replacement(cfg, adapter(cfg), tmp_path)
    assert (
        result["assigned"] == 3
        and result["completed"] == 0
        and not result["mechanical_checks"]
    )
    report = json.loads((tmp_path / "replacement.json").read_text("utf8"))
    assert all(row["error"] == "no_distinct_replacement" for row in report["samples"])
    assert result["outage"]


def test_aliases_do_not_qualify_as_replacement(cfg):
    p = adapter(cfg)
    report = p.report
    report["models"]["demo-worker"]["digest"] = report["models"]["demo-chat"]["digest"]
    p.load(report)
    with pytest.raises(ProviderError, match="no_distinct_replacement"):
        resilience._different(p, p.route("reasoning"))


async def test_refuse_mislabeled_provider(cfg, tmp_path):
    p = adapter(cfg)
    with pytest.raises(ValueError, match="mode"):
        await resilience.replacement(
            cfg.model_copy(update={"profile": "live"}), p, tmp_path
        )


async def test_failed_reprobe_cannot_count_as_success(cfg, tmp_path, monkeypatch):
    async def fail(self):
        raise ProviderError("uncalibrated")

    monkeypatch.setattr(Provider, "calibrate", fail)
    summary = await resilience.replacement(cfg, adapter(cfg), tmp_path)
    assert summary["completed"] == 0
    report = json.loads((tmp_path / "replacement.json").read_text("utf8"))
    assert all(
        trial["error"] == "uncalibrated" and trial["before"]["checkpoints"]
        for trial in report["samples"]
    )
