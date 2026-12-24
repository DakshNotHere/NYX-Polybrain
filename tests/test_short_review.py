import pytest
from test_review import reports

from nyx import short_review as sr


def test_paired_packet(tmp_path):
    rows, _ = reports(tmp_path)
    key, questions = sr.prepare(tmp_path)
    assert (key, questions) == sr.prepare(tmp_path)
    assert len(questions) == 12
    for cond in sr.CONDITIONS:
        assert sum(cond in p[0] for p in key["map"].values()) == 4
    text = (tmp_path / "comparisons.html").read_text("utf8")
    assert all(
        s not in text
        for s in (
            "polybrain",
            "baseline",
            "private-path",
            "<script>leak()",
            "__ITEMS__",
        )
    )
    sheet = {"packet": key["packet"], "ratings": {}}
    with pytest.raises(ValueError):
        sr.summarize(key, questions, sheet)
    for code, pair in key["map"].items():
        sheet["ratings"][code] = {
            side + "_" + f: 4 if trial.startswith("polybrain") else 2
            for side, trial in zip(sr.SIDES, pair, strict=True)
            for f in sr.FIELDS
        }
    summary = sr.summarize(key, questions, sheet)
    assert summary["sample_only"] and summary["means"]["polybrain"]["usefulness"] == 4
    with pytest.raises(ValueError):
        sr.sample(rows[1:])
