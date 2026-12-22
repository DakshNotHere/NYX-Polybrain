import sqlite3

import pytest
from filelock import Timeout

from nyx.core import Settings
from nyx.store import Limit, Store


class Time:
    stamp = 100

    @classmethod
    def now(cls):
        return cls.stamp


def test_fencing(tmp_path):
    cfg = Settings(home=tmp_path)
    s = Store(cfg, Time)
    with pytest.raises(Timeout):
        Store(cfg)
    s.enqueue("scan", {})
    t = s.claim()
    assert s.claim() is None
    Time.stamp += 31
    new = s.claim()
    assert not s.current(t) and s.current(new)
    with pytest.raises(RuntimeError):
        s.finish(t, "late", [])
    s.reserve(new, "reflection", "test", {}, 30)
    s.close()
    s = Store(cfg, Time)
    assert s.one("select * from daily")["tokens"] == 30
    assert s.one("select * from runs")["status"] == "interrupted"
    latest = s.claim()
    assert latest["revision"] == 3 and not s.current(new)
    with pytest.raises(Limit):
        s.reserve(latest, "role", "model", {}, 60000)
    s.finish(latest, "done", [])
    s.close()


def test_backup_rollback(tmp_path):
    cfg = Settings(home=tmp_path)
    s = Store(cfg)
    with pytest.raises(ValueError), s.tx():
        s.event("rollback")
        raise ValueError
    assert not s.rows("select * from events")
    b = tmp_path / "snapshot"
    s.backup(b)
    s.q("pragma user_version=99")
    s.close()
    with pytest.raises(RuntimeError):
        Store(cfg)
    r = sqlite3.connect(b)
    w = sqlite3.connect(cfg.db)
    r.backup(w)
    w.close()
    r.close()
    restored = Store(cfg)
    assert restored.profile()["core"]
    restored.close()
