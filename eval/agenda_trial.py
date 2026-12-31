"""One synthetic message, forced process loss, unattended revision and dormancy."""

import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from nyx.core import Settings, uid
from nyx.runtime import Runtime

LAB = "Orion sensor battery endurance: run L measured 18 hours in the lab at 20 C with a ten minute sample interval."
FIELD = "Orion sensor battery endurance: run F measured 6 hours in the field at 2 C with a one minute sample interval."
MESSAGE = "Our Orion sensor battery lasted 18 hours in the lab but only 6 hours outside. I'm unsure whether the two tests used the same sampling interval, so the cause is still open. What do we know?"
UPDATE = "Orion lab and field battery sampling interval audit. Correction: the field test note reporting one minute was a transcription error. The verified device log shows ten minutes in both lab run L and field run F. Temperature varied between tests. The battery life difference remains unexplained."


def runtime(base):
    cfg = Settings.read("live").model_copy(
        update={"home": base / "state", "roots": [base / "records"]}
    )
    return Runtime(cfg)


async def until(rt, predicate):
    async with asyncio.timeout(420):
        while not predicate():
            if rt.loop_task.done():
                await rt.loop_task
                raise RuntimeError("scheduler exited")
            if rt.s.rows("select kind from tasks where status in ('failed','blocked')"):
                raise RuntimeError(
                    str(
                        rt.s.rows(
                            "select kind,status,error from tasks where status in ('failed','blocked')"
                        )
                    )
                )
            await asyncio.sleep(0.1)


def idle(rt):
    return not rt.active and not rt.s.rows(
        "select id from tasks where status in ('running','queued','retry-wait')"
    )


async def child(base):
    rt = runtime(base)

    def fail_stop(stage):
        if stage == "claim" and rt.active["kind"] == "inquiry":
            state = json.loads(rt.s.get("intentions", rt.active["intention"])["state"])
            if state["next"] == "evaluation":
                print("Durable candidate", state["candidate"]["claim"], flush=True)
                os._exit(77)

    rt.fault = fail_stop
    try:
        await rt.start()
        await rt.request("POST", "/turns", {"text": MESSAGE, "request_id": uid()})
        await until(rt, lambda: idle(rt))
        raise AssertionError("No candidate advanced to review")
    finally:
        await rt.close()


async def recover(base):
    rt = runtime(base)
    s = rt.s
    try:
        resumed = s.one("select * from tasks where kind='inquiry' and error='restart'")
        await rt.start()
        await until(rt, lambda: idle(rt))
        assert s.get("tasks", resumed["id"])["status"] == "completed"
        goal = s.get("intentions", resumed["intention"])
        old = json.loads(goal["state"])
        before = rt.mem.read(old["memory"])["text"]
        print("Recovered", before, flush=True)
        calls = s.one("select count(*) n from runs")["n"]
        (base / "records" / "unrelated.md").write_text(
            "Sourdough starter instructions."
        )
        await until(
            rt,
            lambda: s.rows(
                "select id from mem_records where origin like '%unrelated.md'"
            ),
        )
        assert s.one("select count(*) n from runs")["n"] == calls
        (base / "records" / "correction.md").write_text(UPDATE)
        await until(
            rt,
            lambda: (
                idle(rt)
                and s.rows(
                    "select id from intentions where previous=? and status='completed'",
                    goal["id"],
                )
            ),
        )
        later = s.one("select * from intentions where previous=?", goal["id"])
        new = json.loads(later["state"])
        after = rt.mem.read(new["memory"])["text"]
        assert not rt.mem.valid(old["memory"])
        assert new["prior"]["claim"] == before and after != before
        print("Reconsidered", after, flush=True)
        count = s.one("select count(*) n from runs")["n"]
    finally:
        await rt.close()
    rt = runtime(base)
    s = rt.s
    try:
        await rt.start()
        (base / "records" / "duplicate.md").write_text(UPDATE)
        await until(
            rt,
            lambda: s.rows(
                "select id from mem_records where origin like '%duplicate.md'"
            ),
        )
        assert idle(rt) and count == s.one("select count(*) n from runs")["n"]
        assert rt.mem.read(new["memory"])["text"] == after
        assert s.one("select count(*) n from turns where role='user'")["n"] == 1
        assert s.one("pragma integrity_check")["integrity_check"] == "ok"
        assert not rt.provider.quarantined
        print(
            "Usage",
            s.rows(
                "select role,status,count(*) calls,sum(json_extract(usage,'$.input_tokens')) inputs,sum(json_extract(usage,'$.output_tokens')) outputs,round(sum(elapsed),3) seconds from runs group by role,status"
            ),
        )
        print(
            "Revisions",
            s.rows(
                "select title,steps,status,json_extract(state,'$.confidence') confidence from intentions where json_extract(state,'$.agenda') is not null"
            ),
        )
    finally:
        await rt.close()


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--child":
        asyncio.run(child(Path(sys.argv[2])))
    else:
        started = time.monotonic()
        source = Settings.read("live").home
        root = Path(tempfile.mkdtemp(prefix="nyx-agenda-"))
        print(root, flush=True)
        (root / "state").mkdir()
        (root / "records").mkdir()
        for filename in ("calibration.json", "parallel.json"):
            shutil.copyfile(source / filename, root / "state" / filename)
        (root / "records" / "lab.md").write_text(LAB)
        (root / "records" / "field.md").write_text(FIELD)
        trial = subprocess.run(
            [sys.executable, __file__, "--child", str(root)], timeout=450, check=False
        )
        assert trial.returncode == 77
        asyncio.run(recover(root))
        print("Elapsed seconds", round(time.monotonic() - started, 2))
