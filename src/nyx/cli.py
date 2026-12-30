"""Local entry points. No model pulls or inference on init or doctor."""

import argparse
import asyncio
import importlib.util
import json
import os
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
from contextlib import closing, suppress
from pathlib import Path

from filelock import FileLock, Timeout

from . import memory, personality
from .core import Profile, Settings, uid
from .providers import ProviderError
from .runtime import Runtime, adapter
from .store import install_event_indexes


class UsageError(ValueError):
    """Operator instructions only. Never include model replies or raw config."""


def save(path, data):
    tmp = path.with_suffix("." + uid() + ".tmp")
    try:
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), "utf8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def check_benchmark(path: Path) -> None:
    """Refuse malformed and empty reports before attempting live evaluation."""
    if not path.is_file():
        raise UsageError("Run nyx benchmark --profile live before live trials.")
    try:
        report = json.loads(path.read_text("utf8"))
        profiles = report["calibration"]["models"]
        summaries = report["summary"]
        if (
            report["demo"] is not False
            or report["calibration"]["demo"] is not False
            or not isinstance(profiles, dict)
            or not profiles
            or not isinstance(summaries, dict)
        ):
            raise ValueError
        for model in profiles:
            metrics = summaries[model]
            done, attempted = metrics["completed"], metrics["attempted"]
            if (
                type(done) is not int
                or type(attempted) is not int
                or not 0 < done <= attempted
            ):
                raise ValueError
    except (KeyError, TypeError, ValueError) as exc:
        raise UsageError(
            "No valid benchmark for the eligible models. Run nyx benchmark --profile live."
        ) from exc


async def ensure_desktop_provider(cfg: Settings):
    """Restore the dedicated local Ollama endpoint used by the Windows launcher."""
    if (
        sys.platform != "win32"
        or cfg.demo
        or not cfg.serial
        or cfg.endpoint.rstrip("/") != "http://127.0.0.1:11566"
        or not cfg.models
    ):
        return
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return
    binary = Path(local) / "Programs" / "Ollama" / "ollama.exe"
    if not binary.is_file():
        return

    def listening():
        with socket.socket() as probe:
            probe.settimeout(0.3)
            return probe.connect_ex(("127.0.0.1", 11566)) == 0

    if await asyncio.to_thread(listening):
        return
    env = os.environ.copy()
    env.pop("NYX_DESKTOP_CODE", None)
    env.update(
        OLLAMA_HOST="127.0.0.1:11566",
        OLLAMA_NO_CLOUD="1",
        OLLAMA_NUM_PARALLEL="1",
        OLLAMA_MAX_LOADED_MODELS=str(len(set(cfg.models))),
        OLLAMA_KV_CACHE_TYPE="q8_0",
        OLLAMA_FLASH_ATTENTION="1",
    )
    try:
        process = await asyncio.to_thread(
            subprocess.Popen,
            [str(binary), "serve"],
            cwd=binary.parent,
            env=env,
            creationflags=subprocess.CREATE_NO_WINDOW,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        return  # Keep local memory and the HUD accessible during an outage.
    for _ in range(12):
        await asyncio.sleep(0.15)
        if process.poll() is not None or await asyncio.to_thread(listening):
            break


def load_update():
    """Isolate fresh local imports from the still-running HTTP supervisor."""
    name = "_nyx_" + secrets.token_hex(8)
    spec = importlib.util.spec_from_file_location(
        name, Path(__file__).with_name("__init__.py")
    )
    if not spec or not spec.loader:
        raise ImportError("NYX package not found")
    package = importlib.util.module_from_spec(spec)
    sys.modules[name] = package
    importlib.invalidate_caches()
    spec.loader.exec_module(package)
    return (
        importlib.import_module(".runtime", name).Runtime,
        importlib.import_module(".core", name).Settings,
        importlib.import_module(".api", name).create_app,
    )


async def serve(rt, port):
    import uvicorn

    from .api import create_app

    desktop_code = os.environ.pop("NYX_DESKTOP_CODE", "").strip() or None
    if desktop_code:
        await ensure_desktop_provider(rt.cfg)
    code = desktop_code or secrets.token_urlsafe(32)
    # Reserve the endpoint before printing any pairing secret. Port zero lets
    # the OS allocate a free port without a probe-and-rebind race.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        if sys.platform == "win32":
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            listener.bind(("127.0.0.1", port))
        except OSError as exc:
            raise UsageError(
                "Cannot bind the HUD. Try --port 0 for a free port."
            ) from exc
        port = listener.getsockname()[1]
        # Keep the loopback listener bound. Re-registering a duplicated socket
        # with Windows IOCP fails, and releasing the port risks another owner.
        app = create_app(rt, code, desktop_code=desktop_code)

        async def dispatch(scope, receive, send):
            await app(scope, receive, send)

        server = uvicorn.Server(
            uvicorn.Config(
                dispatch,
                host="127.0.0.1",
                port=port,
                proxy_headers=False,
                access_log=False,
                lifespan="off",
            )
        )

        async def watcher():
            nonlocal app, rt
            factories = Runtime, Settings, create_app
            while not server.started:
                await asyncio.sleep(0.01)
            if desktop_code:
                print(
                    f"Open http://127.0.0.1:{port}/hud\nDesktop authentication ready",
                    flush=True,
                )
            else:
                print(
                    f"Open http://127.0.0.1:{port}/\nSingle-use pairing code {code}",
                    flush=True,
                )
            try:
                while True:
                    await rt.stop.wait()
                    handoff = rt.restart_code
                    if handoff is None:
                        return
                    # The previous app refuses requests while the new one starts.
                    if app.state.backend_changed():
                        old = factories[0].__module__.split(".")[0]
                        factories = load_update()
                        if old.startswith("_nyx_"):
                            for key in tuple(sys.modules):
                                if key == old or key.startswith(old + "."):
                                    sys.modules.pop(key, None)
                    await rt.close()
                    build, settings, bind = factories
                    rt = build(settings.read(rt.cfg.profile))
                    await rt.start()
                    app = bind(rt, handoff, desktop_code=desktop_code)
            finally:
                server.should_exit = True

        # Own the runtime lifecycle here so it can restart independently of HTTP.
        await rt.start()
        task = asyncio.create_task(watcher())
        try:
            await server.serve(sockets=[listener])
            if not server.started:
                raise UsageError(
                    "The HUD did not start. Run nyx doctor for this profile."
                )
        finally:
            task.cancel()
            try:
                with suppress(asyncio.CancelledError):
                    await task
            finally:
                await rt.close()


async def doctor(rt):
    """Report local state even if the configured model service is offline."""
    cfg, p = rt.cfg, rt.provider
    calibration = cfg.home / "calibration.json"
    error = None
    installed = []
    calibrated = False
    reachable = False
    try:
        installed = await p.discover()
        reachable = True
        if not cfg.demo and calibration.exists():
            p.load(json.loads(calibration.read_text("utf8")))
        calibrated = await p.verify()
    except ProviderError as exc:
        error = exc.code
    except (ValueError, OSError):
        error = "invalid_calibration"

    state = rt.inspect("/status", {})
    if not calibrated:
        state["models"] = dict.fromkeys(state["models"])
    db = rt.s.q("pragma integrity_check").fetchone()[0]
    free = shutil.disk_usage(cfg.home).free
    writable = os.access(cfg.home, os.W_OK)
    return {
        **state,
        "service": "simulated" if cfg.demo else cfg.endpoint,
        "installed": installed,
        "missing": [m for m in cfg.models if m not in installed] if reachable else None,
        "missing_roots": rt.mem.missing,
        "reachable": reachable,
        "provider_error": error,
        "calibrated": calibrated,
        "model_errors": p.report.get("errors", {}),
        "db": db,
        "schema_version": rt.s.q("pragma user_version").fetchone()[0],
        "search": rt.s.q("select count(*) from mem_search").fetchone()[0],
        "writable": writable,
        "free_bytes": free,
        "clock_resolution": time.get_clock_info("monotonic").resolution,
        "ready": bool(
            calibrated
            and all(state["models"].values())
            and not rt.mem.missing
            and writable
            and free
            and db == "ok"
        ),
    }


def validate_snapshot(db):
    """Reject a wrong schema before opening the destination for replacement."""
    if (
        db.execute("pragma integrity_check").fetchone()[0] != "ok"
        or db.execute("pragma user_version").fetchone()[0] != 1
        or db.execute("pragma foreign_key_check").fetchone()
    ):
        raise UsageError("Backup integrity or schema version check failed.")
    schema = "select type,name,sql from sqlite_master where name not glob 'sqlite_*'"
    with closing(sqlite3.connect(":memory:")) as template:
        template.executescript(Path(__file__).with_name("001.sql").read_text("utf8"))
        memory.install(template)
        # Earlier v1 backups may lack these indexes. Only exact definitions
        # added by the migration are optional; reject extra or altered objects.
        required = set(template.execute(schema))
        install_event_indexes(template)
        legacy = set(template.execute(schema))
        personality.install(template)
        current = set(template.execute(schema))
        actual = set(db.execute(schema))
        if not required <= actual <= current or (
            actual - legacy and not current - legacy <= actual
        ):
            raise UsageError("Select a compatible NYX database backup.")
        if actual - legacy:
            if db.execute(
                """select 1 from profiles p left join personalities m on p.id=m.id
                   left join personality_versions v on v.owner=p.id and v.revision=0
                   where m.id is null or v.owner is null limit 1"""
            ).fetchone():
                raise UsageError("Missing personality state in backup.")
            for (raw,) in db.execute(
                "select body from personalities union all select body from personality_versions"
            ):
                personality.Snapshot.model_validate_json(raw)
    if db.execute("select mode from controls").fetchall() not in (
        [("running",)],
        [("paused",)],
        [("stopped",)],
    ):
        raise UsageError("Invalid control state in backup.")
    profiles = db.execute("select profile from profiles where active=1").fetchall()
    if len(profiles) != 1:
        raise UsageError("Invalid identity state in backup.")
    Profile.model_validate_json(profiles[0][0])


def restore(cfg, src):
    if not src or not src.is_file() or (cfg.db.exists() and src.samefile(cfg.db)):
        raise UsageError("Select a separate NYX backup file with --snapshot.")
    with (
        FileLock(str(cfg.db) + ".lock", timeout=0),
        closing(sqlite3.connect(src.resolve().as_uri() + "?mode=ro", uri=True)) as read,
    ):
        validate_snapshot(read)
        old = cfg.home / ("before-restore-" + uid() + ".sqlite")
        with closing(sqlite3.connect(cfg.db)) as write:
            with closing(sqlite3.connect(old)) as snapshot:
                write.backup(snapshot)
                if snapshot.execute("pragma integrity_check").fetchone()[0] != "ok":
                    raise UsageError("Could not verify the pre-restore copy.")
            read.backup(write)
        return {"restored": str(src), "previous": str(old)}


async def run(args):
    cmd = args.command
    try:
        cfg = Settings.read(args.profile, cmd == "init")
    except (ValueError, TypeError) as exc:
        raise UsageError(
            f"Check config.toml. For a new profile run nyx init --profile {args.profile}."
        ) from exc
    if cmd in ("benchmark", "calibrate", "suggest", "parallel"):
        p = adapter(cfg)
        if cmd == "suggest":
            return await p.suggest()
        if not p.models:
            raise UsageError(
                "Add approved local model IDs to models in config.toml first."
            )
        with FileLock(str(cfg.db) + ".lock", timeout=0):
            p.bind_quarantine(cfg.home)
            if p.quarantined:
                raise UsageError(
                    "An interrupted request is still quarantined. "
                    "Follow the recovery procedure in docs/providers.md before recalibrating."
                )
            if cmd == "parallel":
                from .parallel import measure

                p.load(json.loads((cfg.home / "calibration.json").read_text("utf8")))
                trial = await measure(p, max(5, args.repeats))
                save(cfg.home / "parallel.json", trial)
                return trial
            if cmd == "benchmark":
                report = await p.benchmark(
                    repeats=args.repeats, probe_turbo=args.probe_turbo
                )
                save(cfg.home / "benchmark.json", report)
                calibration = report["calibration"]
            else:
                calibration = await p.calibrate(probe_turbo=args.probe_turbo)
                report = calibration
            save(cfg.home / "calibration.json", calibration)
            return report
    if cmd in ("evaluate", "experiment"):
        from .evaluation import ROOT, evaluate

        if not (ROOT / "manifest.json").is_file():
            raise UsageError(
                "Run evaluations from an editable checkout with eval/manifest.json."
            )
        if not cfg.demo:
            check_benchmark(cfg.home / "benchmark.json")
        return await evaluate(cfg, args)
    if cmd == "restore":
        return restore(cfg, args.snapshot)

    # Old calibration reports must not prevent local maintenance commands.
    rt = Runtime(cfg, provider=None if cmd == "serve" else adapter(cfg))
    try:
        if cmd == "init":
            return {
                "profile": cfg.profile,
                "configuration": str(cfg.home / "config.toml"),
                "mode": rt.s.control()["mode"],
            }
        if cmd == "doctor":
            return await doctor(rt)
        if cmd == "backup":
            path = cfg.home / ("backup-" + uid() + ".sqlite")
            rt.s.backup(path)
            return {"snapshot": str(path)}
        if cmd == "index":
            if rt.s.control()["mode"] == "stopped":
                raise UsageError("Resume this profile in the HUD before indexing.")
            return rt.refresh()
        await serve(rt, args.port)
    finally:
        await rt.close()


def main():
    parser = argparse.ArgumentParser(
        prog="nyx",
        description="Manage one local NYX profile. Demo uses simulated inference.",
        epilog="Begin with init, then doctor. Benchmark configured models before live trials.",
    )
    parser.add_argument(
        "command",
        choices=[
            "init",
            "doctor",
            "benchmark",
            "calibrate",
            "parallel",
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
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="HUD loopback port (0 for automatic selection)",
    )
    parser.add_argument(
        "--snapshot", type=Path, help="Trusted database snapshot to restore"
    )
    parser.add_argument(
        "--suite", default="foundation", help="Evaluation suite, default foundation"
    )
    parser.add_argument(
        "--repeats",
        type=int,
        default=3,
        help="Benchmark samples per eligible model (1–100)",
    )
    parser.add_argument(
        "--out", type=Path, help="Directory for synthetic trial reports"
    )
    parser.add_argument(
        "--probe-turbo",
        action="store_true",
        help="Try a measured 35B probe even if the estimated memory reserve is low",
    )
    args = parser.parse_args()
    if args.command == "parallel" and (args.profile != "live" or args.repeats > 50):
        parser.error("parallel requires --profile live and at most 50 repeats")
    if args.probe_turbo and (
        args.command not in ("calibrate", "benchmark") or args.profile != "live"
    ):
        parser.error(
            "--probe-turbo requires calibrate or benchmark with --profile live"
        )
    if not 0 <= args.port <= 65535:
        parser.error("port must be between 0 and 65535")
    if not 1 <= args.repeats <= 100:
        parser.error("repeats must be between 1 and 100")
    try:
        result = asyncio.run(run(args))
        if result is not None:
            print(json.dumps(result, ensure_ascii=True, indent=2))
            if args.command == "doctor" and not result["ready"]:
                raise SystemExit(1)
            if args.command == "parallel" and not result["passed"]:
                raise UsageError(
                    "Overlap trial failed. Serial dispatch remains enabled."
                )
            if (
                args.profile == "live"
                and args.command == "benchmark"
                and (
                    not result["summary"]
                    or not all(
                        metrics["completed"] for metrics in result["summary"].values()
                    )
                )
            ):
                raise UsageError(
                    "Benchmark incomplete. Inspect calibration errors and failed samples."
                )
            if args.command == "calibrate" and not result["models"]:
                raise UsageError("No eligible models. Inspect calibration errors.")
    except KeyboardInterrupt:
        raise SystemExit(130) from None
    except (
        ProviderError,
        Timeout,
        sqlite3.Error,
        ValueError,
        OSError,
        RuntimeError,
    ) as exc:
        if isinstance(exc, UsageError):
            message = str(exc)
        elif isinstance(exc, Timeout):
            message = "Profile in use. Close the running NYX instance and retry."
        elif isinstance(exc, ProviderError):
            message = f"Provider {exc.code}. Check nyx doctor and rerun the benchmark after changes."
        elif isinstance(exc, sqlite3.Error):
            message = "SQLite operation failed. Check FTS5 support, database integrity and disk space."
        elif args.command in ("experiment", "evaluate"):
            message = "Verify the fixture manifest, use a fresh output directory and check the model benchmark."
        else:
            message = f"{type(exc).__name__}. Check local configuration, paths and permissions."
        print("NYX:", message, file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
