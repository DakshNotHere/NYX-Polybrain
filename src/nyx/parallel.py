"""Validate cross-model decoding on a local server with one slot per model."""

import asyncio
import json
import math
import time
from pathlib import Path

from .providers import ProviderError, resources


class Streams:
    """Count interleaved content packets, without capturing generated text."""

    def __init__(self):
        self.times: list[list[float]] = [[], []]
        self.switches = 0
        self.last = None

    def tick(self, lane):
        self.times[lane].append(time.perf_counter())
        if self.last is not None and lane != self.last:
            self.switches += 1
        self.last = lane

    def metrics(self):
        a, b = self.times
        overlap = max(0, min(a[-1], b[-1]) - max(a[0], b[0])) if a and b else 0
        return {
            "seconds": round(overlap, 5),
            "switches": self.switches,
            "chunks": [len(a), len(b)],
        }


def passed(samples):
    if not isinstance(samples, list) or not 5 <= len(samples) <= 50:
        return False
    overlaps = sum(
        r["seconds"] >= 0.05 and r["switches"] >= 4 and min(r["chunks"]) >= 5
        for r in samples
    )
    idle = max(r["idle"] for r in samples)
    busy = max(r["first"] for r in samples)
    return (
        overlaps >= math.ceil(0.8 * len(samples))
        and 0 < idle <= 2.5
        and 0 < busy <= min(4, idle * 1.5)
        and all(
            0 < r["ram"] < 85 and r["idle"] > 0 and 0 < r["first"] < 4 for r in samples
        )
    )


def candidates(p):
    models = p.report.get("models", {})
    if not p.serial or not p.dynamic or p.demo or p.parallel != 2 or not p.models:
        return None
    chat = p.models[0]
    worker = next(
        (m for m in p.models[1:] if m.partition(":")[2].split("-")[0].lower() == "14b"),
        None,
    )
    if (
        not worker
        or chat.partition(":")[2].split("-")[0].lower() != "4b"
        or not models.get(chat, {}).get("streaming")
        or not models.get(worker, {}).get("structured")
    ):
        return None
    return chat, worker


def restore(p, home: Path):
    p.pair = None
    try:
        doc = json.loads((home / "parallel.json").read_text("utf8"))
        pair = candidates(p)
        if (
            pair
            and doc["version"] == 1
            and doc["fingerprint"] == p.report["fingerprint"]
            and doc["pair"] == list(pair)
            and doc["passed"] is True
            and passed(doc["samples"])
        ):
            p.pair = pair
    except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError):
        pass


async def measure(p, repeats=5):
    pair = candidates(p)
    if not pair or not 5 <= repeats <= 50 or p.quarantined or not await p.verify():
        raise ProviderError("unsupported")
    chat, worker = pair
    messages = [
        {
            "role": "user",
            "content": "List the integers from one to forty in order, one per line. No commentary.",
        }
    ]
    samples = []
    async with p._slot, p._background_slot:
        for model in pair:
            await p._show(model)
            await p._chat(model, messages, 256)
        for _ in range(repeats):
            idle = await p._chat(chat, messages, 256)
            timing = Streams()
            started = asyncio.Event()

            def speaking(timing=timing, started=started):
                timing.tick(0)
                started.set()

            async def background(timing=timing, started=started):
                await started.wait()
                await p._chat(worker, messages, 256, tick=lambda: timing.tick(1))

            other = asyncio.create_task(background())
            try:
                reply = await p._chat(chat, messages, 256, tick=speaking)
                await other
            finally:
                if not other.done():
                    other.cancel()
                await asyncio.gather(other, return_exceptions=True)
            ram = resources()["ram_percent"]
            samples.append(
                dict(
                    **timing.metrics(),
                    idle=idle.first_seconds,
                    first=reply.first_seconds,
                    ram=ram or 100,
                )
            )
            if not ram or ram >= 85:
                break
    return {
        "version": 1,
        "pair": list(pair),
        "fingerprint": p.report["fingerprint"],
        "samples": samples,
        "passed": passed(samples),
    }


class ChatPair:
    """Overlap one independent extraction with speech under the chat's fenced lease."""

    def __init__(self, rt, task, params, identity):
        self.rt, self.task, self.params, self.identity = rt, task, params, identity
        self.streams = Streams()
        self.job = None
        self.stopped = False

    def cancel(self):
        self.stopped = True
        if self.job and not self.job.done():
            self.job.cancel()

    def speaking(self):
        self.streams.tick(0)
        if self.job or self.stopped:
            return
        rt = self.rt
        if (
            rt.pressure
            or rt.s.control()["mode"] != "running"
            or rt.provider.quarantined
            or rt.closing
        ):
            return
        self.job = asyncio.create_task(self.extract())

    async def extract(self):
        from . import dialogue
        from .store import Limit

        rt = self.rt
        try:
            sample, refs = dialogue.recent(
                rt, self.params["session"], self.params["turn"]
            )
            if not sample or not refs:
                return None
            role, instruction, schema = dialogue.STAGES[0]
            messages = dialogue.prompt(
                rt, self.identity, role, instruction, {"chat": sample}, 128
            )
            # A copy keeps role metadata private. Both calls check the original
            # lease and reserve separate runs. No partial reply enters evidence.
            result = await rt.infer(
                dict(self.task),
                role,
                messages,
                '{"note":"Check evidence."}',
                schema,
                maximum=128,
                chat_model=rt.provider.pair[1],
                tick=lambda: self.streams.tick(1),
            )
            if result.note.strip() and all(rt.mem.valid(k) for k in refs):
                return {"research": result.note, "refs": refs}
        except (
            ProviderError,
            Limit,
            ValueError,
            LookupError,
            PermissionError,
            TimeoutError,
        ) as exc:
            rt.s.event(
                "parallel_skipped",
                task=self.task["id"],
                reason=getattr(exc, "code", type(exc).__name__),
            )
        return None

    async def join(self):
        if not self.job:
            return None
        await asyncio.wait([self.job], timeout=1.25)
        if not self.job.done():
            self.cancel()
        if self.stopped or self.job.cancelled():
            return None
        return self.job.result()

    async def close(self):
        if self.job:
            self.cancel()
            await asyncio.gather(self.job, return_exceptions=True)
            stats = self.streams.metrics()
            self.rt.last_overlap = stats
            self.rt.s.q(
                """update runs set usage=json_set(usage,'$.overlap',json(?))
                where task=? and revision=? and role='conversation' and status='completed'""",
                (json.dumps(stats), self.task["id"], self.task["revision"]),
            )
            self.rt.s.event("generation_overlap", task=self.task["id"], **stats)
