"""Audit a local evaluation snapshot without opening a runtime or an owner profile.

uv run python eval/audit.py REPORT --out DESTINATION [--dev]
"""

from __future__ import annotations

import argparse
import json
import math
import re
from collections import Counter, defaultdict
from itertools import product
from pathlib import Path

from nyx.review import ARMS, CONDITIONS, paired_interval

SIZES = {
    "dialogue": 50,
    "intentions": 80,
    "relay": 60,
    "metacognition": 5,
    "responsiveness": 50,
    "replacement": 3,
}
ROLES = (
    "conversation",
    "reasoning",
    "research",
    "planning",
    "reflection",
    "evaluation",
)
STAGES = ("research", "reasoning", "evaluation", "planning", "publish")
ERRORS = (
    "TimeoutError",
    "ValueError",
    "RuntimeError",
    "PermissionError",
    "OSError",
    "LookupError",
    "ValidationError",
    "ProviderError",
    "CancelledError",
    "Limit",
    "unavailable",
    "invalid",
    "timeout",
    "invalid_response",
    "blocked",
    "restart",
    "interrupted",
    "stalled",
    "quarantined",
    "turn_or_scan_failed",
    "no progress",
    "review blocked",
    "step allowance",
    "daily allowance",
    "missing evidence",
    "reasoning_checkpoint_missing",
    "replacement_ineligible",
    "hypothesis_missing",
)


def objects(value):
    return [r for r in value if isinstance(r, dict)] if isinstance(value, list) else []


def mapping(value):
    return value if isinstance(value, dict) else {}


def identifier(value):
    return value if isinstance(value, str) and value.strip() else None


def number(value):
    return value if type(value) in (int, float) and 0 <= value <= 1e30 else None


def latency(rows, key):
    times = sorted(t for r in rows if (t := number(r.get(key))) is not None)
    return {
        "n": len(times),
        "unknown": len(rows) - len(times),
        "p50": times[math.ceil(len(times) / 2) - 1] if times else None,
        "p95": times[math.ceil(len(times) * 0.95) - 1] if times else None,
    }


def errors(rows):
    # Never echo raw exception messages, identifiers, model tags or transcript text.
    return dict(
        Counter(
            r["error"] if r["error"] in ERRORS else "other"
            for r in rows
            if r.get("error")
        )
    )


def tokens(run):
    usage = mapping(run.get("usage"))
    values = [usage.get(k) for k in ("input_tokens", "output_tokens")]
    if all(type(t) is int and number(t) is not None for t in values):
        return sum(values)
    return None


def attempts(rows, aliases):
    runs = [run for r in rows for run in objects(r.get("runs"))]
    models = defaultdict(list)
    for run in runs:
        name = identifier(run.get("model"))
        label = (
            aliases.setdefault(name, f"model-{len(aliases) + 1}") if name else "unknown"
        )
        models[label].append(run)
    result = {}
    for name, group in [("all", runs), *models.items()]:
        known = [t for run in group if (t := tokens(run)) is not None]
        result[name] = {
            "attempts": len(group),
            "status": dict(
                Counter(
                    r["status"]
                    if r.get("status")
                    in ("completed", "failed", "interrupted", "running")
                    else "unknown"
                    for r in group
                )
            ),
            "roles": dict(
                Counter(r["role"] if r.get("role") in ROLES else "other" for r in group)
            ),
            "retries": sum((number(r.get("revision")) or 0) > 1 for r in group),
            "errors": errors(group),
            "elapsed_seconds": latency(group, "elapsed"),
            "provider_first_seconds": latency(
                [mapping(r.get("usage")) for r in group], "first_seconds"
            ),
            "recorded_seconds": sum(number(r.get("elapsed")) or 0 for r in group),
            "recorded_tokens": sum(known),
            "unknown_usage": len(group) - len(known),
        }
    return result


def refs(row):
    values = row.get("refs")
    return {identifier(v) for v in values} if isinstance(values, list) else set()


def evidence(row):
    """Only delivery evidence is exported. Earlier searches can span other records."""
    records = objects(row.get("evidence"))
    sources = {identifier(r.get("id")): r for r in records}
    sources.pop(None, None)
    valid = {
        k
        for k, r in sources.items()
        if identifier(r.get("version"))
        and identifier(r.get("text"))
        and type(r.get("start")) is int
        and r["start"] >= 0
        and type(r.get("end")) is int
        and r["end"] == r["start"] + len(r["text"])
    }
    proposal = identifier(row.get("proposal")) or ""
    citations = re.findall(
        r"(?m)^- Record \d+ \[([^\]\r\n]+)\]", proposal.partition("\n\nSources\n")[2]
    )
    cited = set(citations)
    findings = objects(row.get("findings"))
    plans = [f for f in findings if f.get("kind") == "proposal"]
    files = {k for k in valid if sources[k].get("kind") == "file"}
    history = {
        k for k in valid if str(sources[k].get("origin")).startswith("synthetic/")
    }
    return {
        "records": len(records),
        "valid_spans": len(valid),
        "duplicate_or_missing_ids": len(records) - len(sources),
        "files": len(files),
        "cited_files": len(files & cited),
        "cited_history": len(history & cited),
        "distinct_cited_files": len(
            {identifier(sources[k].get("origin")) for k in files & cited} - {None}
        ),
        "citations": len(citations),
        "unresolved": len(cited - valid),
        "proposal_refs_match": bool(
            cited
            and len(citations) == len(cited)
            and cited <= valid
            and len(plans) == 1
            and refs(plans[0]) == cited
            and len(records) == len(sources) == len(valid)
        ),
        "findings_with_spans": sum(
            bool(refs(f)) and refs(f) <= valid
            for f in findings
            if f.get("kind") != "proposal"
        ),
        "confidence": plans[0]["uncertainty"]
        if len(plans) == 1
        and plans[0].get("uncertainty") in ("supported", "provisional", "conflicting")
        else "unknown",
        "refs_outside_delivery": {
            name: len(
                {ref for item in objects(row.get(name)) for ref in refs(item)} - valid
            )
            for name in ("steps", "findings", "actions", "reviews")
        },
    }


def trial(row):
    events = objects(row.get("events"))
    runs = objects(row.get("runs"))
    steps = objects(row.get("steps"))
    decisions = [s["decision"] for s in steps if s.get("decision") in STAGES]
    signals = [mapping(e.get("data")) for e in events if e.get("type") == "preempt"]
    targets = {identifier(s.get("task")) for s in signals} - {None}
    interrupted, resumed = set(), set()
    for run in runs:
        task = identifier(run.get("task"))
        if task in targets and run.get("status") == "interrupted":
            interrupted.add(task)
        elif task in interrupted and run.get("status") == "completed":
            resumed.add(task)
    committed = {
        identifier(s.get("task")) for s in steps if s.get("decision") in STAGES
    }
    run_ids = {identifier(r.get("id")) for r in runs} - {None}
    referenced = {
        identifier(mapping(e.get("data")).get("run"))
        for e in events
        if e.get("type") in ("run", "run_end")
    }
    required = (
        ("research", "planning", "publish")
        if row["architecture"] == "baseline"
        else STAGES
    )
    spans = evidence(row)
    checks = {
        "mechanical": row.get("mechanical") is True,
        "identity_retained": row.get("identity_retained") is True,
        "surfaced": row.get("surfaced") is True,
        "one_delivery": row.get("one_delivery") is True,
        "unrelated_final": row.get("unrelated") == "final",
        "preempt_signal": bool(targets),
        "interrupted": bool(interrupted),
        "resumed_and_committed": bool(resumed & committed),
        "stages": set(required) <= set(decisions),
        "proposal_refs_match": spans["proposal_refs_match"],
        "run_ids": bool(runs) and len(run_ids) == len(runs) and referenced == run_ids,
    }
    if row["repeat"] == 2:
        checks["restart_checkpoint"] = (
            row.get("restart_checkpoint") is True and "research" in decisions
        )
    issues = [k for k, ok in checks.items() if not ok]
    elapsed = number(row.get("inference_seconds"))
    trace_present = isinstance(row.get("runs"), list) and len(row["runs"]) == len(runs)
    if (
        not trace_present
        or elapsed is None
        or any(number(r.get("elapsed")) is None for r in runs)
        or not math.isclose(elapsed, sum(r["elapsed"] for r in runs), abs_tol=1e-6)
    ):
        issues.append("incomplete_inference_time")
        elapsed = None
    if row.get("error"):
        issues.append("trial_error")
    amounts = [tokens(r) for r in runs]
    return {
        **{
            k: row[k]
            for k in ("case", "architecture", "condition", "repeat", "explicit")
        },
        "checks": checks,
        "issues": issues,
        "evidence": spans,
        "errors": errors([row, *objects(row.get("errors"))]),
        "attempts": len(runs),
        "run_errors": errors(runs),
        "distinct_advances": len(committed - {None}),
        "stages": decisions,
        "reviews": len(objects(row.get("reviews"))),
        "selected": any(
            e.get("type") == "selection"
            and mapping(e.get("data")).get("accepted") is True
            for e in events
        ),
        "proposal": bool(identifier(row.get("proposal"))),
        "signal_seconds": latency(signals, "elapsed"),
        "unrelated_seconds": number(row.get("unrelated_latency")),
        "wall_seconds": number(row.get("wall_seconds")),
        "inference_seconds": elapsed,
        "tokens": sum(amounts) if None not in amounts and trace_present else None,
    }


def paired(rows, expected):
    pairs: dict[tuple, dict] = defaultdict(dict)
    for r in rows:
        pairs[r["case"], r["condition"], r["repeat"]][r["architecture"]] = r
    matched = [(p["baseline"], p["polybrain"]) for p in pairs.values() if len(p) == 2]
    result = {
        "expected": expected,
        "matched": len(matched),
        "unmatched": len(pairs) - len(matched),
    }
    for metric in ("inference_seconds", "wall_seconds", "unrelated_seconds", "tokens"):
        points = [
            (a["case"], a[metric], b[metric])
            for a, b in matched
            if a[metric] is not None and b[metric] is not None
        ]
        base = sum(a for _, a, _ in points)
        poly = sum(b for _, _, b in points)
        result[metric] = {
            "baseline_mean": base / len(points) if points else None,
            "polybrain_mean": poly / len(points) if points else None,
            "ratio": poly / base if base else None,
            "delta": paired_interval([(case, b - a) for case, a, b in points]),
        }
        if metric == "inference_seconds" and expected == 30:
            result[metric]["within_1_5x"] = (
                poly <= 1.5 * base if len(points) == expected and base > 0 else None
            )
    return result


def main_summary(rows, dev, aliases):
    design = {
        f"{arm}-{case}-{condition}-{rep}-{'asked' if explicit else 'auto'}": (
            arm,
            case,
            condition,
            rep,
            explicit,
        )
        for arm, case, condition, rep, explicit in product(
            ARMS, range(1, 6), CONDITIONS, (1, 2), (False, True)
        )
        if (not explicit or (rep == 1 and condition == "complete"))
        and (
            not dev
            or (
                arm == "polybrain"
                and case == 1
                and not explicit
                and (rep == 1 or condition == "complete")
            )
        )
    }
    ids = Counter(identifier(r.get("id")) for r in rows)
    selected = [
        r
        for r in rows
        if (
            type(r.get("case")) is int
            and type(r.get("repeat")) is int
            and type(r.get("explicit")) is bool
            and (key := identifier(r.get("id"))) in design
            and ids[key] == 1
            and design[key]
            == tuple(
                r.get(k)
                for k in ("architecture", "case", "condition", "repeat", "explicit")
            )
        )
    ]
    details = [trial(r) for r in selected]
    auto = [r for r in details if not r["explicit"]]
    groups = []
    for arm, cond in product(ARMS, CONDITIONS):
        subset = [
            r for r in auto if r["architecture"] == arm and r["condition"] == cond
        ]
        if not subset:
            continue
        groups.append(
            {
                "architecture": arm,
                "condition": cond,
                "observed": len(subset),
                **{
                    key: sum(r["checks"].get(key, False) for r in subset)
                    for key in (
                        "mechanical",
                        "proposal_refs_match",
                        "preempt_signal",
                        "interrupted",
                        "resumed_and_committed",
                        "restart_checkpoint",
                        "one_delivery",
                    )
                },
                "restart_expected": sum(r["repeat"] == 2 for r in subset),
                "proposals": sum(r["proposal"] for r in subset),
                "selected": sum(r["selected"] for r in subset),
                "with_history_citations": sum(
                    r["evidence"]["cited_history"] > 0 for r in subset
                ),
                "confidence": dict(
                    Counter(r["evidence"]["confidence"] for r in subset)
                ),
                "with_three_advances_and_two_linked_findings": sum(
                    r["distinct_advances"] >= 3
                    and r["evidence"]["findings_with_spans"] >= 2
                    for r in subset
                ),
                "with_file_citations": sum(
                    r["evidence"]["cited_files"] > 0 for r in subset
                ),
                "with_multiple_file_citations": sum(
                    r["evidence"]["distinct_cited_files"] >= 2 for r in subset
                ),
                "inference_seconds": latency(subset, "inference_seconds"),
                "wall_seconds": latency(subset, "wall_seconds"),
                "unrelated_seconds": latency(subset, "unrelated_seconds"),
            }
        )
    return {
        "expected": len(design),
        "rows": len(rows),
        "valid_assignments": len(details),
        "invalid_or_duplicate_rows": len(rows) - len(details),
        "missing": sorted(set(design) - {r["id"] for r in selected}),
        "models": attempts(rows, aliases),
        "conditions": groups,
        "issues": dict(Counter(i for r in details for i in r["issues"])),
        "automatic": paired(auto, 30) if not dev else None,
        "explicit": paired([r for r in details if r["explicit"]], 5)
        if not dev
        else None,
        "trials": details,
    }


def suite_summary(name, data, aliases):
    size = SIZES[name]
    rows = objects(data.get("samples"))
    field = "repeat" if name == "replacement" else "case"
    ids = Counter(r[field] for r in rows if type(r.get(field)) is int)
    indexed = [
        r
        for r in rows
        if type(r.get(field)) is int
        and 1 <= r[field] <= size
        and ids[r[field]] == 1
        and (
            name in ("replacement", "responsiveness")
            or r.get("id") == f"fixtures/{name}/{r[field]:02}"
        )
    ]
    summary = mapping(data.get("summary"))
    reported = summary.get(
        "passed" if name == "responsiveness" else "mechanical_checks"
    )
    result = {
        "expected": size,
        "observed": len(rows),
        "invalid_or_duplicate_rows": len(rows) - len(indexed),
        "missing": sorted(set(range(1, size + 1)) - {r[field] for r in indexed}),
        "errors": errors(rows),
        "error_cases": [r[field] for r in indexed if r.get("error")],
        "reported_mechanical": reported if type(reported) is bool else None,
        "models": attempts(rows, aliases),
        "missing_run_traces": sum(not isinstance(r.get("runs"), list) for r in rows),
        "wall_seconds": latency(rows, "wall_seconds"),
    }
    if name in ("dialogue", "responsiveness"):
        warmup = mapping(data.get("warmup"))
        result["warmup"] = {
            "observed": bool(warmup),
            "errors": errors([warmup]),
            "models": attempts([warmup], aliases),
            "first_seconds": number(
                warmup.get("idle" if name == "responsiveness" else "first_seconds")
            ),
        }
    if name == "dialogue":
        result["timing"] = {
            k: latency(rows, k)
            for k in ("first_seconds", "completion_seconds", "ack_seconds")
        }
        for key in ("scans", "deeper_jobs", "deep_calls"):
            result[key] = sum(number(r.get(key)) or 0 for r in rows)
        result["sessions"] = len({identifier(r.get("session")) for r in rows} - {None})
    if name == "responsiveness":
        timing = {
            k: latency(rows, k)
            for k in (
                "idle",
                "loaded",
                "signal",
                "idle_completion",
                "loaded_completion",
            )
        }
        result["timing"] = timing
        result["recovered"] = sum(r.get("recovered") is True for r in rows)
        result["incomplete_cases"] = [
            r[field]
            for r in indexed
            if r.get("recovered") is not True
            or any(number(r.get(k)) is None for k in ("idle", "loaded", "signal"))
        ]
        if len(indexed) == size == len(rows) and not result["incomplete_cases"]:
            result["timing_within_limits"] = timing["signal"]["p95"] <= 0.25 and timing[
                "loaded"
            ]["p95"] <= min(4, 1.5 * timing["idle"]["p95"])
    if name == "intentions":
        for route in ("candidate", "selected", "queued"):
            result[route] = dict(
                Counter(
                    ("t" if r.get(route) is r["expected"] else "f")
                    + ("p" if r.get(route) else "n")
                    if type(r.get("expected")) is bool and type(r.get(route)) is bool
                    else "unknown"
                    for r in rows
                )
            )
        result["duplicates"] = sum(number(r.get("duplicates")) or 0 for r in rows)
        result["negative_flags"] = sum(
            r.get("expected") is False and r.get("interruption_flag") is True
            for r in rows
        )
    if name == "relay":
        for stage in ("before", "after"):
            checks = [r[stage] for r in rows if isinstance(r.get(stage), dict)]
            result[stage] = {
                "scored": len(checks),
                **{
                    k: sum(number(c.get(k)) or 0 for c in checks)
                    for k in ("facts", "required", "unverified_clauses")
                },
                "qualification_losses": sum(
                    c.get("caveats") is not True or c.get("markers") is not True
                    for c in checks
                ),
            }
        result["fallbacks"] = sum(r.get("fallback") is True for r in rows)
        result["requested_changes"] = sum(
            r.get("mode") in ("guided", "light") for r in rows
        )
    if name == "metacognition":
        result["changed_step"] = sum(r.get("changed_step") is True for r in rows)
        result["with_project_citations"] = sum(
            any(c.get("kind") == "file" for c in objects(r.get("citations")))
            for r in rows
        )
    if name == "replacement":
        result["passed"] = sum(r.get("passed") is True for r in rows)
        outage = mapping(data.get("outage"))
        result["outage"] = {
            "observed": bool(outage),
            "errors": errors([outage]),
            "models": attempts([outage], aliases),
            **{
                k: outage.get(k) if type(outage.get(k)) is bool else None
                for k in ("passed", "honest_failure", "recovered")
            },
        }
    return result


def read_reports(directory):
    files, reports = {}, {}
    for name in ("run", "main", *SIZES, "idle", "summary"):
        path = directory / f"{name}.json"
        if not path.is_file():
            files[name] = "missing"
            continue
        try:
            if path.is_symlink():
                raise ValueError
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            if name == "main":
                rows = data
            elif not isinstance(data, dict):
                raise ValueError
            elif name in SIZES:
                rows = data.get("samples")
                if data.get("suite", name) != name:
                    raise ValueError
            else:
                rows = []
            if not isinstance(rows, list) or len(objects(rows)) != len(rows):
                raise ValueError
            reports[name] = data
            files[name] = "read"
        except (ValueError, OSError, RecursionError):
            files[name] = "unreadable"
    return reports, files


def audit(directory: Path, dev=False):
    reports, files = read_reports(directory)
    dev = dev or "dev" in reports.get("summary", {})
    metadata = reports.get("run", {})
    config = mapping(metadata.get("config"))
    modes = [config.get("demo"), mapping(metadata.get("calibration")).get("demo")]
    if config.get("profile") in ("demo", "live"):
        modes.append(config["profile"] == "demo")
    rows = list(reports.get("main", []))
    for name in SIZES:
        report = reports.get(name, {})
        modes.append(report.get("simulated"))
        rows.extend(report.get("samples", []))
        rows.extend(mapping(report.get(k)) for k in ("warmup", "outage") if k in report)
    modes.extend(r.get("simulated") for r in rows)
    runs = [run for r in rows for run in objects(r.get("runs"))]
    modes.extend(mapping(run.get("usage")).get("simulated") for run in runs)
    labels = {v for v in modes if type(v) is bool}
    result = {
        "mode": "mixed"
        if len(labels) > 1
        else "simulated"
        if labels == {True}
        else "live"
        if labels == {False}
        else "unknown",
        "development": dev,
        "files": files,
        "owner_review": "required",
        "monetary_cost": None,
    }
    if len(labels) > 1:
        return result
    aliases: dict[str, str] = {}
    result["main"] = main_summary(reports.get("main", []), dev, aliases)
    result["suites"] = {
        name: suite_summary(name, reports[name], aliases)
        for name in SIZES
        if name in reports
    }
    result["all_recorded_runs"] = attempts(rows, aliases)
    if "idle" in reports:
        idle = reports["idle"]
        seconds = number(idle.get("elapsed"))
        count = number(idle.get("runs"))
        alive = (
            idle.get("scheduler_alive")
            if type(idle.get("scheduler_alive")) is bool
            else None
        )
        result["idle"] = {
            "seconds": seconds,
            "runs": count,
            "scheduler_alive": alive,
            "observed_600s_without_inference": seconds is not None
            and seconds >= 600
            and count == 0
            and alive is True,
        }
    return result


def fmt(value):
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.3f}"
    return str(value)


def markdown(report):
    lines = [
        f"# NYX mechanical audit ({report['mode']})",
        "",
        "**Owner review required.** Verify voice, usefulness, historical claims and citation support before deciding on the architecture.",
        "",
    ]
    for state in ("missing", "unreadable"):
        names = [f"{k}.json" for k, v in report["files"].items() if v == state]
        if names:
            lines.append(f"- {state.title()} files include " + ", ".join(names) + ".")
    if report["mode"] == "mixed":
        return "\n".join(
            lines + ["", "Conflicting simulation labels prevent aggregation.", ""]
        )
    main = report["main"]
    lines.extend(
        [
            "",
            "## Model attempts",
            "",
            "Includes recorded warmups and recovery probes. Unknown usage is excluded from token totals. Monetary cost is unknown.",
            "",
            "| Model | Attempts | Completed | Failed | Interrupted | p50 s | p95 s | Tokens | Unknown usage |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for model, runs in report["all_recorded_runs"].items():
        latency_data = runs["elapsed_seconds"]
        values = [
            model,
            runs["attempts"],
            *[runs["status"].get(k, 0) for k in ("completed", "failed", "interrupted")],
            latency_data["p50"],
            latency_data["p95"],
            runs["recorded_tokens"],
            runs["unknown_usage"],
        ]
        lines.append("| " + " | ".join(map(fmt, values)) + " |")
    lines.extend(
        [
            "",
            "## Development trials"
            if report["development"]
            else "## Paired experiment",
            "",
            (
                f"{main['valid_assignments']}/{main['expected']} assignments recorded. "
                f"{main['invalid_or_duplicate_rows']} invalid or duplicate rows excluded from comparisons."
            ),
            "",
            "Automatic trials only. Citation links compare proposal IDs with exported spans. Recovery requires a matching interrupted run, retry and checkpoint.",
            "",
            "| Arm | Condition | Trials | Mechanical | Linked | Cited files¹ | Signalled | Recovered | Restart checkpoint |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for r in main["conditions"]:
        lines.append(
            f"| {r['architecture']} | {r['condition']} | {r['observed']} | {r['mechanical']} | {r['proposal_refs_match']} | "
            f"{r['with_file_citations']} | {r['preempt_signal']} | {r['resumed_and_committed']} | "
            + (
                f"{r['restart_checkpoint']}/{r['restart_expected']} |"
                if r["restart_expected"]
                else "— |"
            )
        )
    lines.extend(
        [
            "",
            "¹ Counts trials citing at least one file. Earlier searches can include records outside the exported delivery.",
        ]
    )
    if main["issues"]:
        lines.extend(
            [
                "",
                "Trial diagnostics include "
                + ", ".join(f"{k} ({v})" for k, v in main["issues"].items())
                + ".",
            ]
        )
    if not report["development"]:
        lines.extend(
            [
                "",
                "Matched means include measured failures. Deltas subtract baseline from Polybrain. Missing metrics exclude both sides for that metric.",
                "",
                "| Subset | Metric | Pairs | Baseline | Polybrain | Delta | Ratio |",
                "|---|---|---:|---:|---:|---:|---:|",
            ]
        )
        for subset in ("automatic", "explicit"):
            for metric in (
                "inference_seconds",
                "wall_seconds",
                "unrelated_seconds",
                "tokens",
            ):
                m = main[subset][metric]
                lines.append(
                    f"| {subset} | {metric} | {m['delta']['n']}/{main[subset]['expected']} | "
                    f"{fmt(m['baseline_mean'])} | {fmt(m['polybrain_mean'])} | {fmt(m['delta']['mean'])} | {fmt(m['ratio'])} |"
                )
        cost = main["automatic"]["inference_seconds"]["within_1_5x"]
        verdict = (
            "pending" if cost is None else "within limit" if cost else "over limit"
        )
        lines.extend(
            ["", f"Automatic inference time against the 1.5× limit is {verdict}."]
        )
    if report["suites"] or "idle" in report:
        lines.extend(["", "## Other measurements", ""])
    for name, suite in report["suites"].items():
        status = fmt(suite["reported_mechanical"])
        extra = ", ".join(
            f"{k} p95 {fmt(v['p95'])} s" for k, v in suite.get("timing", {}).items()
        )
        lines.append(
            f"- {name} recorded {suite['observed']}/{suite['expected']} with {sum(suite['errors'].values())} errors. "
            f"Reported mechanical result {status}. " + extra
        )
    if "idle" in report:
        r = report["idle"]
        lines.append(
            f"- Idle monitoring recorded {fmt(r['runs'])} attempts in {fmt(r['seconds'])} s. Scheduler alive {fmt(r['scheduler_alive'])}."
        )
    lines.extend(
        [
            "",
            "See audit.json for individual diagnostics, missing assignments and scenario bootstrap intervals.",
            "",
        ]
    )
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument(
        "--dev",
        action="store_true",
        help="Use the four-case development design for an unfinished experiment.",
    )
    args = parser.parse_args()
    if not args.report.is_dir():
        parser.error("Report directory does not exist")
    report = audit(args.report, args.dev)
    args.out.mkdir(parents=True, exist_ok=True)
    for filename, body in (
        ("audit.json", json.dumps(report, indent=2, allow_nan=False) + "\n"),
        ("audit.md", markdown(report)),
    ):
        path = args.out / filename
        if path.is_symlink():
            parser.error("Refusing linked output")
        path.write_text(body, encoding="utf8")


if __name__ == "__main__":
    main()
