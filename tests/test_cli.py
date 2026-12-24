"""Run the installed CLI and loopback service with only temporary data."""

from __future__ import annotations

import json
import os
import re
import socket
import sqlite3
import subprocess
import sys
import time
from contextlib import closing, contextmanager
from importlib.metadata import distribution
from pathlib import Path

import httpx
import pytest

from nyx.cli import UsageError, check_benchmark, validate_snapshot

CLI = [sys.executable, "-m", "nyx.cli"]


@pytest.fixture
def home(tmp_path, monkeypatch):
    state = tmp_path / "temporary NYX Ω"
    monkeypatch.setenv("NYX_HOME", str(state))
    monkeypatch.setenv("PYTHONUTF8", "1")
    return state


def command(*args, status=0):
    proc = subprocess.run(
        [*CLI, *map(str, args)],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        timeout=40,
        check=False,
    )
    assert proc.returncode == status, proc.stderr
    return proc


def result(*args):
    return json.loads(command(*args).stdout)


def test_installed_entrypoint_and_profile_isolation(home):
    assert any(
        entry.name == "nyx"
        and entry.group == "console_scripts"
        and entry.value == "nyx.cli:main"
        for entry in distribution("nyx-polybrain").entry_points
    )
    assert "nyx init --profile demo" in command("doctor", status=1).stderr
    assert not home.exists()
    config = Path(result("init")["configuration"])
    assert config == home / "demo" / "config.toml"
    assert not (home / "live").exists()
    if os.name == "posix":
        assert config.parent.stat().st_mode & 0o077 == 0
    config.write_text("roots = []\ncontext = 8192\n", encoding="utf8")
    result("init")
    assert "8192" in config.read_text("utf8")
    info = result("doctor", "--profile", "demo")
    assert info["service"] == "simulated" and info["ready"]
    assert info["db"] == "ok" and info["schema_version"] == 1
    assert info["writable"] and info["free_bytes"] > 0 and info["clock_resolution"] > 0
    assert info["missing_roots"] == info["search"] == 0
    assert result("suggest")["demo"]
    calibrated = result("calibrate")
    bench = result("benchmark", "--repeats", "2")
    assert bench["demo"] and bench["calibration"] == calibrated
    assert json.loads((config.parent / "benchmark.json").read_text("utf8")) == bench
    live = Path(result("init", "--profile", "live")["configuration"])
    assert live.parent != config.parent and "models = []" in live.read_text("utf8")
    # Never touch a real Ollama service, even on a developer's machine.
    assert "Add approved" in command("benchmark", "--profile", "live", status=1).stderr
    assert (
        "nyx benchmark" in command("experiment", "--profile", "live", status=1).stderr
    )
    with socket.socket() as offline:
        offline.bind(("127.0.0.1", 0))
        live.write_text(
            f'endpoint = "http://127.0.0.1:{offline.getsockname()[1]}"\n',
            encoding="utf8",
        )
        diag = json.loads(command("doctor", "--profile", "live", status=1).stdout)
        assert not diag["ready"] and not diag["reachable"]
        assert diag["provider_error"] == "unavailable" and diag["db"] == "ok"
    live.write_text("secret = 'PRIVATE_TEST_CANARY'\n", encoding="utf8")
    rejected = command("doctor", "--profile", "live", status=1)
    assert "PRIVATE_TEST_CANARY" not in rejected.stderr + rejected.stdout
    assert result("doctor")["ready"]


def test_checked_snapshot_restore_and_rejection(home):
    config = Path(result("init")["configuration"])
    db = config.parent / "state.sqlite"
    snapshot = Path(result("backup")["snapshot"])
    with closing(sqlite3.connect(db)) as conn:
        conn.execute("UPDATE controls SET mode='paused'")
        conn.commit()
    incompatible = home / "other.sqlite"
    with closing(sqlite3.connect(incompatible)) as conn:
        conn.executescript("PRAGMA user_version=1; CREATE TABLE controls(mode TEXT);")
    assert (
        "compatible" in command("restore", "--snapshot", incompatible, status=1).stderr
    )
    assert "separate" in command("restore", "--snapshot", db, status=1).stderr
    assert result("doctor")["mode"] == "paused"
    prior = Path(result("restore", "--snapshot", snapshot)["previous"])
    assert prior.is_file() and prior != snapshot
    assert result("doctor")["mode"] == "running"
    result("restore", "--snapshot", prior)
    assert result("doctor")["mode"] == "paused"


def test_v1_restore_accepts_missing_optional_indexes_but_rejects_drift(home):
    result("init")
    snapshot = Path(result("backup")["snapshot"])
    with closing(sqlite3.connect(snapshot)) as db:
        db.executescript("DROP INDEX selection_event; DROP INDEX reflection_run;")
        validate_snapshot(db)
        db.execute("CREATE INDEX selection_event ON events(type)")
        with pytest.raises(UsageError, match="compatible"):
            validate_snapshot(db)
        db.execute("DROP INDEX selection_event")
    result("restore", "--snapshot", snapshot)
    result("doctor")
    with closing(sqlite3.connect(snapshot.parent / "state.sqlite")) as db:
        assert db.execute(
            "SELECT count(*) FROM sqlite_master WHERE type='index' "
            "AND name IN ('selection_event', 'reflection_run')"
        ).fetchone() == (2,)


def test_benchmark_requires_actual_completed_samples(home):
    destination = Path(result("init", "--profile", "live")["configuration"]).parent
    report = destination / "benchmark.json"
    failed = {
        "demo": False,
        "calibration": {"models": {"unavailable-test-model": {}}, "demo": False},
        "summary": {"unavailable-test-model": {"completed": 0, "attempted": 3}},
    }
    report.write_text(json.dumps(failed), encoding="utf8")
    trial = command("evaluate", "--profile", "live", "--suite", "main", status=1)
    assert "No valid benchmark" in trial.stderr
    assert not (destination / "evaluations").exists()
    failed["summary"]["unavailable-test-model"]["completed"] = 2
    report.write_text(json.dumps(failed), encoding="utf8")
    check_benchmark(report)
    for invalid in ("{}", "[]", "not-json", '{"demo":true}'):
        report.write_text(invalid, encoding="utf8")
        with pytest.raises(UsageError, match="nyx benchmark"):
            check_benchmark(report)


def test_unsupported_schema_and_missing_grant_reported(home):
    config = Path(result("init")["configuration"])
    missing = home.parent / "not-indexed"
    config.write_text(
        f"roots = {json.dumps([str(missing)])}\n",
        encoding="utf8",
    )
    info = json.loads(command("doctor", status=1).stdout)
    assert not info["ready"] and info["missing_roots"] == 1
    assert not missing.exists()
    db = config.parent / "state.sqlite"
    with closing(sqlite3.connect(db)) as conn:
        conn.execute("pragma user_version = 99")
    blocked = command("doctor", status=1)
    assert "Traceback" not in blocked.stderr
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("pragma user_version").fetchone() == (99,)


def test_calibration_respects_unresolved_provider_receipts(home):
    config = Path(result("init", "--profile", "live")["configuration"])
    receipts = config.parent / "provider-quarantine"
    receipts.mkdir(exist_ok=True)
    entry = receipts / ("1" * 32 + ".json")
    with socket.socket() as unavailable:
        unavailable.bind(("127.0.0.1", 0))
        address = f"http://127.0.0.1:{unavailable.getsockname()[1]}"
        config.write_text(
            f'endpoint = "{address}"\nmodels = ["synthetic:4b"]\n', encoding="utf8"
        )
        record = {
            "schema": 1,
            "endpoint": address,
            "serial": False,
            "model": "synthetic:4b",
            "digest": "1" * 64,
        }
        entry.write_text(json.dumps(record), encoding="utf8")
        for action in ("benchmark", "calibrate"):
            rejected = command(action, "--profile", "live", status=1)
            assert "quarantined" in rejected.stderr
            assert json.loads(entry.read_text("utf8")) == record
    assert not (config.parent / "calibration.json").exists()


def test_experiment_uses_synthetic_records_and_temporary_stores(home):
    config = Path(result("init")["configuration"])
    private = home.parent / "private"
    private.mkdir()
    canary = "OWNER_RECORD_FOR_ISOLATION_CHECK"
    (private / "notes.md").write_text("NYX " + canary, encoding="utf8")
    config.write_text(
        f"roots = {json.dumps([str(private)], ensure_ascii=False)}\nhigh = 100\n",
        encoding="utf8",
    )
    result("index")
    out = home / "reports"
    command("experiment", "--profile", "demo", "--out", out)
    assert all(canary not in file.read_text("utf8") for file in out.glob("*.json"))
    assert json.loads((out / "run.json").read_text("utf8"))["synthetic"]
    cases = json.loads((out / "main.json").read_text("utf8"))
    assert {row["condition"] for row in cases} == {"complete", "missing", "conflicting"}
    assert all(row["simulated"] and row["mechanical"] for row in cases)
    assert any(row.get("restart_checkpoint") for row in cases)
    assert all(row["one_delivery"] and row["surfaced"] for row in cases)
    with closing(sqlite3.connect(config.parent / "state.sqlite")) as db:
        assert db.execute("select text from mem_records").fetchall() == [
            ("NYX " + canary,)
        ]
        for table in ("turns", "tasks", "intentions", "runs", "deliveries"):
            assert not db.execute(f"select 1 from {table}").fetchall()


@contextmanager
def service(folder):
    # A regular temporary file avoids blocking on readline during failed startup.
    log = folder / "startup.txt"
    with (
        log.open("wb") as stream,
        subprocess.Popen(
            [*CLI, "serve", "--port", "0"],
            stdin=subprocess.DEVNULL,
            stdout=stream,
            stderr=subprocess.PIPE,
        ) as proc,
    ):
        try:
            end = time.monotonic() + 20
            while True:
                assert proc.poll() is None, "Loopback service exited before pairing"
                lines = log.read_text("utf8").splitlines()
                if len(lines) >= 2:
                    break
                assert time.monotonic() < end, "No local pairing instructions"
                time.sleep(0.02)
            origin = lines[0].removeprefix("Open ").rstrip("/")
            assert re.fullmatch(r"http://127\.0\.0\.1:[1-9][0-9]*", origin)
            code = lines[1].removeprefix("Single-use pairing code ")
            assert len(code) >= 32
            with httpx.Client(
                base_url=origin, headers={"Origin": origin}, trust_env=False
            ) as client:
                assert client.get("/").status_code == 200
                assert client.get("/v1/status").status_code == 401
                auth = (
                    client.post("/v1/pair", json={"code": code})
                    .raise_for_status()
                    .json()
                )
                client.headers.update(
                    {
                        "Authorization": "Bearer " + auth["token"],
                        "X-Nyx-CSRF": auth["csrf"],
                    }
                )
                yield client
                control(client, "stop")
            assert proc.wait(timeout=15) == 0
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=10)


def control(client, action):
    state = client.get("/v1/status").raise_for_status().json()
    body = {
        "request_id": action + "-" + str(state["revision"]),
        "revision": state["revision"],
        "action": action,
    }
    return client.post("/v1/controls", json=body).raise_for_status().json()


def until(read):
    end = time.monotonic() + 10
    while time.monotonic() < end:
        if value := read():
            return value
        time.sleep(0.02)
    pytest.fail("Expected committed response did not appear")


def test_hud_restart_rotates_auth_and_reopens_profile(home):
    config = Path(result("init")["configuration"])
    with service(home) as client:
        control(client, "pause")
        client.post(
            "/v1/turns", json={"session": "kept", "request_id": "kept", "text": "Hello"}
        ).raise_for_status()
        config.write_text("background = false\n", encoding="utf8")
        before = client.headers["Authorization"]
        ticket = (
            client.post("/v1/restart", json={"request_id": "restart"})
            .raise_for_status()
            .json()
        )

        def reconnect():
            try:
                response = client.post("/v1/pair", json=ticket, timeout=2)
                return response.json() if response.status_code == 200 else None
            except httpx.TransportError:
                return None

        creds = until(reconnect)
        assert client.get("/v1/status").status_code == 401
        assert client.post("/v1/pair", json=ticket).status_code == 403
        client.headers.update(
            {"Authorization": "Bearer " + creds["token"], "X-Nyx-CSRF": creds["csrf"]}
        )
        assert client.headers["Authorization"] != before
        state = client.get("/v1/status").raise_for_status().json()
        assert state["mode"] == "paused" and state["background"] is False
        assert client.get("/v1/sessions").json()["items"][0]["session"] == "kept"


def test_headless_chat_and_restart_over_http(home):
    config = Path(result("init")["configuration"])
    root = home.parent / "evidence"
    root.mkdir()
    (root / "battery.md").write_text(
        "Synthetic evidence. Prototype battery lasted six hours.", encoding="utf8"
    )
    config.write_text(
        f"roots = {json.dumps([str(root)], ensure_ascii=False)}\nhigh = 100\n",
        encoding="utf8",
    )
    result("index")
    assert result("doctor")["search"] == 1
    with service(home) as client:
        assert "Profile in use" in command("backup", status=1).stderr
        assert control(client, "pause")["mode"] == "paused"
        for i, text in enumerate(
            (
                "The prototype battery lasted a long time.",
                "The battery keeps failing after the update.",
            )
        ):
            body = {"text": text, "request_id": f"request-{i}"}
            first = client.post("/v1/turns", json=body).raise_for_status().json()
            assert (
                client.post("/v1/turns", json=body).raise_for_status().json() == first
            )
            until(
                lambda: client.get("/v1/turns").json()["items"][-1]["status"] == "final"
            )
        assert not client.get("/v1/intentions").json()["items"]
        assert control(client, "resume")["mode"] == "running"
        (delivery,) = until(lambda: client.get("/v1/deliveries").json()["items"])
        assert delivery["status"] == "pending" and "six hours" in delivery["text"]
        assert "event: update" in client.get("/v1/events?once=true").text
    assert result("doctor")["mode"] == "stopped"
    with service(home) as client:
        greeting = {"request_id": "return", "text": "Hi"}
        assert client.post("/v1/turns", json=greeting).status_code == 409
        assert control(client, "resume")["mode"] == "running"
        client.post("/v1/turns", json=greeting).raise_for_status()
        until(lambda: client.get("/v1/turns").json()["items"][-1]["status"] == "final")
        assert delivery["text"] in client.get("/v1/turns").json()["items"][-1]["text"]
        assert len(client.get("/v1/turns").json()["items"]) == 6
