"""Measure the requested pair sequentially before admitting co-residency."""

import asyncio
import json
import time

from nyx.core import Settings
from nyx.providers import Provider, resources


async def main():
    cfg = Settings.read("live")
    chat, worker = cfg.models[0], cfg.models[-1]
    p = Provider(
        cfg.endpoint,
        [chat, worker],
        context=4096,
        serial=True,
        dynamic=False,
        worker_keep_alive="20s",
    )
    rows = []
    for model in (chat, chat, worker, chat):
        start = time.perf_counter()
        await p._show(model)
        result = await p._chat(
            model,
            [{"role": "user", "content": "Give a brief definition of a hypothesis."}],
            96,
        )
        rows.append(
            {
                "model": model,
                "wall_seconds": time.perf_counter() - start,
                **result.model_dump(exclude={"text"}),
                "memory": resources(),
                "resident": [
                    {
                        k: x.get(k)
                        for k in ("name", "size", "size_vram", "context_length")
                    }
                    for x in (await p._metadata("/api/ps"))["models"]
                ],
            }
        )
        print(json.dumps(rows[-1]), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
