"""Publish one verified serving bundle and refresh it on demand on ephemeral hosts."""

import gzip
import hashlib
import json
import math
import tempfile
from pathlib import Path

from backend import database as db, releases
from backend.rag import embeddings
from scripts.refresh import ACTIVE, STATUS, read, save


def vectors(path):
    chunks = read(path / "vector_index.json")["chunks"]
    return embeddings.cache_path([chunk["text"] for chunk in chunks])


def publish():
    version = read(ACTIVE)["current"]
    path = releases.folder(version)
    report = read(path / "evaluation.json")
    candidate = releases.load(version)
    if (
        report["offline"] != 128
        or report["affected"] + report["reused"] != 200
        or report["stale"]
        or report["missing"]
        or set(report["delta"]) != set(candidate.quality)
        or any(not math.isfinite(x) or x < -1e-10 for x in report["delta"].values())
    ):
        raise ValueError("Release failed quality checks")
    files = {k: (path / (k + ".json")).read_bytes().decode() for k in releases.FILES}
    cache = vectors(path)
    status = read(STATUS, {})
    data = dict(
        files=files,
        cache=cache.name,
        evaluation=report,
        success=status.get("success"),
        phase=status.get("phase", "verified"),
    )
    payload = gzip.compress(json.dumps(data, ensure_ascii=False).encode())
    matrix = cache.read_bytes()
    digest = hashlib.sha256(payload + matrix).hexdigest()
    db.execute(
        """CREATE TABLE IF NOT EXISTS campusbot_release (
        id integer PRIMARY KEY CHECK (id=1), version text NOT NULL,
        payload bytea NOT NULL, matrix bytea NOT NULL, digest text NOT NULL)"""
    )
    db.execute(
        """INSERT INTO campusbot_release VALUES (1,?,?,?,?)
        ON CONFLICT(id) DO UPDATE SET version=excluded.version,
        payload=excluded.payload, matrix=excluded.matrix, digest=excluded.digest""",
        version,
        payload,
        matrix,
        digest,
    )
    print("Published verified bundle", version, len(payload) + len(matrix))


def fetch(current=None):
    old = getattr(current, "release", "")
    row = db.row(
        "SELECT version,payload,matrix,digest FROM campusbot_release WHERE id=1 AND version<>?",
        old,
    )
    if not row:
        if current is None:
            raise RuntimeError("Missing verified cloud release")
        return current
    version, payload, matrix = row["version"], row["payload"], row["matrix"]
    if hashlib.sha256(payload + matrix).hexdigest() != row["digest"]:
        raise ValueError("Invalid release checksum")
    data = json.loads(gzip.decompress(payload))
    destination = releases.folder(version)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        stage = Path(tmp) / "bundle"
        stage.mkdir()
        for k in releases.FILES:
            (stage / (k + ".json")).write_bytes(data["files"][k].encode())
        if releases.identity(stage) != version:
            raise ValueError("Invalid cloud release")
        cache = vectors(stage)
        if cache.name == data["cache"] and not cache.exists():
            temp = Path(tmp) / "matrix"
            temp.write_bytes(matrix)
            temp.replace(cache)
        if not destination.exists():
            stage.rename(destination)
    candidate = releases.load(version)
    save(STATUS, {k: data[k] for k in ("phase", "success", "evaluation")})
    save(ACTIVE, dict(current=version, previous=old or None))
    return candidate


if __name__ == "__main__":
    publish()
