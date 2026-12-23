"""Use invented ratings only in tests. No owner or model qualification in this suite."""

import json

import pytest

from nyx import review


def reports(tmp_path):
    rows = []
    for case, c in enumerate(review._fixture("main"), 1):
        pairs = [(cond, rep, False) for cond in review.CONDITIONS for rep in (1, 2)] + [
            ("complete", 1, True)
        ]
        for condition, repeat, explicit in pairs:
            for arch in review.ARMS:
                rows.append(
                    {
                        "case": case,
                        "architecture": arch,
                        "repeat": repeat,
                        "condition": condition,
                        "id": f"{arch}-{case}-{condition}-{repeat}-{explicit}",
                        "mechanical": True,
                        "inference_seconds": 1 if arch == "baseline" else 1.4,
                        "prompt": c["explicit" if explicit else "text"],
                        "reply": "</script><script>leak()</script>",
                        "proposal": "Proposal [aa]",
                        "explicit": explicit,
                        "simulated": False,
                        "evidence": [
                            {
                                "id": "aa",
                                "text": "source citation text",
                                "start": 0,
                                "end": 20,
                                "origin": "private-path",
                            }
                        ],
                        "unwanted": "do not share",
                    }
                )
    dialogue = {
        "samples": [
            {"case": i, "session": r["session"], "reply": f"Answer {i}"}
            for i, r in enumerate(review._fixture("dialogue"), 1)
        ],
        "simulated": False,
        "summary": {"mechanical_checks": True},
    }
    review._put(tmp_path / "main.json", rows)
    review._put(tmp_path / "dialogue.json", dialogue)
    return rows, dialogue


def fixture_scores(key, questions):
    ratings = {}
    for code, trial in key["map"].items():
        ratings[code] = {
            k: True
            if k in review.CHECKS
            else (3 if trial.startswith("baseline") else 5)
            for k in questions[trial]["fields"]
        }
    return {"packet": key["packet"], "ratings": ratings}


def test_blind_and_repeatable(tmp_path):
    reports(tmp_path)
    key, questions = review.prepare(tmp_path)
    text = (tmp_path / "review.html").read_text("utf8")
    assert len(questions) == 120
    for forbidden in (
        "baseline",
        "polybrain",
        "inference_seconds",
        "do not share",
        "private-path",
        "<script>leak()",
    ):
        assert forbidden not in text
    assert "source citation text" in text
    assert "Answer 1" in " ".join(questions["dialogue/2"]["history"])
    assert not questions["dialogue/6"]["history"]
    assert text.count("</script>") == 1
    assert review.prepare(tmp_path) == (key, questions)
    assert (tmp_path / "review.html").read_text("utf8") == text
    result = review.score_sheet(tmp_path, fixture_scores(key, questions))
    assert result["checks"]["gain"]
    assert result["decision"] == "gain_supported_pending_independent_gates"
    assert result["cost_ratio"] == pytest.approx(1.4)
    assert result["primary"]["delta"]["useful_rate"]["ci95"] == [1.0, 1.0]
    assert result["primary"]["delta"]["usefulness"]["ci95"] == [2.0, 2.0]
    assert result["explicit_diagnostic"]["baseline"]["assigned"] == 5
    assert result["primary"]["polybrain"]["assigned"] == 30
    assert result["voice"]["distinctiveness"]["n"] == 50
    assert all(result["checks"].values())


def test_missing_proposals_are_not_imputed(tmp_path):
    rows, _ = reports(tmp_path)
    for row in rows:
        if (
            row["architecture"] == "polybrain"
            and row["case"] == 1
            and not row["explicit"]
        ):
            row.update(reply="", proposal="", mechanical=False)
    review._put(tmp_path / "main.json", rows)
    key, q = review.prepare(tmp_path)
    assert len(q) == 114
    result = review.score_sheet(tmp_path, fixture_scores(key, q))
    assert result["decision"] == "simplify_and_retest"
    scores = result["primary"]
    assert scores["delta"]["useful_rate"]["n"] == 30
    assert scores["delta"]["usefulness"]["n"] == 24
    assert scores["polybrain"]["conditions"]["missing"] == {"assigned": 10, "useful": 8}
    assert len(scores["polybrain"]["mechanical_failures"]) == 6


def test_reject_partial_changed_leaked_scores(tmp_path):
    rows, _ = reports(tmp_path)
    key, q = review.prepare(tmp_path)
    with pytest.raises(ValueError, match="still require"):
        review.score_sheet(tmp_path, {"packet": key["packet"], "ratings": {}})
    assert not (tmp_path / "comparison.json").exists()
    sheet = fixture_scores(key, q)
    with pytest.raises(ValueError, match="another packet"):
        review.score_sheet(tmp_path, {**sheet, "packet": "other"})
    sample_code = next(k for k, v in key["map"].items() if v.startswith("polybrain"))
    sheet["ratings"][sample_code]["usefulness"] = True
    with pytest.raises(ValueError, match="1 through 5"):
        review.score_sheet(tmp_path, sheet)
    sheet["ratings"][sample_code]["usefulness"] = 5
    review.score_sheet(tmp_path, sheet)
    sheet["ratings"][sample_code]["usefulness"] = 4
    with pytest.raises(ValueError, match="already committed"):
        review.score_sheet(tmp_path, sheet)
    rows[0]["reply"] = "Changed"
    review._put(tmp_path / "main.json", rows)
    with pytest.raises(ValueError, match="inputs changed"):
        review.prepare(tmp_path)


def test_bootstrap_preserves_clusters():
    data = [(1, 0)] * 10 + [(2, 1)] * 10
    result = review.paired_interval(data)
    assert result["mean"] == 0.5
    assert result["p50"] == 0 and result["p95"] == 1
    assert result["ci95"] == [0, 1]
    assert review.paired_interval([(1, 1)])["ci95"] is None


def test_reject_mixed_and_duplicate_assignments(tmp_path):
    rows, d = reports(tmp_path)
    with pytest.raises(ValueError, match="duplicate"):
        review.compare(rows + rows[:1], d, {})
    assert review.compare(rows[1:], d, {})["decision"] == "pending"
    rows[0]["simulated"] = True
    review._put(tmp_path / "main.json", rows)
    with pytest.raises(ValueError, match="separate"):
        review.prepare(tmp_path)


def test_zero_boundary_and_gate_failures(tmp_path):
    rows, d = reports(tmp_path)
    key, q = review.prepare(tmp_path)
    scores = review.decode(key, q, fixture_scores(key, q))
    for r in rows:
        if r["architecture"] == "baseline" and r["case"] > 1:
            scores[r["id"]]["usefulness"] = 5
    assert (
        review.compare(rows, d, scores)["decision"] == "inconclusive_expand_scenarios"
    )
    scores[rows[1]["id"]]["no_fabrication"] = False
    assert review.compare(rows, d, scores)["decision"] == "simplify_and_retest"
    scores[rows[1]["id"]]["no_fabrication"] = True
    rows[1]["inference_seconds"] = 10
    assert review.compare(rows, d, scores)["decision"] == "simplify_and_retest"
    rows[1]["inference_seconds"] = None
    assert review.compare(rows, d, scores)["decision"] == "pending"
    assert not (tmp_path / "comparison.json").exists()
    assert (
        json.loads((tmp_path / "main.json").read_text("utf8"))[1]["inference_seconds"]
        == 1.4
    )
