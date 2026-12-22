"""Local entry points. No model pulls or inference on init or doctor."""

import argparse
import asyncio
import json
import os
import secrets
import shutil
import sqlite3
import sys
import time
from pathlib import Path

from filelock import FileLock, Timeout

from .core import Settings, uid
from .providers import ProviderError
from .runtime import Runtime, adapter


def save(path, data):
    tmp = path.with_suffix("." + uid() + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), "utf8")
    tmp.replace(path)


async def serve(rt, port):
    import uvicorn

    from .api import create_app

    code = secrets.token_urlsafe(32)
    app = create_app(rt, code)
    server = uvicorn.Server(
        uvicorn.Config(
            app, host="127.0.0.1", port=port, proxy_headers=False, access_log=False
        )
    )

    async def watcher():
        await rt.stop.wait()
        server.should_exit = True

    task = asyncio.create_task(watcher())
    print(f"Open http://127.0.0.1:{port}/\nSingle-use pairing code {code}", flush=True)
    try:
        await server.serve()
    finally:
        task.cancel()


async def run(args):
    cmd = args.command
    cfg = Settings.read(args.profile, cmd == "init")
    if cmd in ("benchmark", "calibrate", "suggest"):
        p = adapter(cfg)
        if cmd == "suggest":
            return await p.suggest()
        with FileLock(str(cfg.db) + ".lock", timeout=0):
            if cmd == "benchmark":
                report = await p.benchmark(repeats=args.repeats)
                save(cfg.home / "benchmark.json", report)
                calibration = report["calibration"]
            else:
                calibration = await p.calibrate()
                report = calibration
            save(cfg.home / "calibration.json", calibration)
            return report
    if cmd in ("evaluate", "experiment"):
        from .evaluation import evaluate

        return await evaluate(cfg, args)
    if cmd == "restore":
        src = args.snapshot
        if not src or not src.is_file() or src.resolve() == cfg.db.resolve():
            raise ValueError("select a backup snapshot")
        with FileLock(str(cfg.db) + ".lock", timeout=0):
            read = sqlite3.connect(src.resolve().as_uri() + "?mode=ro", uri=True)
            write = sqlite3.connect(cfg.db)
            try:
                if (
                    read.execute("pragma integrity_check").fetchone()[0] != "ok"
                    or read.execute("pragma user_version").fetchone()[0] != 1
                ):
                    raise ValueError("invalid backup")
                read.execute("select * from controls").fetchone()
                old = cfg.home / ("before-restore-" + uid() + ".sqlite")
                snapshot = sqlite3.connect(old)
                try:
                    write.backup(snapshot)
                finally:
                    snapshot.close()
                read.backup(write)
                return {"restored": str(src), "previous": str(old)}
            finally:
                read.close()
                write.close()
    rt = Runtime(cfg)
    try:
        if cmd == "init":
            return {
                "profile": cfg.profile,
                "configuration": str(cfg.home / "config.toml"),
                "mode": rt.s.control()["mode"],
            }
        if cmd == "doctor":
            p = rt.provider
            installed = await p.discover()
            return {
                "profile": cfg.profile,
                "service": "simulated" if cfg.demo else cfg.endpoint,
                "installed": installed,
                "missing": [m for m in cfg.models if m not in installed],
                "missing_roots": rt.mem.missing,
                "calibrated": await p.verify(),
                "db": rt.s.q("pragma integrity_check").fetchone()[0],
                "search": rt.s.q("select count(*) from mem_search").fetchone()[0],
                "writable": os.access(cfg.home, os.W_OK),
                "free_bytes": shutil.disk_usage(cfg.home).free,
                "clock_resolution": time.get_clock_info("monotonic").resolution,
                **rt.inspect("/status", {}),
            }
        if cmd == "backup":
            path = cfg.home / ("backup-" + uid() + ".sqlite")
            rt.s.backup(path)
            return {"snapshot": str(path)}
        if cmd == "index":
            return rt.refresh()
        await serve(rt, args.port)
    finally:
        await rt.close()


def main():
    parser = argparse.ArgumentParser(prog="nyx")
    parser.add_argument(
        "command",
        choices=[
            "init",
            "doctor",
            "benchmark",
            "calibrate",
            "suggest",
            "serve",
            "index",
            "backup",
            "restore",
            "evaluate",
            "experiment",
        ],
    )
    parser.add_argument("--profile", choices=["demo", "live"], default="demo")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--snapshot", type=Path)
    parser.add_argument("--suite", default="foundation")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    try:
        result = asyncio.run(run(args))
        if result is not None:
            print(json.dumps(result, ensure_ascii=True, indent=2))
    except (
        ProviderError,
        Timeout,
        sqlite3.Error,
        ValueError,
        OSError,
        RuntimeError,
    ) as exc:
        print(
            "NYX:",
            exc.code if isinstance(exc, ProviderError) else type(exc).__name__,
            file=sys.stderr,
        )
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
