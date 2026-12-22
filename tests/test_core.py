import pytest

from nyx.core import Settings


def test_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("NYX_HOME", str(tmp_path))
    d = Settings.read("demo", True)
    assert d.demo and not d.roots and not d.models
    assert Settings.read("live", True).db != d.db
    with pytest.raises(ValueError):
        Settings(home=d.home, roots=[tmp_path])
