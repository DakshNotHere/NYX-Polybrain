"""Independent evidence and timing checks for the paired single-synthesis trial."""

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from audit import main_summary, trial

from nyx.core import digest
from nyx.review import ARMS, CONDITIONS, _load, _put, _validate, paired_interval


def inspect(row, case):
    audit = trial(row)
    issues = set(audit["issues"])
    if (
        row["architecture"] == "polybrain"
        and row["condition"] != "conflicting"
        and audit["stages"] == ["research", "planning", "publish"]
    ):
        issues.discard("stages")
    if row["prompt"] != case["explicit" if row["explicit"] else "text"]:
        issues.add("prompt")
    if row.get("reconnect_status") != "final":
        issues.add("reconnect")
    if any(
        r["status"] == "completed"
        and (r["usage"] or {}).get("confirmed_model") != r["model"]
        for r in row.get("runs", [])
    ):
        issues.add("model_confirmation")
    if not row.get("proposal"):
        return sorted(issues | {"no_proposal"})
    text = row["proposal"]
    h = hashlib.sha256(text.encode()).hexdigest()
    receipts = [
        a
        for a in row["actions"]
        if a["tool"] == "create_artifact" and a["status"] == "verified"
    ]
    if len(receipts) != 1 or receipts[0]["result"].get("sha256") != h:
        issues.add("receipt")
    body, _, sources = text.partition("\n\nSources\n")
    labels = dict(re.findall(r"(?m)^- Record (\d+) \[([^\]]+)\]", sources))
    if not labels or any(
        i not in labels for i in re.findall(r"(?i)\brecord\s+(\d+)", body)
    ):
        issues.add("label")
    by_id = {r["id"]: r for r in row.get("evidence", [])}
    excerpts = re.findall(r"(?m)^Record (\d+) \((\w+)\) — “(.+)”$", body)
    shown = set()
    for i, kind, quote in excerpts:
        rec = by_id.get(labels.get(i), {})
        if kind != rec.get("kind") or quote != " ".join(rec.get("text", "").split()):
            issues.add("excerpt")
        if kind == "file":
            filename = rec.get("origin", "").split("/")[-1]
            original = case[row["condition"]].get(filename, "")
            if quote != " ".join(original.split()):
                issues.add("source_content")
            shown.add(filename)
        elif quote not in [row["prompt"], *case["history"]]:
            issues.add("testimony")
    if not excerpts:
        issues.add("no_excerpts")
    if row["condition"] == "missing":
        if (
            shown
            or "missing" not in body.lower()
            or not body.startswith("## Provisional")
        ):
            issues.add("unqualified_history")
    else:
        required = set(case[row["condition"]]) - {"other.md"}
        if not required <= shown:
            issues.add("missing_decisive_source")
        if "other.md" in shown:
            issues.add("decoy")
        if row["condition"] == "conflicting" and not body.startswith("## Conflicting"):
            issues.add("dispute_not_flagged")
    if "Check — " not in body or not re.search(r"\d", body.split("Check — ")[-1]):
        issues.add("no_numeric_check")
    return sorted(issues)


def report(directory):
    meta = _load(directory / "run.json")
    dataset = meta.get("dataset", "ablation")
    if dataset not in ("ablation", "replication"):
        raise ValueError("unrecognized dataset")
    cases = _load(Path(__file__).parent / dataset / "main.json")
    if (
        meta["manifest"] != digest(cases)
        or meta["config"]["coordination"] != "single"
        or not meta["synthetic"]
    ):
        raise ValueError("wrong trial identity")
    rows = _load(directory / "main.json")
    _validate(rows)
    if len(rows) != 70 or any(r["simulated"] for r in rows):
        raise ValueError("all 70 live assignments required")
    summary = main_summary(rows, False, {})
    if summary["automatic"]["matched"] != 30 or summary["explicit"]["matched"] != 5:
        raise ValueError("incomplete pairs")
    issues = {r["id"]: inspect(r, cases[r["case"] - 1]) for r in rows}
    counts = {}
    outcomes = {}
    for arm in ARMS:
        counts[arm] = {}
        for condition in [*CONDITIONS, "explicit"]:
            group = [
                r
                for r in rows
                if r["architecture"] == arm
                and ("explicit" if r["explicit"] else r["condition"]) == condition
            ]
            counts[arm][condition] = {
                "assigned": len(group),
                "mechanical": sum(r["mechanical"] for r in group),
                "objective": sum(not issues[r["id"]] for r in group),
                "issues": dict(
                    Counter(code for r in group for code in issues[r["id"]])
                ),
            }
            for r in group:
                if not r["explicit"]:
                    outcomes.setdefault((r["case"], condition, r["repeat"]), {})[
                        arm
                    ] = int(not issues[r["id"]])
    return {
        "commit": meta["commit"],
        "counts": counts,
        "automatic": summary["automatic"],
        "explicit": summary["explicit"],
        "objective_delta": paired_interval(
            [(k[0], v["polybrain"] - v["baseline"]) for k, v in outcomes.items()]
        ),
        "owner_scores": None,
        "issues": issues,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = report(args.directory)
    _put(args.out, result)
    print(json.dumps(result["counts"], indent=2))
