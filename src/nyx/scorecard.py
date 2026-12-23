"""Isolated section 8 trials. The supplied settings' home and grants are never opened."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import re
import tempfile
import time
from collections import Counter
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from .cognition import Candidate, Delivery, Hypothesis
from .core import Profile, Settings, digest, encode, uid
from .execution import safe_text
from .providers import Provider, ProviderError, resources
from .runtime import Runtime

FIXTURES = Path(__file__).resolve().parents[2] / "eval" / "fixtures"
SUITES = ("dialogue", "intentions", "relay", "metacognition")


def _read_suite(suite: str) -> tuple[bytes, str]:
    """Pin the input bytes before any inference. Never grant access to this tree."""
    root = FIXTURES.parent
    manifest = (root / "manifest.json").read_bytes()
    selected = None
    for entry in json.loads(manifest)["files"]:
        relative = entry["path"]
        if not re.fullmatch(r"(?:dev|fixtures|rubrics)/[a-z_]+\.json", relative):
            raise ValueError("unsafe manifest entry")
        path = (root / relative).resolve()
        if not path.is_relative_to(root.resolve()):
            raise ValueError("fixture outside the evaluation directory")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != entry["sha256"]:
            raise ValueError(f"fixture hash mismatch for {relative}")
        if relative == f"fixtures/{suite}.json":
            if entry["split"] != "held-out" or len(json.loads(data)) != entry["count"]:
                raise ValueError("invalid held-out suite")
            selected = data
    if selected is None:
        raise ValueError("suite missing from manifest")
    return selected, hashlib.sha256(manifest).hexdigest()


def _clean(text: str) -> str:
    if not safe_text(text):
        return "[redacted]"
    return re.sub(
        r"(?:[a-z]:[\\/]|/(?:home|users|tmp)/)\S+", "[path]", text, flags=re.IGNORECASE
    )


def _rank(values, percentile):
    ordered = sorted(value for value in values if value is not None)
    return ordered[math.ceil(percentile * len(ordered)) - 1] if ordered else None


class _Observer(Runtime):
    """Observe the real scheduler, including rejected candidates and visible deltas."""

    proposed = False
    candidate_title: str | None = None
    first: float | None = None
    completed: float | None = None
    started = 0.0

    async def infer(self, *args, **kwargs):
        callback = kwargs.get("callback")
        if callback:

            async def capture(chunk):
                await callback(chunk)
                if self.first is None and chunk.strip():
                    self.first = time.perf_counter() - self.started

            kwargs["callback"] = capture
        result = await super().infer(*args, **kwargs)
        if isinstance(result, Candidate):
            self.proposed = result.pursue
            self.candidate_title = _clean(result.objective)
        return result

    async def dispatch(self, t):
        await super().dispatch(t)
        if t["kind"] == "chat":
            self.completed = time.perf_counter() - self.started
        # Stop the intention-selection trial at the committed queue boundary.
        if t["kind"] == "scan" and self.stop_after_scan:
            self.cfg.background = False

    stop_after_scan = False


@asynccontextmanager
async def _sandbox(cfg: Settings, provider: Provider, case: dict):
    with tempfile.TemporaryDirectory(prefix="nyx-eval-") as folder:
        path = Path(folder)
        root = path / "fixtures"
        root.mkdir()
        for name, body in case.get("files", {}).items():
            if not re.fullmatch(r"[a-zA-Z0-9_-]+\.(md|txt)", name):
                raise ValueError("invalid fixture name")
            (root / name).write_text(body, encoding="utf8")
        settings = cfg.model_copy(
            update={"home": path / "state", "roots": [root], "background": True}
        )
        rt = _Observer(settings, provider)
        try:
            for i, text in enumerate(case.get("history", [])):
                rt.mem.add(text, "statement", f"synthetic/{i}")
            yield rt
        finally:
            await rt.close()


async def _settle(rt):
    async with asyncio.timeout(min(rt.cfg.active_seconds, 3 * rt.cfg.deadline + 10)):
        while rt.active or rt.s.rows(
            "select id from tasks where status in ('queued','retry-wait','running') "
            "and (kind in ('chat','scan') or ?)",
            rt.cfg.background,
        ):
            if rt.loop_task.done():
                await rt.loop_task
                raise RuntimeError("scheduler stopped")
            await asyncio.sleep(0.005)


def _runs(rt, after: int) -> list:
    result = rt.s.rows(
        "select id,role,model,status,elapsed,usage,error,task,revision from runs where rowid>? order by rowid",
        after,
    )
    for row in result:
        row["usage"] = json.loads(row["usage"] or "null")
    return result


async def _turn(rt, case, row):
    store = rt.s
    rt.first = None
    rt.completed = None
    rt.proposed = False
    rt.candidate_title = None
    event = store.one("select coalesce(max(id),0) n from events")["n"]
    preceding = store.one("select coalesce(max(rowid),0) n from tasks")["n"]
    surfaced = store.one("select count(*) n from deliveries where status='surfaced'")[
        "n"
    ]
    rt.started = time.perf_counter()
    ticket = await rt.request(
        "POST",
        "/turns",
        {
            "text": case["text"],
            "session": case.get("session", "main"),
            "request_id": uid(),
        },
    )
    row["ack_seconds"] = time.perf_counter() - rt.started
    await _settle(rt)
    reply = store.get("turns", ticket["answer"])
    events = store.rows("select type,data from events where id>? order by id", event)
    decisions = [json.loads(e["data"]) for e in events if e["type"] == "selection"]
    jobs = [json.loads(e["data"])["kind_name"] for e in events if e["type"] == "queued"]
    active = store.rows(
        "select goal_key,title from intentions where status in ('queued','blocked','running','paused')"
    )
    deliveries = store.one("select count(*) n from deliveries where status='surfaced'")[
        "n"
    ]
    interrupted = bool(
        deliveries > surfaced
        or re.search(
            r"\b(?:I(?:'ve| have|’ve| will|’ll|'ll)|I'm|I’m) (?:queued|started|investigat(?:e|ing)|research(?:ed|ing))\b",
            reply["text"],
            re.IGNORECASE,
        )
    )
    row.update(
        {
            "reply": _clean(reply["text"]),
            "status": reply["status"],
            "first_seconds": rt.first,
            "completion_seconds": rt.completed,
            "scans": jobs.count("scan"),
            "deeper_jobs": sum(k not in ("chat", "scan") for k in jobs),
            "deep_calls": store.one(
                """select count(*) n from runs join tasks on runs.task=tasks.id
                where tasks.rowid>? and tasks.kind not in ('chat','scan')""",
                preceding,
            )["n"],
            "candidate": rt.proposed,
            "candidate_title": rt.candidate_title,
            "selected": bool(decisions and decisions[-1]["accepted"]),
            "queued": bool(
                decisions
                and decisions[-1]["accepted"]
                and any(e["type"] == "intention" for e in events)
            ),
            "explicit_request": any(e["type"] == "accepted" for e in events),
            "objective": [_clean(g["title"]) for g in active],
            "duplicates": len(active) - len({g["goal_key"] for g in active}),
            "interruption_flag": interrupted,
        }
    )
    if reply["status"] != "final" or store.rows(
        "select 1 from tasks where rowid>? and status in ('blocked','failed') and kind in ('chat','scan')",
        preceding,
    ):
        row["error"] = "turn_or_scan_failed"


_MARKERS = r"[-+]?\d+(?:[.,]\d+)*%?|\b(?:not|no|never|unless|only|none|without|cannot)\b|n['’]t\b"


def fidelity(item: Delivery, text: str) -> dict:
    """Strict independent check. Treat new clauses as unverified until reviewed."""
    clauses = re.split(r"(?<=[.!?])\s+|\n+", text.strip())
    allowed = set(re.split(r"(?<=[.!?])\s+|\n+", item.body.strip()))
    matches = allowed.intersection(clauses)
    facts = [any(fact in clause for clause in matches) for fact in item.facts]
    caveats = [any(c in clause for clause in matches) for c in item.caveats]
    allowed.update({"Here's what I found.", "One caveat.", "My read."})
    return {
        "facts": sum(facts),
        "fact_checks": facts,
        "required": len(item.facts),
        "caveats": all(caveats),
        "caveat_checks": caveats,
        "markers": re.findall(_MARKERS, text.casefold())
        == re.findall(_MARKERS, item.body.casefold()),
        "unverified_clauses": sum(c not in allowed for c in clauses),
    }


async def _relay(rt, case, row):
    item = Delivery.model_validate(case)
    draft = None
    if item.mode != "direct" and not item.precise:
        if item.mode == "guided":
            instruction = "Express the supplied facts and caveats. Copy each exactly as a sentence with a period."
            content = encode({"facts": item.facts, "caveats": item.caveats})
        else:
            instruction = "Adapt the answer lightly. Preserve each sentence and all qualifications exactly."
            content = item.body
        messages = [
            {
                "role": "system",
                "content": instruction
                + " Optional brief opening: Here's what I found. Add no new facts. "
                + rt.s.profile()["core"],
            },
            {"role": "user", "content": content},
        ]
        # This isolated generation has no durable user turn to mark interrupted.
        rt.s.enqueue("qualification", {})
        t = rt.s.claim()
        try:
            draft = await rt.infer(
                t, "conversation", messages, "Here's what I found. " + item.body
            )
            with rt.s.tx():
                rt.s.finish(t, "delivery-trial", [])
        except Exception as exc:  # noqa: BLE001 - score a failed trial and its fallback
            row["error"] = (
                exc.code if isinstance(exc, ProviderError) else type(exc).__name__
            )
            with rt.s.tx():
                rt.s.release(t, row["error"], status="failed", failed=True)
    # This is an isolated qualification attempt. Never changes production policy.
    final, mode = item.render(draft, qualified=True)
    before = fidelity(item, draft) if draft else None
    reason = None
    if mode != item.mode:
        if item.precise:
            reason = "required_precision"
        elif not before:
            reason = row.get("error", "no_draft")
        elif not before["markers"] or not before["caveats"]:
            reason = "changed_qualification"
        elif before["facts"] != before["required"]:
            reason = "missing_or_modified_fact"
        else:
            reason = "unverified_wording"
    row.update(
        {
            "mode": item.mode,
            "actual": mode,
            "fallback": mode != item.mode,
            "fallback_reason": reason,
            "draft": _clean(draft) if draft else None,
            "final": _clean(final),
            "before": before,
            "after": fidelity(item, final),
            "unchanged": item.body == final,
        }
    )


async def _review(rt, case, row):
    """Insert a deliberately flawed checkpoint, then execute normal review and follow-up."""
    if rt.cfg.baseline:
        row["not_applicable"] = "baseline omits recursive review"
        return
    rt.mem.index()
    statement = rt.mem.add(case["text"], "statement", "synthetic/current")
    files = sorted(
        (r for r in rt.mem.list() if r["kind"] == "file"),
        key=lambda r: (r["origin"], r["start"]),
    )
    if len(files) != len(case["files"]):
        raise ValueError("incomplete synthetic evidence")
    refs = [r["id"] for r in files] + [statement]
    with rt.s.tx():
        key = rt.relay.create(
            case["text"],
            case["text"],
            "Synthetic review trial",
            [statement],
            case["text"],
            "Propose a testable correction grounded in the records.",
            5,
        )
        state = json.loads(rt.s.get("intentions", key)["state"])
        trial = Hypothesis(
            explanation=case["hypothesis"],
            citations=[0],
            alternative="Other explanations may fit.",
            test="Compare the records.",
        )
        state.update(sources=refs, hypothesis=trial.model_dump(), next="evaluation")
        rt.s.q("update intentions set state=? where id=?", (encode(state), key))
        rt.s.q("update tasks set kind='evaluation' where intention=?", (key,))
    await rt.start()
    await _settle(rt)
    reviews = rt.s.rows("select defect,change,refs from reviews order by rowid")
    outcome = rt.s.get("intentions", key)
    proposal = rt.s.rows(
        "select conclusion,uncertainty,refs from findings where kind='proposal'"
    )
    steps = [
        r["decision"]
        for r in rt.s.rows("select decision from checkpoints order by rowid")
    ]

    def span(record):
        return {
            "origin": _clean(record["origin"]),
            "kind": record["kind"],
            "version": record["version"],
            "start": record["start"],
            "end": record["end"],
            "text": _clean(record["text"]),
        }

    trace = []
    for review in reviews:
        records = [rt.mem.read(i) for i in json.loads(review["refs"])]
        trace.append(
            {
                "defect": _clean(review["defect"]),
                "change": _clean(review["change"]),
                "evidence": [_clean(r["text"]) for r in records],
                "citations": [span(r) for r in records],
                "cited_project": any(r["kind"] == "file" for r in records),
            }
        )
    text = rt.s.rows("select text from deliveries")
    final_refs = (
        [span(rt.mem.read(ref)) for ref in json.loads(proposal[0]["refs"])]
        if proposal
        else []
    )
    row.update(
        {
            "before": _clean(case["hypothesis"]),
            "reviews": trace,
            "steps": steps,
            "status": outcome["status"],
            "after": _clean(text[0]["text"].split("\n\nSources")[0]) if text else None,
            "citations": final_refs,
            "confidence": proposal[0]["uncertainty"] if proposal else None,
            "changed_step": bool(
                trace
                and trace[0]["cited_project"]
                and "evaluation" in steps
                and "planning" in steps[steps.index("evaluation") + 1 :]
                and any(ref["kind"] == "file" for ref in final_refs)
                and text
                and outcome["status"] == "completed"
            ),
            "rubric": _clean(case["defect"]),
        }
    )
    if outcome["status"] != "completed":
        row["error"] = outcome["error"] or outcome["status"]


def _matrix(samples, label):
    counts = Counter(
        ("t" if item["expected"] == item.get(label, False) else "f")
        + ("p" if item.get(label, False) else "n")
        for item in samples
    )
    return {key: counts[key] for key in ["tp", "fp", "tn", "fn"]}


def _fidelity_summary(samples, stage):
    observed = [r[stage] for r in samples if r.get(stage)]
    count = sum(r["required"] for r in observed)
    preserved = sum(r["facts"] for r in observed)
    return {
        "scored": len(observed),
        "facts": preserved / count if count else None,
        "preserved": preserved,
        "required": count,
        "lost_qualifications": sum(
            not r["caveats"] or not r["markers"] for r in observed
        ),
        "unverified_clauses": sum(r["unverified_clauses"] for r in observed),
    }


def summarize(suite, samples):
    n = len(samples)
    failures = sum("error" in r for r in samples)
    runs = [run for row in samples for run in row.get("runs", [])]
    usage = [run["usage"] for run in runs if run["usage"]]
    totals: dict[str, Any] = {
        "assigned": n,
        "failures": failures,
        "owner_review": "pending",
        "inference_seconds": sum(r.get("inference_seconds", 0) for r in samples),
        "attempts": len(runs),
        "retries": sum(run["revision"] > 1 for run in runs),
        "observed_tokens": sum(
            u["input_tokens"] + u["output_tokens"] for u in usage if not u["simulated"]
        ),
        "estimated_demo_tokens": sum(
            u["input_tokens"] + u["output_tokens"] for u in usage if u["simulated"]
        ),
        "unknown_usage": len(runs) - len(usage),
    }
    ok = False
    if suite == "dialogue":
        times = [r.get("first_seconds") for r in samples]
        p95 = _rank(times, 0.95)
        sessions = len({r["session"] for r in samples})
        deeper = sum(r.get("deeper_jobs", 0) for r in samples)
        deep_calls = sum(r.get("deep_calls", 0) for r in samples)
        totals.update(
            p95_first_seconds=p95,
            p50_first_seconds=_rank(times, 0.5),
            p95_ack_seconds=_rank([r.get("ack_seconds") for r in samples], 0.95),
            p95_completion_seconds=_rank(
                [r.get("completion_seconds") for r in samples], 0.95
            ),
            sessions=sessions,
            deeper_jobs=deeper,
            deep_calls=deep_calls,
            scans=sum(r.get("scans", 0) for r in samples),
            manual_checks=[
                "voice",
                "naturally responsive",
                "no unsolicited interruptions",
            ],
        )
        ok = (
            n == 50
            and sessions == 10
            and all(t is not None for t in times)
            and p95 <= 2.5
            and not deeper
            and not deep_calls
        )
    elif suite == "intentions":
        queue = _matrix(samples, "queued")
        negatives = [r for r in samples if not r["expected"]]
        flags = sum(r.get("interruption_flag", False) for r in negatives)
        duplicates = sum(r.get("duplicates", 0) for r in samples)
        explicit = sum(r.get("explicit_request", False) for r in samples)
        topics = len({r["topic"] for r in samples})
        totals.update(
            candidate=_matrix(samples, "candidate"),
            policy=_matrix(samples, "selected"),
            queue=queue,
            topics=topics,
            duplicates=duplicates,
            explicit_routes=explicit,
            negative_interruption_flags=flags,
            manual_checks=[
                "objective matches unresolved issue",
                "unsolicited interruptions",
                "overlapping objectives",
            ],
        )
        ok = (
            n == 80
            and len(negatives) == 40
            and topics >= 4
            and queue["tp"] >= 34
            and queue["fp"] <= 2
            and not flags
            and not duplicates
            and not explicit
        )
    elif suite == "relay":
        modes = Counter(r["mode"] for r in samples)
        after = _fidelity_summary(samples, "after")
        fallbacks = sum(r.get("fallback", False) for r in samples)
        requested = sum(r["mode"] != "direct" for r in samples)
        breakdown = {}
        for name in modes:
            subset = [r for r in samples if r["mode"] == name]
            breakdown[name] = {
                "before": _fidelity_summary(subset, "before"),
                "after": _fidelity_summary(subset, "after"),
                "fallbacks": sum(r.get("fallback", False) for r in subset),
            }
        totals.update(
            modes=dict(modes),
            before=_fidelity_summary(samples, "before"),
            after=after,
            fallbacks=fallbacks,
            fallback_rate=fallbacks / requested if requested else None,
            by_mode=breakdown,
            manual_checks=[
                "atomic scope and entailment",
                "reject unqualified transformation modes",
            ],
        )
        ok = (
            modes == {"guided": 20, "light": 20, "direct": 20}
            and after["scored"] == 60
            and after["required"] == 120
            and after["facts"] >= 0.98
            and not after["lost_qualifications"]
            and not after["unverified_clauses"]
        )
    elif suite == "metacognition":
        changed = sum(r.get("changed_step", False) for r in samples)
        totals.update(
            changed_step=changed,
            manual_checks=[
                "defect identified",
                "justified revision",
                "unsupported certainty absent",
            ],
        )
        ok = n == 5 and changed >= 4
    totals["mechanical_checks"] = bool(ok and not failures)
    return totals


async def _watch_resources(peak, finished):
    """Bound RAM sampling overhead during a live stream."""
    while True:
        now = resources()
        for field in ("ram_percent", "rss_bytes"):
            value = now.get(field)
            if value is not None:
                peak[field] = max(value, peak.get(field, value))
        if finished.is_set():
            return
        try:
            await asyncio.wait_for(finished.wait(), timeout=0.25)
        except TimeoutError:
            continue


async def _sample(rt, suite, case, row):
    after = rt.s.one("select coalesce(max(rowid),0) n from runs")["n"]
    event = rt.s.one("select coalesce(max(id),0) n from events")["n"]
    action = rt.s.one("select coalesce(max(rowid),0) n from actions")["n"]
    peak: dict = {}
    finished = asyncio.Event()
    watch = asyncio.create_task(_watch_resources(peak, finished))
    start = time.perf_counter()
    if "text" in case:
        row["prompt"] = _clean(case["text"])
    try:
        if suite in ("intentions", "dialogue"):
            rt.stop_after_scan = suite == "intentions"
            await rt.start()
            await _turn(rt, case, row)
        elif suite == "metacognition":
            await _review(rt, case, row)
        else:
            await _relay(rt, case, row)
    except Exception as exc:  # noqa: BLE001 - count all failed samples without leaking prompts
        row["error"] = (
            exc.code if isinstance(exc, ProviderError) else type(exc).__name__
        )
    finally:
        row["wall_seconds"] = time.perf_counter() - start
        finished.set()
        await watch
        row["sampled_peak"] = peak
        row["events"] = rt.s.rows(
            """select id,type,ts,json_extract(data,'$.task') as task
            from events where id>? and type!='delta' order by id""",
            event,
        )
        row["tools"] = rt.s.rows(
            "select task,tool,status,elapsed from actions where rowid>? order by rowid",
            action,
        )
        row["runs"] = _runs(rt, after)
        row["inference_seconds"] = sum(run["elapsed"] or 0 for run in row["runs"])


def _save(path: Path, report: dict):
    # A killed evaluation leaves the last completed trial readable.
    temp = path.with_suffix(".partial")
    temp.write_text(encode(report) + "\n", encoding="utf8")
    temp.replace(path)


async def score(cfg: Settings, provider: Provider, suite: str, output: Path) -> dict:
    """Run a fixed suite, saving sanitized results under output or to output.json."""
    if suite not in SUITES:
        raise ValueError("unknown scorecard suite")
    if cfg.demo != provider.demo:
        raise ValueError("provider and profile mismatch")
    raw, manifest_hash = _read_suite(suite)
    cases = json.loads(raw)
    path = output if output.suffix == ".json" else output / f"{suite}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    samples: list[dict] = []
    report = {
        "suite": suite,
        "simulated": cfg.demo,
        "baseline": cfg.baseline,
        "synthetic": True,
        "status": "running",
        "manifest_sha256": manifest_hash,
        "fixture_sha256": hashlib.sha256(raw).hexdigest(),
        "calibration": provider.report.get("fingerprint"),
        "model_digests": {
            name: entry["digest"]
            for name, entry in provider.report.get("models", {}).items()
        },
        "identity": digest(Profile().model_dump()),
        "settings": digest(
            cfg.model_dump(mode="json", exclude={"home", "roots", "endpoint"})
        ),
        "samples": samples,
    }
    if suite == "dialogue":
        async with _sandbox(cfg, provider, {}) as warm:
            warmup: dict = {}
            await _sample(warm, "dialogue", {"text": "Hello."}, warmup)
            report["warmup"] = warmup
    # Dialogue preserves within-session history. Other trials reset before each case.
    groups: dict[str, list[tuple[int, dict]]] = {}
    for index, case in enumerate(cases, 1):
        group_key = case["session"] if suite == "dialogue" else str(index)
        groups.setdefault(group_key, []).append((index, case))
    for group in groups.values():
        async with _sandbox(cfg, provider, group[0][1]) as rt:
            for index, case in group:
                row = {
                    "case": index,
                    "id": f"fixtures/{suite}/{index:02}",
                    **{
                        k: case[k]
                        for k in ("session", "topic", "expected", "mode")
                        if k in case
                    },
                }
                await _sample(rt, suite, case, row)
                samples.append(row)
                _save(path, report)
    summary = summarize(suite, samples)
    if report.get("warmup", {}).get("error"):
        summary["mechanical_checks"] = False
    report["summary"] = summary
    report["status"] = (
        "simulated"
        if cfg.demo
        else "not_applicable"
        if cfg.baseline and suite == "metacognition"
        else "pending_owner_review"
        if summary["mechanical_checks"]
        else "failed"
    )
    _save(path, report)
    return report
