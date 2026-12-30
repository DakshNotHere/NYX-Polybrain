"""Validate cross-model decoding on a local server with one slot per model."""

import asyncio
import json
import math
import time
from contextlib import AsyncExitStack
from pathlib import Path

from .providers import ProviderError, resources
from .timeline import group_metrics, server, server_metrics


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


def statistics(rows):
    """Warm observations and reload costs stay separate, including on failures."""
    if not rows:
        return {"pairs": 0}

    def p95(key):
        return sorted(r[key] for r in rows)[math.ceil(0.95 * len(rows)) - 1]

    idle, busy = p95("idle"), p95("first")
    maintenance = [r["maintenance"] for r in rows if r.get("maintenance")]
    calls = [
        call
        for row in rows
        for call in [row.get("idle_usage"), *row.get("usage", [])]
        if call
    ]
    calls.extend(item["usage"] for item in maintenance)
    return {
        "pairs": len(rows),
        "idle_p95": idle,
        "loaded_p95": busy,
        "latency_ratio": busy / idle if idle else None,
        "warm_latency_gate": bool(idle and busy <= min(4, 1.5 * idle))
        if len(rows) >= 50
        else None,
        "peak_ram_percent": max(r["ram"] for r in rows),
        "cache_reloads": len(maintenance),
        "reload_seconds": sum(r["seconds"] for r in maintenance),
        "measured_input_tokens": sum(r["input_tokens"] for r in calls),
        "measured_output_tokens": sum(r["output_tokens"] for r in calls),
        "server_overlap_pairs": sum(
            1
            for row in rows
            if row.get("server")
            and row["server"]["seconds"] >= 0.05
            and row["server"]["switches"] >= 4
            and min(row["server"]["chunks"]) >= 5
        ),
    }


def candidates(p):
    models = p.report.get("models", {})
    if not p.serial or not p.dynamic or p.demo or p.max_runners < 2 or not p.models:
        return ()
    chat = p.models[0]
    if not models.get(chat, {}).get("streaming"):
        return ()
    workers = [m for m in p.models[1:] if models.get(m, {}).get("structured")]
    # Try the standard role first. An exclusive Turbo model stays opt-in.
    workers.sort(key=lambda m: (not m.lower().endswith(":14b"), m))
    return (chat, *(m for m in workers if ":35b" not in m.lower()))


def qualified(samples, count):
    if not passed(samples) or (
        len(samples) >= 50 and statistics(samples)["warm_latency_gate"] is not True
    ):
        return False

    def evidence(row):
        return (
            len(row["chunks"]) == count
            and row["seconds"] >= 0.05
            and row["switches"] >= 4
            and min(row["chunks"]) >= 5
            and (
                count == 2
                or (
                    len(row["pair_switches"]) == count * (count - 1) // 2
                    and min(row["pair_switches"]) >= 4
                )
            )
        )

    return all(len(row["chunks"]) == count for row in samples) and sum(
        evidence(row)
        and (
            "server" not in row
            or (row["server"] is not None and evidence(row["server"]))
        )
        for row in samples
    ) >= math.ceil(0.8 * len(samples))


def restore(p, home: Path):
    p.pair = None
    p.extra = ()
    try:
        doc = json.loads((home / "parallel.json").read_text("utf8"))
        eligible = candidates(p)
        group = doc["pair"] if doc["version"] == 1 else doc["runners"]
        if (
            eligible
            and doc["version"] in (1, 2)
            and isinstance(group, list)
            and 2 <= len(group) <= p.max_runners
            and (doc["version"] == 2 or len(group) == 2)
            and len(set(group)) == len(group)
            and group[0] == eligible[0]
            and set(group).issubset(eligible)
            and doc["fingerprint"] == p.report["fingerprint"]
            and doc["passed"] is True
            and qualified(doc["samples"], len(group))
        ):
            p.pair = tuple(group[:2])
            p.extra = tuple(group[2:])
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        OverflowError,
        AttributeError,
    ):
        pass


async def trial(p, group, repeats):
    messages = [
        {
            "role": "user",
            "content": "List the integers from one to forty in order, one per line. No commentary.",
        }
    ]
    lengths = []
    for model in group:
        await p._show(model)
        probe = await p._chat(model, messages, 256)
        lengths.append(probe.output_tokens)
    # Separate the cost of restoring an evicted speaker from warm samples.
    warm = await p._chat(group[0], messages, 256)
    samples: list[dict] = []

    def prompt(index):
        # Distinct, equal-length prefixes prevent measuring an exact KV-cache hit.
        return [
            {
                "role": "user",
                "content": f"Trial {index:03d}. Ignore the sample readings below.\n"
                + "Panel A: 40 Wh. Panel B: 60 Wh.\n" * 10
                + messages[0]["content"],
            }
        ]

    for repeat in range(repeats):
        # Distinct prefixes can grow the dedicated runner's host-side cache
        # even when all weights are GPU-resident. Reclaim between trials,
        # never during a measured request. Keep cold costs in the report.
        maintenance = None
        if samples and samples[-1]["ram"] >= 82:
            started = time.perf_counter()
            released = await p.expire_locked(group[0])
            if released:
                cold = await p._chat(group[0], messages, 256)
                maintenance = {
                    "seconds": time.perf_counter() - started,
                    "usage": cold.model_dump(exclude={"text"}),
                }
            if (resources()["ram_percent"] or 100) >= 85:
                break
        idle = await p._chat(group[0], prompt(2 * repeat), 256)
        foreground = prompt(2 * repeat + 1)
        ready = [asyncio.Event() for _ in group]
        times: list[list[float]] = [[] for _ in group]

        clocks: list[list[float]] = [[] for _ in group]
        fraction = (repeat % 5) / 6

        async def sample(
            i,
            times=times,
            ready=ready,
            foreground=foreground,
            fraction=fraction,
            clocks=clocks,
        ):
            def observe():
                times[i].append(time.perf_counter())
                if len(times[i]) >= max(1, int(lengths[i] * fraction)):
                    ready[i].set()

            if i == 0:
                async with asyncio.timeout(p.deadline):
                    for event in ready[1:]:
                        await event.wait()
            token = server.set(clocks[i])
            try:
                return await p._chat(
                    group[i], foreground if i == 0 else messages, 256, tick=observe
                )
            finally:
                server.reset(token)
                ready[i].set()

        tasks = [asyncio.create_task(sample(i)) for i in range(len(group))]
        try:
            results = await asyncio.gather(*tasks)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        ram = resources()["ram_percent"] or 100
        samples.append(
            {
                **group_metrics(times),
                "server": server_metrics(clocks, [len(r) for r in times]),
                "idle": idle.first_seconds,
                "maintenance": maintenance,
                "arrival_fraction": fraction,
                "idle_usage": idle.model_dump(exclude={"text"}),
                "warmup": warm.first_seconds,
                "first": results[0].first_seconds,
                "ram": ram,
                "usage": [r.model_dump(exclude={"text"}) for r in results],
            }
        )
        if ram >= 85:
            break
    return samples


async def measure(p, repeats=5):
    eligible = candidates(p)
    if (
        len(eligible) < 2
        or not 5 <= repeats <= 50
        or p.quarantined
        or not await p.verify()
    ):
        raise ProviderError("unsupported")
    group = [eligible[0]]
    attempts = []
    samples = []
    async with AsyncExitStack() as stack:
        for lock in p.locks:
            await stack.enter_async_context(lock)
        for worker in eligible[1:]:
            if len(group) >= p.max_runners or (resources()["ram_percent"] or 100) >= 85:
                break
            proposed = [*group, worker]
            rows = await trial(p, proposed, repeats)
            ok = len(rows) == repeats and qualified(rows, len(proposed))
            attempts.append(
                {
                    "runners": proposed,
                    "samples": rows,
                    "passed": ok,
                    "summary": statistics(rows),
                }
            )
            if ok:
                group, samples = proposed, rows
    return {
        "version": 2,
        "pair": group[:2],
        "runners": group,
        "fingerprint": p.report["fingerprint"],
        "samples": samples,
        "attempts": attempts,
        "passed": len(group) > 1,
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
