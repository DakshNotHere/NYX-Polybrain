"""Crash after stage fsync and immediately after no-clobber publication."""

from __future__ import annotations

import sqlite3
import subprocess
import sys

import pytest

from nyx.memory import Memory, install

CHILD = """
import os
import sqlite3
import sys
from pathlib import Path
from nyx import execution
from nyx.memory import Memory, install

home = Path(sys.argv[1])
db = sqlite3.connect(home / 'state.sqlite', isolation_level=None)
db.row_factory = sqlite3.Row
db.execute('PRAGMA journal_mode=WAL')
db.execute('PRAGMA synchronous=FULL')
install(db)
m = Memory(db, [], home/'exports')
publish = execution._publish_new

def crash(stage, dest):
    if sys.argv[2] == "after":
        publish(stage,dest)
    os._exit(73)

execution._publish_new = crash
m.publish("stable-operation", "Grounded proposal")
"""


@pytest.mark.parametrize("phase", ["before", "after"])
@pytest.mark.parametrize("_trial", range(10))
def test_hard_crash_around_publication(tmp_path, phase, _trial):
    process = subprocess.run(
        [sys.executable, "-c", CHILD, str(tmp_path), phase], timeout=20, check=False
    )
    assert process.returncode == 73
    db = sqlite3.connect(tmp_path / "state.sqlite", isolation_level=None)
    db.row_factory = sqlite3.Row
    try:
        install(db)
        output = tmp_path / "exports"
        memory = Memory(db, [], output)
        stats = memory.reconcile()
        if phase == "before":
            assert stats == {"pending": 1, "recovered": 0, "blocked": 0}
            assert list(output.iterdir()) == []
        else:
            assert stats == {"pending": 0, "recovered": 1, "blocked": 0}
        receipt = memory.publish("stable-operation", "Grounded proposal")
        assert receipt["verified"]
        assert list(output.iterdir()) == [output / receipt["name"]]
        assert (output / receipt["name"]).read_text() == "Grounded proposal"
        assert (
            db.execute(
                "SELECT count(*) FROM mem_artifacts WHERE state='verified'"
            ).fetchone()[0]
            == 1
        )
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        db.close()
