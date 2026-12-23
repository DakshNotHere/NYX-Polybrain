"""Use invented reports only. The audit must never need a serving process."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "eval" / "audit.py"
SECRET = "do-not-publish-this"


def save(folder, name, value):
    (folder / (name + ".json")).write_text(json.dumps(value), encoding="utf8")


def snapshot(folder, *args):
    before = {p: p.read_bytes() for p in folder.glob("*.json")}
    out = folder / "out"
    subprocess.run(
        [sys.executable, str(SCRIPT), str(folder), "--out", str(out), *args], check=True
    )
    assert before == {p: p.read_bytes() for p in folder.glob("*.json")}
    body = (out / "audit.md").read_text(encoding="utf8")
    raw = (out / "audit.json").read_text(encoding="utf8")
    assert SECRET not in raw + body
    assert "Owner review required" in body
    result = json.loads(raw)
    assert result["owner_review"] == "required"
    return result


def sample(arm="polybrain", case=1, rep=1, condition="complete", explicit=False):
    t = 1 if arm == "baseline" else 3
    response = {
        "model": SECRET,
        "role": "planning",
        "revision": 1,
        "task": SECRET,
        "usage": {
            "input_tokens": 50,
            "output_tokens": 25,
            "first_seconds": 0.5,
            "simulated": False,
        },
    }
    return {
        "id": f"{arm}-{case}-{condition}-{rep}-{'asked' if explicit else 'auto'}",
        "architecture": arm,
        "condition": condition,
        "repeat": rep,
        "case": case,
        "explicit": explicit,
        "simulated": False,
        "mechanical": True,
        "prompt": SECRET,
        "proposal": f"{SECRET}\n\nSources\n\n- Record 0 [{SECRET}]",
        "findings": [
            {"kind": "proposal", "refs": [SECRET], "uncertainty": "provisional"},
            {"kind": "observation", "refs": [SECRET]},
        ],
        "evidence": [
            {
                "id": SECRET,
                "version": SECRET,
                "kind": "file",
                "origin": SECRET,
                "text": SECRET,
                "start": 0,
                "end": len(SECRET),
            }
        ],
        "steps": [
            {"task": k if k != "planning" else SECRET, "decision": k}
            for k in ("research", "reasoning", "evaluation", "planning", "publish")
        ],
        "identity_retained": True,
        "one_delivery": True,
        "surfaced": True,
        "unrelated": "final",
        "unrelated_latency": 0.6,
        "wall_seconds": t + 7,
        "inference_seconds": t + 1,
        "restart_checkpoint": rep == 2,
        "events": [
            {"type": "run", "data": {"run": "first"}},
            {"type": "preempt", "data": {"task": SECRET, "elapsed": 0.01}},
            {"type": "run", "data": {"run": "second"}},
        ],
        "runs": [
            {
                **response,
                "id": "first",
                "elapsed": 1,
                "status": "interrupted",
                "usage": None,
            },
            {
                **response,
                "id": "second",
                "elapsed": t,
                "status": "completed",
                "revision": 2,
            },
        ],
    }


def test_paired_failures_cost_unknown_usage_and_explicit_split(tmp_path):
    failed = sample(case=2)
    failed.update(error="TimeoutError", mechanical=False)
    save(
        tmp_path,
        "main",
        [
            sample(),
            sample("baseline"),
            failed,
            sample("baseline", case=2),
            sample(explicit=True),
            sample("baseline", explicit=True),
            sample(rep=2, condition="missing"),
        ],
    )
    report = snapshot(tmp_path)
    assert report["mode"] == "live"
    assert report["monetary_cost"] is None
    main = report["main"]
    assert len(main["missing"]) == 63
    assert main["issues"] == {"mechanical": 1, "trial_error": 1}
    assert main["trials"][2]["errors"] == {"TimeoutError": 1}
    assert main["trials"][0]["evidence"]["findings_with_spans"] == 1
    assert main["trials"][-1]["checks"]["restart_checkpoint"]
    assert main["automatic"]["matched"] == 2
    assert main["automatic"]["unmatched"] == 1
    assert main["explicit"]["matched"] == 1
    inference = main["automatic"]["inference_seconds"]
    assert inference["ratio"] == 2
    assert inference["within_1_5x"] is None
    assert inference["delta"]["ci95"] == [2, 2]
    assert main["automatic"]["tokens"]["delta"]["n"] == 0
    runs = report["all_recorded_runs"]["model-1"]
    assert runs["attempts"] == 14 and runs["retries"] == 7
    assert runs["recorded_tokens"] == 7 * 75 and runs["unknown_usage"] == 7
    assert runs["elapsed_seconds"]["p95"] == 3


def test_all_assigned_rows_and_cost_gate(tmp_path):
    rows = []
    for case in range(1, 6):
        for arm in ("baseline", "polybrain"):
            rows.append(sample(arm, case, explicit=True))
            for condition in ("complete", "missing", "conflicting"):
                rows.extend(sample(arm, case, rep, condition) for rep in (1, 2))
    save(tmp_path, "main", rows)
    main = snapshot(tmp_path)["main"]
    assert main["valid_assignments"] == 70 and main["missing"] == []
    assert main["automatic"]["matched"] == 30 and main["explicit"]["matched"] == 5
    assert main["automatic"]["inference_seconds"]["within_1_5x"] is False
    assert len(main["conditions"]) == 6
    for group in main["conditions"]:
        assert group["observed"] == 10 and group["restart_checkpoint"] == 5
        assert group["resumed_and_committed"] == 10


def test_missing_ids_and_inconsistent_traces(tmp_path):
    trial = sample(rep=2)
    trial["restart_checkpoint"] = False
    trial["proposal"] += "\n\n- Record 1 [missing]"
    trial["runs"][0]["task"] = "other"
    trial["runs"][0]["id"] = "second"
    trial["runs"][0]["elapsed"] = None
    trial["evidence"][0]["end"] = -1
    trial["errors"] = [{"error": SECRET}]
    save(tmp_path, "main", [trial, sample(), sample(), {"id": SECRET}])
    save(tmp_path, "summary", {"dev": {}})
    result = snapshot(tmp_path)["main"]
    assert result["expected"] == 4
    assert result["invalid_or_duplicate_rows"] == 3
    item = result["trials"][0]
    assert item["checks"]["mechanical"] and item["checks"]["preempt_signal"]
    assert {
        "interrupted",
        "resumed_and_committed",
        "proposal_refs_match",
        "run_ids",
        "restart_checkpoint",
        "incomplete_inference_time",
    } <= set(item["issues"])
    assert item["evidence"]["unresolved"] == 2
    assert item["inference_seconds"] is None
    assert item["errors"] == {"other": 1}


def test_partial_scorecard_runs_without_summary(tmp_path):
    (tmp_path / "main.json").write_text("[{", encoding="utf8")
    save(tmp_path, "run", {"config": {"demo": True, "profile": SECRET}})
    save(
        tmp_path,
        "dialogue",
        {
            "samples": [
                {
                    "case": 1,
                    "id": "fixtures/dialogue/01",
                    "session": SECRET,
                    "first_seconds": 1,
                    "runs": [],
                    "error": SECRET,
                },
                {"case": 2, "id": "fixtures/dialogue/02"},
            ],
            "warmup": {"first_seconds": 10, "runs": []},
        },
    )
    save(
        tmp_path,
        "responsiveness",
        {
            "samples": [
                {"case": i, "idle": 1, "loaded": 1.6, "signal": 0.1, "recovered": True}
                for i in range(1, 51)
            ]
        },
    )
    save(tmp_path, "idle", {"elapsed": 600, "runs": 0, "scheduler_alive": True})
    report = snapshot(tmp_path)
    assert report["mode"] == "simulated"
    assert (
        report["files"]["main"] == "unreadable"
        and report["files"]["relay"] == "missing"
    )
    assert report["idle"]["observed_600s_without_inference"]
    dialogue = report["suites"]["dialogue"]
    assert dialogue["timing"]["first_seconds"] == {
        "p50": 1,
        "p95": 1,
        "n": 1,
        "unknown": 1,
    }
    assert (
        dialogue["missing_run_traces"] == 1 and dialogue["reported_mechanical"] is None
    )
    assert dialogue["errors"] == {"other": 1}
    assert dialogue["missing"] == list(range(3, 51))
    assert report["suites"]["responsiveness"]["timing_within_limits"] is False


def test_partial_suite_diagnostics_and_outage(tmp_path):
    for name, fields in (
        ("intentions", {"expected": False, "candidate": True, "queued": False}),
        (
            "relay",
            {"mode": "light", "fallback": True, "after": {"required": 2, "facts": 1}},
        ),
        ("metacognition", {"changed_step": True, "citations": [{"kind": "file"}]}),
    ):
        save(
            tmp_path,
            name,
            {"samples": [{"case": 1, "id": f"fixtures/{name}/01", **fields}]},
        )
    save(
        tmp_path,
        "replacement",
        {
            "samples": [{"repeat": 1, "passed": True}],
            "outage": {"passed": True, "error": "unavailable", "recovered": True},
        },
    )
    suites = snapshot(tmp_path)["suites"]
    assert suites["intentions"]["candidate"] == {"fp": 1}
    assert suites["intentions"]["queued"] == {"tn": 1}
    assert suites["relay"]["after"]["facts"] == 1 and suites["relay"]["fallbacks"] == 1
    assert suites["metacognition"]["with_project_citations"] == 1
    assert suites["replacement"]["outage"]["recovered"] and suites["replacement"][
        "missing"
    ] == [2, 3]


@pytest.mark.parametrize("label", ["run", "usage"])
def test_do_not_aggregate_mixed_modes(tmp_path, label):
    row = sample()
    if label == "run":
        save(tmp_path, "run", {"config": {"profile": "demo"}})
    else:
        row["runs"][1]["usage"]["simulated"] = True
    save(tmp_path, "main", [row])
    result = snapshot(tmp_path)
    assert result["mode"] == "mixed"
    assert "all_recorded_runs" not in result and "main" not in result
