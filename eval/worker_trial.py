"""Exercise leases against a dedicated, calibrated local server with synthetic turns."""

import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil

from nyx.core import Settings, uid
from nyx.provider_hardware import nvidia_cards
from nyx.runtime import Runtime


async def wait(predicate):
    async with asyncio.timeout(180):
        while not predicate():
            await asyncio.sleep(0.01)


async def sample_resources(stop):
    samples = []
    psutil.cpu_percent()
    while not stop.is_set():
        cards = await asyncio.to_thread(nvidia_cards)
        samples.append(
            {
                "cpu_percent": psutil.cpu_percent(),
                "ram_percent": psutil.virtual_memory().percent,
                "vram_bytes": sum(g["total"] - g["free"] for g in cards)
                if cards
                else None,
                "gpu_percent": max(
                    (g["utilization"] for g in cards if g["utilization"] is not None),
                    default=None,
                ),
            }
        )
        try:
            await asyncio.wait_for(stop.wait(), timeout=1)
        except TimeoutError:
            pass
    if samples:
        print(
            "host peaks",
            {
                k: max((r[k] for r in samples if r[k] is not None), default=None)
                for k in samples[0]
            },
            flush=True,
        )


async def probe(home, mode):
    cfg = Settings.read("live").model_copy(update={"home": home, "roots": []})
    rt = Runtime(cfg)
    if not rt.provider.runners:
        await rt.close()
        raise RuntimeError("Qualify the profile before testing.")
    s = rt.s

    async def send(text):
        return (
            await rt.request("POST", "/turns", {"text": text, "request_id": uid()})
        )["answer"]

    async def control(action):
        await rt.request(
            "POST",
            "/controls",
            {
                "action": action,
                "revision": s.control()["revision"],
                "request_id": uid(),
            },
        )

    def active_review():
        return next(
            (
                r
                for r in rt.timeline.live.values()
                if r["chunks"] and s.get("tasks", r["task"])["kind"] == "ponder"
            ),
            None,
        )

    stop = asyncio.Event()
    monitor = asyncio.create_task(sample_resources(stop))
    try:
        await rt.start()
        if mode != "recover":
            a = await send(
                "In our solar trial panel A yielded 40 Wh and B yielded 60 Wh. What is their combined yield?"
            )
            await wait(lambda: s.get("turns", a)["status"] == "final")
            await wait(active_review)
            task = active_review()["task"]
            start = time.perf_counter()
            if mode == "pause":
                await control("pause")
                await wait(lambda: task not in rt.workers)
                assert s.get("tasks", task)["status"] == "queued"
                print(
                    "pause ms", round(1000 * (time.perf_counter() - start)), flush=True
                )
                await control("resume")
                await wait(lambda: s.get("tasks", task)["status"] == "completed")
                assert s.get("tasks", task)["attempts"] > 1
            else:
                b = await send(
                    "Describe three ways to measure the height of a tree without climbing it."
                )
                await wait(lambda: s.get("turns", b)["text"])
                print(
                    "first ms", round(1000 * (time.perf_counter() - start)), flush=True
                )
                if mode == "crash":
                    await wait(
                        lambda: (
                            len(
                                {
                                    r["task"]
                                    for r in rt.timeline.live.values()
                                    if r["chunks"]
                                }
                            )
                            > 1
                        )
                    )
                    os._exit(77)
                await wait(lambda: s.get("turns", b)["status"] == "final")
                print(
                    "final ms", round(1000 * (time.perf_counter() - start)), flush=True
                )
        else:
            assert (
                len(s.rows("select distinct task from runs where error='restart'")) >= 2
            )
        await wait(
            lambda: (
                not rt.active
                and not s.rows(
                    "select 1 from tasks where status in ('running','queued') or (status='retry-wait' and kind!='revisit')"
                )
            )
        )
        assert not rt.provider.quarantined
        assert not s.rows("select 1 from tasks where status in ('failed','blocked')")
        assert len(
            s.rows("select id from turns where role='assistant' and status='final'")
        ) == (1 if mode == "pause" else 2)
        assert s.one("pragma integrity_check")["integrity_check"] == "ok"
        rows = {
            r["run"]: r
            for r in (
                json.loads(x["data"])
                for x in s.rows("select data from events where type='inference_timing'")
            )
        }
        provider_windows = [
            r["overlap"]["server"]
            for r in rows.values()
            if r["role"] == "conversation"
            and r.get("overlap", {}).get("independent")
            and r["overlap"].get("server")
        ]
        print("Ollama creation windows", provider_windows, flush=True)
        overlaps = []
        for a in rows.values():
            for k, peer in a["peers"].items():
                b = rows.get(k)
                if (
                    b
                    and a["task"] != b["task"]
                    and "first" in b
                    and "first" in a
                    and a["first"] < b["first"]
                ):
                    ms = round((min(a["last"], b["last"]) - b["first"]) / 1e6)
                    overlaps.append(
                        [a["role"], b["role"], max(0, ms), peer["switches"]]
                    )
        print(
            mode,
            overlaps,
            s.rows(
                "select status,count(*) n,sum(json_extract(usage,'$.input_tokens')) inputs,sum(json_extract(usage,'$.output_tokens')) outputs from runs group by status"
            ),
            flush=True,
        )
        if mode == "parallel":
            assert any(
                x["seconds"] >= 0.05 and x["switches"] >= 4 for x in provider_windows
            )
            assert any(ms >= 50 and switches >= 4 for _, _, ms, switches in overlaps)
    finally:
        stop.set()
        await rt.close()
        await monitor


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--child":
        asyncio.run(probe(Path(sys.argv[2]), "crash"))
    else:
        source = Settings.read("live").home
        for mode in sys.argv[1:] or ["parallel", "pause", "recover"]:
            assert mode in ("parallel", "pause", "recover")
            target = Path(tempfile.mkdtemp(prefix="nyx-worker-trial-"))
            print(mode, target, flush=True)
            for name in ("parallel.json", "calibration.json"):
                shutil.copyfile(source / name, target / name)
            if mode == "recover":
                child = subprocess.run(
                    [sys.executable, __file__, "--child", str(target)],
                    check=False,
                    timeout=420,
                )
                assert child.returncode == 77
            asyncio.run(probe(target, mode))
