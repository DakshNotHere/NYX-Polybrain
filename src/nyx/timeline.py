"""Per-request inference timeline. Observations never include prompt or output text."""

import time
from contextvars import ContextVar
from datetime import datetime
from itertools import pairwise

current: ContextVar[dict | None] = ContextVar("inference", default=None)


server: ContextVar[list[float] | None] = ContextVar("server", default=None)


def created(value: object) -> None:
    """Capture Ollama creation times separately from local packet arrival."""
    stamps = server.get()
    if stamps is None or not isinstance(value, str):
        return
    try:
        instant = datetime.fromisoformat(value)
        if instant.tzinfo:
            stamps.append(instant.timestamp())
    except (ValueError, OverflowError, OSError):
        return


def server_metrics(streams, counts):
    if len(streams) < 2 or [len(s) for s in streams] != counts or not all(streams):
        return None
    if any(b < a for s in streams for a, b in pairwise(s)):
        return None
    return group_metrics(streams)


def mark(stage: str) -> None:
    state = current.get()
    if state is not None:
        state[stage] = time.perf_counter_ns()


class Timeline:
    def __init__(self):
        self.live: dict[str, dict] = {}
        self.clocks: dict[str, list[float]] = {}

    def start(self, run, task, model, role, ram):
        state = {
            "run": run,
            "task": task["id"],
            "revision": task["revision"],
            "model": model,
            "role": role,
            "requested": time.perf_counter_ns(),
            "chunks": 0,
            "peers": {},
            "ram_percent": ram,
        }
        self.live[run] = state
        self.clocks[run] = []
        return current.set(state), server.set(self.clocks[run])

    def packet(self):
        state = current.get()
        if state is None:
            return
        now = time.perf_counter_ns()
        state.setdefault("first", now)
        state["last"] = now
        state["chunks"] += 1
        for other in self.live.values():
            if state is other or "dispatch" not in other:
                continue
            pair = state["peers"].setdefault(other["run"], {"switches": 0})
            other["peers"][state["run"]] = pair
            if pair.get("speaker", state["run"]) != state["run"]:
                pair["switches"] += 1
            pair["speaker"] = state["run"]

    def finish(self, run, token):
        current.reset(token[0])
        server.reset(token[1])
        stamps = self.clocks.pop(run)
        state = self.live.pop(run)
        state["released"] = time.perf_counter_ns()
        for key, pair in state["peers"].items():
            peer = self.live.get(key)
            if not peer or not peer["chunks"] or not state["chunks"]:
                continue
            start = max(state["first"], peer["first"])
            end = min(state["last"], peer["last"])
            measurement = {
                "seconds": round(max(0, end - start) / 1e9, 5),
                "switches": pair["switches"],
                "chunks": [state["chunks"], peer["chunks"]],
                "independent": state["task"] != peer["task"],
                "roles": [state["role"], peer["role"]],
            }
            measurement["server"] = server_metrics(
                [stamps, self.clocks[key]], measurement["chunks"]
            )
            for item in (state, peer):
                if measurement["seconds"] > item.get("overlap", {}).get("seconds", 0):
                    item["overlap"] = measurement
        return state


def group_metrics(times):
    start = max(row[0] for row in times)
    end = min(row[-1] for row in times)
    switches = []
    for i, left in enumerate(times):
        for right in times[i + 1 :]:
            seq = sorted(
                (t, lane)
                for lane, stream in enumerate((left, right))
                for t in stream
                if start <= t <= end
            )
            switches.append(sum(a[1] != b[1] for a, b in pairwise(seq)))
    return {
        "seconds": round(max(0, end - start), 5),
        "chunks": [len(row) for row in times],
        "switches": min(switches),
        "pair_switches": switches,
    }
