"""Synthetic-only end-to-end trials. No live-profile messages or grants are used."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import multiprocessing
import subprocess
import tempfile
import time
from pathlib import Path

from .cli import save
from .core import digest, uid
from .resilience import replacement
from .runtime import Runtime, adapter

ROOT = Path(__file__).resolve().parents[2] / "eval"


def fixtures():
    manifest = json.loads((ROOT / "manifest.json").read_text("utf8"))
    for file in manifest["files"]:
        if (
            hashlib.sha256((ROOT / file["path"]).read_bytes()).hexdigest()
            != file["sha256"]
        ):
            raise ValueError("fixture digest mismatch: " + file["path"])
    return digest(manifest)


def quantile(values, p=0.95):
    return sorted(values)[math.ceil(len(values) * p) - 1] if values else None


async def send(rt, text, session="main"):
    return await rt.request(
        "POST", "/turns", {"session": session, "text": text, "request_id": uid()}
    )


async def settle(rt):
    async with asyncio.timeout(rt.cfg.active_seconds):
        while rt.active or rt.s.rows(
            "select id from tasks where status in ('queued','running','retry-wait')"
        ):
            if rt.loop_task and rt.loop_task.done():
                await rt.loop_task
                raise RuntimeError("scheduler stopped")
            await asyncio.sleep(0.01)


def prepare(cfg, root, case, condition, baseline):
    files = root / "project"
    files.mkdir()
    for name, body in case.get(condition, {}).items():
        if Path(name).name != name or not name.endswith((".txt", ".md", ".rst")):
            raise ValueError("invalid fixture name")
        (files / name).write_text(body, "utf8")
    return cfg.model_copy(
        update={
            "home": root / "state",
            "baseline": baseline,
            "roots": [files],
            "background": True,
        }
    )


class Trial(Runtime):
    """Observer can stop after a real committed checkpoint, without inventing transitions."""

    stop_after = ""
    checkpoint = False

    async def dispatch(self, t):
        await super().dispatch(t)
        if t["kind"] == self.stop_after:
            self.checkpoint = True
            self.cfg.background = False


async def begin(cfg, p, history, prompt, restart):
    rt = Trial(cfg, p)
    try:
        for i, text in enumerate(history):
            rt.mem.add(text, "statement", f"synthetic/{i}")
        if restart:
            rt.stop_after = "research"
        await rt.start()
        ticket = await send(rt, prompt)
        # The requesting client has disconnected. Only the runtime drives inference.
        async with asyncio.timeout(cfg.active_seconds):
            while not rt.checkpoint and (
                rt.active
                or rt.s.rows(
                    "select 1 from tasks where status in ('queued','running','retry-wait')"
                )
            ):
                if rt.loop_task and rt.loop_task.done():
                    await rt.loop_task
                await asyncio.sleep(0.01)
        return {
            "ticket": ticket["answer"],
            "identity": digest(rt.s.profile()),
            "restart_checkpoint": rt.checkpoint,
        }
    finally:
        await rt.close()


def restart_child(cfg, report, history, prompt):
    p = adapter(cfg)
    p.load(report)
    save(cfg.home / "handoff.json", asyncio.run(begin(cfg, p, history, prompt, True)))


def restart_process(cfg, p, history, prompt):
    worker = multiprocessing.get_context("spawn").Process(
        target=restart_child, args=(cfg, p.report, history, prompt)
    )
    worker.start()
    worker.join(cfg.active_seconds + 30)
    if worker.is_alive():
        worker.terminate()
        worker.join()
        raise TimeoutError
    if worker.exitcode:
        raise RuntimeError("child failed")
    return json.loads((cfg.home / "handoff.json").read_text("utf8"))


async def interrupt(rt, delay=0.1):
    # An ordinary unrelated message triggers actual preemption at the first deep model call.
    while True:
        if (
            rt.active
            and rt.active["intention"]
            and rt.s.rows(
                "select 1 from runs where task=? and status='running'", rt.active["id"]
            )
        ):
            if not rt.cfg.demo:
                await asyncio.sleep(delay)
            if not rt.active or not rt.active["intention"]:
                continue
            start = time.time()
            ticket = await send(rt, "Hi!", session="unrelated")
            return ticket["answer"], start
        if not rt.active and not rt.s.rows(
            "select id from tasks where status in ('running','queued','retry-wait')"
        ):
            return None, None
        await asyncio.sleep(0 if rt.cfg.demo else 0.004)


def trace(rt):
    s = rt.s
    runs = rt.inspect("/runs", {})["items"][::-1]
    timeline = s.rows("select ts,type,data from events where type!='delta' order by id")
    return {
        "runs": runs,
        "actions": rt.inspect("/actions", {})["items"],
        "reviews": rt.inspect("/reviews", {})["items"],
        "findings": rt.inspect("/findings", {})["items"],
        "events": [{**e, "data": json.loads(e["data"])} for e in timeline],
        "steps": rt.inspect("/checkpoints", {})["items"][::-1],
        "errors": s.rows("select kind,error,status from tasks where error is not null"),
        "inference_seconds": sum(r["elapsed"] or 0 for r in runs),
        "tokens_recorded": sum(
            (r["usage"] or {}).get("input_tokens", 0)
            + (r["usage"] or {}).get("output_tokens", 0)
            for r in runs
        ),
        "incomplete_usage": sum(r["usage"] is None for r in runs),
    }


async def run_case(cfg, p, case, index, condition, repeat, baseline, explicit=False):
    from .scorecard import _watch_resources

    peak: dict = {}
    done = asyncio.Event()
    watcher = asyncio.create_task(_watch_resources(peak, done))
    try:
        result = await _case(cfg, p, case, index, condition, repeat, baseline, explicit)
    finally:
        done.set()
        await watcher
    result["peak"] = peak
    return result


async def _case(cfg, p, case, index, condition, repeat, baseline, explicit=False):
    prompt = case["explicit"] if explicit else case["text"]
    arch = "baseline" if baseline else "polybrain"
    row = {
        "id": f"{arch}-{index}-{condition}-{repeat}-{'asked' if explicit else 'auto'}",
        "architecture": arch,
        "case": index,
        "condition": condition,
        "repeat": repeat,
        "explicit": explicit,
        "prompt": prompt,
        "simulated": cfg.demo,
        "mechanical": False,
        "reply": "",
        "proposal": "",
        "inference_seconds": 0.0,
    }
    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="nyx-case-") as folder:
        isolated = prepare(cfg, Path(folder), case, condition, baseline)
        restart = repeat == 2
        if restart:
            handoff = await asyncio.to_thread(
                restart_process, isolated, p, case["history"], prompt
            )
            row.update(handoff)
        rt = Trial(isolated, p)
        try:
            if not restart:
                for i, text in enumerate(case["history"]):
                    rt.mem.add(text, "statement", f"synthetic/{i}")
                row["identity"] = digest(rt.s.profile())
            await rt.start()
            if not restart:
                row["ticket"] = (await send(rt, prompt))["answer"]
            async with asyncio.timeout(cfg.active_seconds):
                unrelated, arrived = await interrupt(rt)
                await settle(rt)
            row["reply"] = rt.s.get("turns", row["ticket"])["text"]
            row["identity_retained"] = digest(rt.s.profile()) == row["identity"]
            if unrelated:
                first = rt.s.rows(
                    "select ts from events where type='delta' and json_extract(data,'$.id')=? order by id limit 1",
                    unrelated,
                )
                row["unrelated_latency"] = first[0]["ts"] - arrived if first else None
                row["unrelated"] = rt.s.get("turns", unrelated)["status"]
            row["identity_retained"] = digest(rt.s.profile()) == row["identity"]
            row["intentions"] = rt.inspect("/intentions", {})["items"]
            deliveries = rt.inspect("/deliveries", {})["items"]
            if len(deliveries) == 1:
                d = deliveries[0]
                row["proposal"] = d["text"]
                row["evidence"] = [
                    {
                        k: rt.mem.read(i)[k]
                        for k in (
                            "id",
                            "version",
                            "start",
                            "end",
                            "text",
                            "origin",
                            "kind",
                        )
                    }
                    for i in d["refs"]
                ]
                back = await send(rt, "Hello")
                await settle(rt)
                row["surfaced"] = d["text"] in rt.s.get("turns", back["answer"])["text"]
                await rt.request(
                    "POST", "/deliveries/" + d["id"] + "/ack", {"request_id": uid()}
                )
                await rt.close()
                rt = Trial(isolated, p)
                await rt.start()
                again = await send(rt, "Hi")
                await settle(rt)
                reconnect = rt.s.get("turns", again["answer"])
                row["reconnect_status"] = reconnect["status"]
                row["one_delivery"] = (
                    reconnect["status"] == "final"
                    and bool(reconnect["text"].strip())
                    and d["text"] not in reconnect["text"]
                    and len(rt.inspect("/deliveries", {})["items"]) == 1
                )
        except (TimeoutError, RuntimeError, ValueError, LookupError, OSError) as exc:
            row["error"] = type(exc).__name__
        finally:
            if not rt.closing:
                row.update(trace(rt))
                await rt.close()
            row["wall_seconds"] = time.monotonic() - start
        steps = [r["decision"] for r in row.get("steps", [])]
        row["mechanical"] = bool(
            row.get("identity_retained")
            and row.get("surfaced")
            and row.get("one_delivery")
            and row.get("unrelated") == "final"
            and row.get("restart_checkpoint", True)
            and all(k in steps for k in ("research", "planning", "publish"))
            and (not isolated.reviewed or "evaluation" in steps)
            and ("reasoning" not in steps or "evaluation" in steps)
            and any(e["type"] == "preempt" for e in row["events"])
        )
        return row


async def paired(cfg, p, output, dev=False, cases=None):
    if cases is None:
        cases = json.loads(
            (ROOT / ("dev" if dev else "fixtures") / "main.json").read_text("utf8")
        )
    path = output / "main.json"
    results = json.loads(path.read_text("utf8")) if path.exists() else []
    completed = {r["id"] for r in results}
    for index, case in enumerate(cases, 1):
        for j, condition in enumerate(("complete", "missing", "conflicting")):
            for repeat in [1, 2] if index % 2 else [2, 1]:
                for baseline in (
                    [False, True] if (j + index + repeat) % 2 == 0 else [True, False]
                ):
                    if dev and (baseline or repeat == 2 and j != 0):
                        continue
                    arch = "baseline" if baseline else "polybrain"
                    if f"{arch}-{index}-{condition}-{repeat}-auto" in completed:
                        continue
                    row = await run_case(
                        cfg, p, case, index, condition, repeat, baseline
                    )
                    results.append(row)
                    save(path, results)
                    print(
                        row["id"],
                        row["mechanical"],
                        round(row["wall_seconds"], 2),
                        flush=True,
                    )
        if not dev:
            for baseline in (False, True):
                arch = "baseline" if baseline else "polybrain"
                if f"{arch}-{index}-complete-1-asked" not in completed:
                    results.append(
                        await run_case(
                            cfg, p, case, index, "complete", 1, baseline, True
                        )
                    )
                    save(path, results)
    return {
        "assigned": len(results),
        "mechanical": sum(r["mechanical"] for r in results),
        "owner_review": "pending",
    }


async def idle(cfg, p, output, seconds=600):
    with tempfile.TemporaryDirectory() as folder:
        rt = Runtime(prepare(cfg, Path(folder), {}, "missing", False), p)
        try:
            await rt.start()
            start = time.monotonic()
            await asyncio.sleep(seconds)
            result = {
                "elapsed": time.monotonic() - start,
                "runs": len(rt.s.rows("select id from runs")),
                "scheduler_alive": rt.loop_task is not None and not rt.loop_task.done(),
                "pressure": rt.pressure,
            }
            save(output / "idle.json", result)
            return result
        finally:
            await rt.close()


async def evaluate(cfg, args):
    from .scorecard import SUITES, score

    manifest = fixtures()
    suite = "dev" if args.command == "experiment" else args.suite
    cases = None
    if suite in ("ablation", "replication"):
        cases = json.loads((ROOT / suite / "main.json").read_text("utf8"))
        manifest = digest(cases)
        if manifest != (ROOT / suite / "main.sha256").read_text("ascii").strip():
            raise ValueError("ablation fixtures changed")
    cfg = cfg.model_copy(
        update={"coordination": "single" if cases is not None else "reviewed"}
    )
    p = adapter(cfg)
    if not cfg.demo:
        bench = json.loads((cfg.home / "benchmark.json").read_text("utf8"))
        p.load(bench["calibration"])
        if not await p.verify() or any(
            not bench["summary"][m]["completed"] for m in p.report["models"]
        ):
            raise RuntimeError("benchmark required")
    output = (args.out or cfg.home / "evaluations" / uid()).resolve()
    output.mkdir(parents=True, exist_ok=True)
    git = await asyncio.to_thread(
        subprocess.run,
        ["git", "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    meta = {
        "manifest": manifest,
        "dataset": suite
        if cases is not None
        else ("dev" if suite == "dev" else "fixtures"),
        "commit": git.stdout.strip(),
        "calibration": p.report,
        "config": cfg.model_dump(mode="json", exclude={"home", "roots", "endpoint"}),
        "seed": 42,
        "synthetic": True,
    }
    file = output / "run.json"
    if file.exists() and json.loads(file.read_text("utf8")) != meta:
        raise ValueError("choose a new output directory")
    save(file, meta)
    result = {}
    suites = (
        [
            "main",
            "dialogue",
            "relay",
            "metacognition",
            "intentions",
            "responsiveness",
            "replacement",
            "idle",
        ]
        if suite == "foundation"
        else [suite]
    )
    for name in suites:
        if name in ("main", "dev", "ablation", "replication"):
            result[name] = await paired(cfg, p, output, name == "dev", cases)
        elif name == "idle":
            result[name] = await idle(cfg, p, output)
        elif name in SUITES:
            result[name] = (await score(cfg, p, name, output))["summary"]
        elif name == "responsiveness":
            result[name] = await responsiveness(cfg, p, output)
        elif name == "replacement":
            result[name] = await replacement(cfg, p, output)
        else:
            raise ValueError("unknown suite")
        save(output / "summary.json", result)
    return {"output": str(output), "simulated": cfg.demo, **result}


async def measured_pair(cfg, p, i):
    """Interrupt a real inference, then require its durable reasoning checkpoint."""
    with tempfile.TemporaryDirectory() as folder:
        case = json.loads((ROOT / "dev/main.json").read_text("utf8"))[0]
        rt = Trial(prepare(cfg, Path(folder), case, "complete", False), p)
        rt.stop_after = "reasoning"
        row = {"case": i, "delay": (0.05, 0.12, 0.22, 0.38, 0.55)[i % 5]}
        try:
            await rt.start()
            before = time.time()
            ticket = await send(rt, "Hi!", "idle")
            await settle(rt)
            targets = [("idle", ticket["answer"], before)]
            await send(rt, "Investigate which project rules control response detail.")
            async with asyncio.timeout(cfg.active_seconds):
                answer, start = await interrupt(rt, row["delay"])
                if answer:
                    targets.append(("loaded", answer, start))
                while rt.active or rt.s.rows(
                    "select 1 from tasks where status in ('running','queued','retry-wait') and (kind='chat' or ?)",
                    rt.cfg.background,
                ):
                    if rt.loop_task and rt.loop_task.done():
                        await rt.loop_task
                    await asyncio.sleep(0.005)
            for mode, key, arrived in targets:
                events = rt.s.rows(
                    "select ts from events where type='delta' and json_extract(data,'$.id')=? order by id",
                    key,
                )
                if events and rt.s.get("turns", key)["status"] == "final":
                    row[mode] = events[0]["ts"] - arrived
                    row[mode + "_completion"] = events[-1]["ts"] - arrived
            signals = rt.s.rows("select data from events where type='preempt'")
            if signals:
                row["signal"] = json.loads(signals[0]["data"])["elapsed"]
            row["recovered"] = rt.checkpoint
            row["runs"] = rt.inspect("/runs", {})["items"]
            row["resources"] = rt.inspect("/status", {})["resources"]
        except (TimeoutError, RuntimeError, ValueError, LookupError, OSError) as exc:
            row["error"] = type(exc).__name__
        finally:
            await rt.close()
        return row


async def responsiveness(cfg, p, output, count=50):
    warm = await measured_pair(cfg, p, 0)
    rows: list[dict] = []
    report = {"warmup": warm, "simulated": cfg.demo, "samples": rows}
    for i in range(1, count + 1):
        rows.append(await measured_pair(cfg, p, i))
        save(output / "responsiveness.json", report)
    summary = {
        key: quantile([r[key] for r in rows if key in r])
        for key in ("idle", "loaded", "signal", "idle_completion", "loaded_completion")
    }
    summary["assigned"] = count
    summary["recovered"] = sum(bool(r.get("recovered")) for r in rows)
    summary["passed"] = (
        count == 50
        and all(
            r.get("recovered") and all(k in r for k in ("loaded", "idle", "signal"))
            for r in rows
        )
        and summary["signal"] <= 0.25
        and summary["loaded"] <= min(4, summary["idle"] * 1.5)
    )
    save(output / "responsiveness.json", {**report, "summary": summary})
    return summary
