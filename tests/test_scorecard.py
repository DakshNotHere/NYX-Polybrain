"""Mechanical trial checks using only synthetic evidence and the demo adapter."""

import hashlib
import json
import shutil

import pytest

from nyx import scorecard
from nyx.cognition import Candidate, Delivery
from nyx.core import Settings
from nyx.providers import ProviderError
from nyx.runtime import adapter


@pytest.fixture
def cfg(tmp_path):
    return Settings(
        home=tmp_path / "owner", roots=[tmp_path / "private"], high=100, context=8192
    )


@pytest.mark.parametrize(
    "suite,count",
    [
        ("dialogue", 50),
        ("intentions", 80),
        ("relay", 60),
        ("metacognition", 5),
    ],
)
async def test_simulated_suite_has_assignments_and_no_access_to_owner(
    cfg, suite, count, tmp_path
):
    out = tmp_path / "reports"
    provider = adapter(cfg)
    result = await scorecard.score(cfg, provider, suite, out)
    assert json.loads((out / f"{suite}.json").read_bytes()) == result
    assert result["status"] == "simulated" and result["synthetic"]
    summary = result["summary"]
    rows = result["samples"]
    assert summary["owner_review"] == "pending" and not summary["failures"]
    assert len(rows) == len({r["id"] for r in rows}) == summary["assigned"] == count
    assert not cfg.home.exists() and not cfg.roots[0].exists()
    assert all(run["usage"]["simulated"] for r in rows for run in r["runs"])
    assert (
        result["fixture_sha256"]
        == hashlib.sha256(
            (scorecard.FIXTURES / f"{suite}.json").read_bytes()
        ).hexdigest()
    )
    if suite == "dialogue":
        assert summary["sessions"] == 10 and result["warmup"]["status"] == "final"
        assert all(
            0
            <= r["ack_seconds"]
            <= r["first_seconds"]
            <= r["completion_seconds"]
            <= r["wall_seconds"]
            for r in rows
        )
    elif suite == "intentions":
        for stage in ("candidate", "policy", "queue"):
            assert sum(summary[stage].values()) == count
        assert all(not r["queued"] or r["objective"] for r in rows)
    elif suite == "relay":
        assert summary["after"]["scored"] == 60
        assert summary["before"]["scored"] == 40
        assert summary["after"]["preserved"] == 120
        assert summary["modes"] == {"guided": 20, "light": 20, "direct": 20}
        assert all(
            r["unchanged"] and not r["runs"] for r in rows if r["mode"] == "direct"
        )
    else:
        assert all(
            r["steps"][0] == "evaluation" and r["steps"][-1] == "publish" for r in rows
        )
        assert all(r["reviews"][0]["citations"] and r["citations"] for r in rows)


async def test_seal_checked_before_use(cfg, tmp_path, monkeypatch):
    root = tmp_path / "eval"
    shutil.copytree(scorecard.FIXTURES.parent, root)
    monkeypatch.setattr(scorecard, "FIXTURES", root / "fixtures")
    # Even changes to a separate answer key invalidate the protocol.
    rubric = root / "rubrics" / "main.json"
    rubric.write_bytes(rubric.read_bytes() + b" ")
    with pytest.raises(ValueError, match="hash mismatch"):
        await scorecard.score(cfg, adapter(cfg), "dialogue", tmp_path / "out")
    assert not (tmp_path / "out").exists()


async def test_disallow_profile_mismatch(cfg, tmp_path):
    with pytest.raises(ValueError, match="mismatch"):
        await scorecard.score(
            cfg.model_copy(update={"profile": "live"}),
            adapter(cfg),
            "dialogue",
            tmp_path,
        )


async def test_scan_distinguishes_candidate_from_queued_without_leaking_label(
    cfg, monkeypatch
):
    provider = adapter(cfg)
    generate = provider.generate
    observed = []
    case = {
        "history": ["The filter was noisy last month."],
        "text": "The filter keeps making noise.",
        "expected": True,
        "topic": "private-answer-key",
    }

    async def weak(model, messages, **kwargs):
        observed.append(json.dumps(messages))
        if kwargs.get("schema"):
            candidate = Candidate.model_validate_json(kwargs["simulated"])
            candidate.pursue = True
            candidate.support = [0]
            candidate.usefulness = 0
            kwargs["simulated"] = candidate.model_dump_json()
        return await generate(model, messages, **kwargs)

    monkeypatch.setattr(provider, "generate", weak)
    row = {}
    async with scorecard._sandbox(cfg, provider, case) as rt:
        await scorecard._sample(rt, "intentions", case, row)
        assert row["candidate"] and not row["selected"] and not row["queued"]
        assert all(case["topic"] not in prompt for prompt in observed)
        assert [r["role"] for r in row["runs"]] == ["conversation", "reflection"]


@pytest.mark.parametrize("outcome", ["altered", "outage"])
async def test_unverified_or_unavailable_transformation_keeps_safe_fallback(
    cfg, monkeypatch, outcome
):
    provider = adapter(cfg)
    generate = provider.generate

    async def bad_draft(model, messages, **kwargs):
        if outcome == "outage":
            raise ProviderError("unavailable")
        kwargs["simulated"] = "There are 12 samples."
        return await generate(model, messages, **kwargs)

    monkeypatch.setattr(provider, "generate", bad_draft)
    item = Delivery(
        mode="light",
        body="There are 2 samples. No controls were used.",
        facts=["There are 2 samples"],
        caveats=["No controls were used"],
    )
    async with scorecard._sandbox(cfg, provider, {}) as rt:
        row = {}
        await scorecard._sample(rt, "relay", item.model_dump(), row)
        assert (
            row["actual"] == "direct" and row["final"] == item.body and row["fallback"]
        )
        assert row["after"]["caveats"] and row["after"]["facts"] == 1
        if outcome == "outage":
            assert row["error"] == row["fallback_reason"] == "unavailable"
            assert row["runs"][0]["status"] == "failed"
        else:
            assert not row["before"]["markers"] and not row["before"]["caveats"]
            assert row["before"]["unverified_clauses"] == 1


async def test_seeded_review_keeps_answer_key_out_of_inference(cfg, monkeypatch):
    case = {
        "text": "Why did our total change?",
        "hypothesis": "An increase in orders changed the total.",
        "files": {
            "orders.md": "[SYNTHETIC] The count held steady. Shipping fees rose."
        },
        "defect": "unseen-owner-label",
    }
    provider = adapter(cfg)
    generate = provider.generate
    prompts = []

    async def capture(model, messages, **kwargs):
        prompts.append(json.dumps(messages))
        return await generate(model, messages, **kwargs)

    monkeypatch.setattr(provider, "generate", capture)
    async with scorecard._sandbox(cfg, provider, case) as rt:
        row = {}
        await scorecard._sample(rt, "metacognition", case, row)
        assert row["changed_step"] and row["rubric"] == case["defect"]
        assert case["hypothesis"] in prompts[0]
        assert all(case["defect"] not in s for s in prompts)
        assert all(str(rt.cfg.home) not in json.dumps(r) for r in row["reviews"])


async def test_dialogue_failure_is_local_to_one_turn(cfg, monkeypatch):
    provider = adapter(cfg)
    generate = provider.generate

    async def fail(*args, **kwargs):
        raise ProviderError("unsupported")

    async with scorecard._sandbox(cfg, provider, {}) as rt:
        failed = {}
        monkeypatch.setattr(provider, "generate", fail)
        await scorecard._sample(rt, "dialogue", {"text": "Hello."}, failed)
        assert failed["error"] == "turn_or_scan_failed"
        monkeypatch.setattr(provider, "generate", generate)
        recovered = {}
        await scorecard._sample(rt, "dialogue", {"text": "Hello."}, recovered)
        assert recovered["status"] == "final" and "error" not in recovered
        assert len(recovered["runs"]) == 1


def test_latency_gate_is_nearest_rank_and_counts_missing_outputs():
    rows = [{"session": i % 10, "first_seconds": i / 20} for i in range(50)]
    result = scorecard.summarize("dialogue", rows)
    assert result["p95_first_seconds"] == 47 / 20 and result["mechanical_checks"]
    rows[-1].pop("first_seconds")
    assert not scorecard.summarize("dialogue", rows)["mechanical_checks"]


def test_intention_thresholds_and_false_queues():
    rows = [
        {"topic": i % 4, "expected": i < 40, "queued": i < 34 or i in (40, 41)}
        for i in range(80)
    ]
    result = scorecard.summarize("intentions", rows)
    assert (
        result["queue"] == {"tp": 34, "tn": 38, "fp": 2, "fn": 6}
        and result["mechanical_checks"]
    )
    rows[-1]["queued"] = True
    assert not scorecard.summarize("intentions", rows)["mechanical_checks"]
