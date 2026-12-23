"""Isolated continuity and availability trials over synthetic development evidence."""

from __future__ import annotations

import asyncio
import hashlib
import json
import socket
import tempfile
import time
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path

from .cli import save
from .core import Settings, digest, uid
from .providers import Provider, ProviderError
from .runtime import Runtime, adapter


class _Checkpoint(Runtime):
    """Exit the first worker after durable reasoning and before the next lease."""

    async def dispatch(self, task):
        await super().dispatch(task)
        if task["kind"] == "reasoning":
            self.cfg.background = False


@asynccontextmanager
async def _open(cfg, provider, kind=Runtime):
    rt = kind(cfg, provider)
    try:
        await rt.start()
        yield rt
    finally:
        await rt.close()


async def _settle(rt):
    async with asyncio.timeout(rt.cfg.active_seconds):
        while rt.active or rt.s.rows(
            "select 1 from tasks where status in ('running','queued','retry-wait') and (kind='chat' or ?)",
            rt.cfg.background,
        ):
            if rt.loop_task.done():
                await rt.loop_task
                raise RuntimeError("scheduler failed")
            await asyncio.sleep(0.005)


async def _send(rt, text):
    ticket = await rt.request("POST", "/turns", {"text": text, "request_id": uid()})
    await _settle(rt)
    return rt.s.get("turns", ticket["answer"])


def _isolate(cfg, root, files=None):
    evidence = root / "evidence"
    evidence.mkdir()
    for name, body in (files or {}).items():
        if Path(name).name != name or not name.endswith(".md"):
            raise ValueError("invalid fixture")
        (evidence / name).write_text(body, encoding="utf8")
    return cfg.model_copy(
        update={
            "home": root / "state",
            "roots": [evidence],
            "baseline": False,
            "background": True,
        }
    )


def _runs(rt):
    return rt.inspect("/runs", {})["items"][::-1]


def _snapshot(rt):
    db = rt.s
    return {
        "profile": digest(db.one("select * from profiles where active=1")),
        "memories": {r["id"]: digest(rt.mem.read(r["id"])) for r in rt.mem.list()},
        "turns": digest(db.rows("select * from turns order by rowid")),
        "checkpoints": db.rows(
            "select id,task,revision,decision,refs from checkpoints order by rowid"
        ),
        "findings": {r["id"]: digest(r) for r in db.rows("select * from findings")},
    }


def _different(p, original):
    for name in p.models:
        if name == original:
            continue
        try:
            candidate = p.route("conversation", fixed=name)
            if (
                p.report["models"][candidate]["digest"]
                != p.report["models"][original]["digest"]
            ):
                return candidate
        except ProviderError:
            continue
    raise ProviderError("no_distinct_replacement")


async def _switch(cfg, p, root, case, row):
    first = p.route("reasoning")
    next_model = _different(p, first)
    row.update(
        original=first,
        replacement=next_model,
        original_digest=p.report["models"][first]["digest"],
    )
    isolated = _isolate(cfg, root, case["complete"])
    async with _open(isolated, p, _Checkpoint) as rt:
        for idx, statement in enumerate(case["history"]):
            rt.mem.add(statement, "statement", f"synthetic/{idx}")
        await _send(
            rt,
            "Investigate the earlier and revised project profiles. " + case["explicit"],
        )
        before = _snapshot(rt)
        prior = _runs(rt)
        row.update(before=before, runs=prior)
        pending = rt.s.rows(
            "select id,intention from tasks where status='queued' and kind='evaluation'"
        )
        if (
            len(pending) != 1
            or not before["checkpoints"]
            or before["checkpoints"][-1]["decision"] != "reasoning"
            or not any(
                r["role"] == "reasoning"
                and r["model"] == first
                and r["status"] == "completed"
                for r in prior
            )
        ):
            row["error"] = "reasoning_checkpoint_missing"
            return
        task = pending[0]
        intent = rt.s.get("intentions", task["intention"])
        if "hypothesis" not in json.loads(intent["state"]):
            row["error"] = "hypothesis_missing"
            return

    # Only the same persisted database and root grants cross this boundary.
    settings = isolated.model_copy(update={"models": [next_model], "background": True})
    fresh = adapter(settings)
    calibration = await fresh.calibrate()
    row.update(calibration=calibration["fingerprint"], errors=calibration["errors"])
    if (
        not await fresh.verify()
        or fresh.route("evaluation") != next_model
        or fresh.route("planning") != next_model
    ):
        row["error"] = "replacement_ineligible"
        return
    cap = calibration["models"][next_model]
    row.update(replacement_digest=cap["digest"], probes=cap["probes"])
    if cap["digest"] != p.report["models"][next_model]["digest"]:
        row["error"] = "replacement_digest_changed"
        return
    async with _open(settings, fresh) as resumed:
        await _settle(resumed)
        db = resumed.s
        runs = _runs(resumed)
        additional = runs[len(prior) :]
        final = db.get("intentions", task["intention"])
        after = _snapshot(resumed)
        checkpoints = after["checkpoints"]
        delivery = db.rows("select id,intention,text from deliveries")
        receipts = db.rows("select sha256,state from mem_artifacts")
        artifacts = list((settings.home / "outputs").glob("*.md"))
        hashes = [hashlib.sha256(f.read_bytes()).hexdigest() for f in artifacts]
        live_roles = {
            r["role"]
            for r in additional
            if r["status"] == "completed" and r["model"] == next_model
        }
        checks = {
            "identity": before["profile"] == after["profile"],
            "memories": bool(before["memories"])
            and before["memories"].items() <= after["memories"].items(),
            "no_new_turn": before["turns"] == after["turns"],
            "history": before["findings"].items() <= after["findings"].items()
            and checkpoints[: len(before["checkpoints"])] == before["checkpoints"],
            "pending_task_resumed": any(
                c["task"] == task["id"] and c["decision"] == "evaluation"
                for c in checkpoints
            ),
            "new_worker": live_roles >= {"evaluation", "planning"}
            and all(r["model"] == next_model for r in additional),
            "original_goal": final["status"] == "completed"
            and len(db.rows("select id from intentions")) == 1,
            "no_duplicate_steps": len({c["task"] for c in checkpoints})
            == len(checkpoints),
            "one_verified_effect": len(delivery) == len(receipts) == len(hashes) == 1
            and delivery[0]["intention"] == task["intention"]
            and receipts[0]["state"] == "verified"
            and hashes[0]
            == receipts[0]["sha256"]
            == hashlib.sha256(delivery[0]["text"].encode()).hexdigest(),
        }
        row.update(
            after=after,
            runs=runs,
            checks=checks,
            hashes=hashes,
            passed=all(checks.values()),
            status=final["status"],
            error=final["error"],
        )


class _Offline(Provider):
    """No network in demo mode, including this fault injection."""

    async def generate(self, *args, **kwargs):
        raise ProviderError("unavailable")


@contextmanager
def _unreachable(cfg, p):
    if cfg.demo:
        yield _Offline(cfg.endpoint, p.models, context=cfg.context, demo=True)
        return
    # Hold a local ephemeral port open without listening. Only this isolated
    # adapter targets it. The owner's actual inference service is untouched.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as reservation:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            reservation.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
        offline = adapter(
            cfg.model_copy(update={"endpoint": f"http://127.0.0.1:{port}"})
        )
        offline.load(p.report)
        yield offline


async def _outage(cfg, p, root, row):
    trial = _isolate(cfg, root)
    row["method"] = "injected" if cfg.demo else "non-listening loopback endpoint"
    with _unreachable(trial, p) as offline:
        async with _open(trial, offline) as rt:
            response = await _send(rt, "Hello")
            task = rt.s.one("select * from tasks where kind='chat'")
            failed = _runs(rt)
            row.update(
                attempts=task["attempts"],
                failed_status=response["status"],
                error=task["error"],
                runs=failed,
            )
            acknowledged_failure = (
                response["status"] == "failed"
                and task["status"] == "failed"
                and task["error"] in ("unavailable", "timeout")
                and task["error"] in response["text"]
                and len(failed) == task["attempts"] == 3
                and all(r["status"] == "failed" for r in failed)
                and not rt.s.rows("select 1 from deliveries")
            )
    async with _open(trial, p) as resumed:
        retry = await _send(resumed, "Hi again")
        runs = _runs(resumed)
        recovered = (
            retry["status"] == "final"
            and bool(retry["text"].strip())
            and len(runs) > len(failed)
            and runs[-1]["status"] == "completed"
            and resumed.s.get("turns", response["id"]) == response
        )
        row.update(
            recovered_status=retry["status"],
            runs=runs,
            honest_failure=acknowledged_failure,
            recovered=recovered,
            passed=acknowledged_failure and recovered,
        )


async def _attempt(cfg, p, worker, *args):
    row = {"simulated": cfg.demo, "passed": False}
    start = time.monotonic()
    try:
        with tempfile.TemporaryDirectory(prefix="nyx-resilience-") as tmp:
            await worker(cfg, p, Path(tmp), *args, row)
    except Exception as exc:  # noqa: BLE001 - retain failed trials without exposing private paths
        row["error"] = (
            exc.code if isinstance(exc, ProviderError) else type(exc).__name__
        )
    row["wall_seconds"] = time.monotonic() - start
    return row


async def replacement(cfg: Settings, p: Provider, output: Path) -> dict:
    """Reprobe after each checkpoint. Record all three assignments even on failure."""
    if cfg.demo != p.demo:
        raise ValueError("provider mode mismatch")
    fixture = Path(__file__).resolve().parents[2] / "eval" / "dev" / "main.json"
    raw = fixture.read_bytes()
    case = json.loads(raw)[0]
    output.mkdir(parents=True, exist_ok=True)
    path = output / "replacement.json"
    samples: list[dict] = []
    report = {
        "simulated": cfg.demo,
        "synthetic": True,
        "fixture_sha256": hashlib.sha256(raw).hexdigest(),
        "calibration": p.report.get("fingerprint"),
        "samples": samples,
    }
    for index in range(1, 4):
        samples.append({"repeat": index, **await _attempt(cfg, p, _switch, case)})
        save(path, report)
    outage = await _attempt(cfg, p, _outage)
    summary = {
        "assigned": len(samples),
        "completed": sum(r["passed"] for r in samples),
        "outage": outage["passed"],
        "simulated": cfg.demo,
        "mechanical_checks": all(r["passed"] for r in samples) and outage["passed"],
    }
    save(path, {**report, "outage": outage, "summary": summary})
    return summary
