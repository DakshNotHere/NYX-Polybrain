"""Recheck immediate responses on previously exposed synthetic inputs, with live routing."""

import asyncio
import json
import sys
from pathlib import Path

from nyx.core import Settings, digest
from nyx.runtime import adapter
from nyx.scorecard import _sample, _sandbox, _save


async def run(out):
    cfg = Settings.read("live")
    p = adapter(cfg)
    benchmark = json.loads((cfg.home / "benchmark.json").read_bytes())
    p.load(benchmark["calibration"])
    if not await p.verify() or not all(
        benchmark["summary"][name]["completed"] for name in p.report["models"]
    ):
        raise RuntimeError("benchmark required")
    report = {
        "synthetic": True,
        "regression_only": True,
        "fingerprint": p.report["fingerprint"],
        "samples": [],
    }
    if out.exists():
        raise FileExistsError(out)
    for split in ("ablation", "replication"):
        folder = Path(__file__).parent / split
        cases = json.loads((folder / "main.json").read_bytes())
        if digest(cases) != (folder / "main.sha256").read_text("ascii").strip():
            raise ValueError("fixture mismatch")
        for i, case in enumerate(cases, 1):
            row = {"split": split, "index": i}
            async with _sandbox(cfg, p, {**case, "files": case["complete"]}) as rt:
                await _sample(rt, "intentions", case, row)
            report["samples"].append(row)
            _save(out, report)
            print(split, i, row.get("status"), row.get("queued"), flush=True)
    if any(r.get("error") or r.get("status") != "final" for r in report["samples"]):
        raise RuntimeError("see individual rows")


if __name__ == "__main__":
    asyncio.run(run(Path(sys.argv[1])))
