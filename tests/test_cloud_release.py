import json
from types import SimpleNamespace

import pytest

from backend import cloud_release as cloud


def test_cloud_round_trip(tmp_path, monkeypatch):
    root = tmp_path / "versions"
    source = tmp_path / "seed"
    source.mkdir()
    for key in cloud.releases.FILES:
        (source / f"{key}.json").write_bytes(b'{"chunks":[]}\r\n')
    version = cloud.releases.identity(source)
    report = dict(
        offline=128, reused=200, affected=0, missing=0, stale=0, delta={"precision": 0}
    )
    active = tmp_path / "active.json"
    monkeypatch.setattr(cloud, "ACTIVE", active)
    monkeypatch.setattr(cloud, "STATUS", tmp_path / "status.json")
    cloud.save(active, {"current": version})
    cache = tmp_path / "vectors.npy"
    cache.write_bytes(b"vectors")
    monkeypatch.setattr(cloud, "vectors", lambda path: cache)
    monkeypatch.setattr(cloud.releases, "folder", lambda v: source)
    app = SimpleNamespace(release=version, quality={"precision": 1})
    monkeypatch.setattr(cloud.releases, "load", lambda v: app)
    row = {}

    def execute(sql, *values):
        if values:
            row.update(zip(("version", "payload", "matrix", "digest"), values))

    monkeypatch.setattr(cloud.db, "execute", execute)
    monkeypatch.setattr(cloud.db, "row", lambda sql, old: {} if old == version else row)
    with pytest.raises(RuntimeError):
        cloud.fetch()
    path = source / "evaluation.json"
    cloud.save(path, dict(report, delta={"precision": -0.1}))
    with pytest.raises(ValueError):
        cloud.publish()
    assert not row
    cloud.save(path, report)
    cloud.publish()
    monkeypatch.setattr(cloud.releases, "folder", lambda v: root / v)
    active.unlink()
    cache.unlink()
    row["matrix"] = b"invalid"
    with pytest.raises(ValueError):
        cloud.fetch()
    assert not active.exists()
    row["matrix"] = b"vectors"
    assert cloud.fetch() is app
    assert cloud.fetch(app) is app
    assert cache.read_bytes() == b"vectors"
    assert cloud.releases.identity(root / version) == version
    assert json.loads(active.read_text())["current"] == version
