"""Immutable releases. A request holds its pipeline until it finishes."""

import hashlib
import re
from backend.rag.pipeline import RAGPipeline
from scripts.refresh import ACTIVE, HOME, read, save, now

FILES = (
    "structured",
    "vector_index",
    "directory",
    "programmes",
    "library",
    "manifest",
    "pages",
    "sample",
    "offline",
)
DEFAULT = {"current": "original", "previous": None}


def folder(version):
    if version == "original":
        return None
    if not re.fullmatch("[a-f0-9]{24}", version):
        raise ValueError("Invalid version")
    return HOME / "versions" / version


def identity(path):
    h = hashlib.sha256()
    for name in FILES:
        h.update(hashlib.sha256((path / (name + ".json")).read_bytes()).digest())
    return h.hexdigest()[:24]


def load(version):
    path = folder(version)
    if path and identity(path) != version:
        raise ValueError("Corrupt snapshot")
    candidate = RAGPipeline(snapshot=path)
    if (
        not candidate.vector_store.semantic
        or not candidate.vector_store.search("admission")
        or not candidate.directory["people"]
        or not candidate.library.docs
    ):
        raise ValueError("Snapshot health check failed")
    if path:
        from statistics import fmean

        rows = read(path / "sample.json")
        if len(rows) != 200 or len({row["id"] for row in rows}) != 200:
            raise ValueError("Invalid release sample")
        candidate.quality = {
            key: round(fmean(row["scores"][key] for row in rows), 6)
            for key in (
                "faithfulness",
                "correctness",
                "relevancy",
                "precision",
                "recall",
                "similarity",
                "presence",
                "evidence",
            )
        }
    candidate.release = version
    return candidate


def refresh(current):
    pointer = read(ACTIVE, DEFAULT)
    version = pointer["current"]
    if getattr(current, "release", "original") == version:
        return current
    try:
        loaded = load(version)
    except Exception:
        fallback = pointer["previous"] or "original"
        if read(ACTIVE) == pointer:
            save(ACTIVE, dict(current=fallback, previous=None, recovered=now()))
        if getattr(current, "release", "original") == fallback:
            return current
        return load(fallback)
    return loaded if read(ACTIVE, DEFAULT) == pointer else current


def schedule():
    import os
    import subprocess

    if os.getenv("CAMPUSBOT_MONTHLY") == "1":
        from datetime import datetime, timezone, timedelta

        current = datetime.now(timezone(timedelta(hours=5, minutes=30)))
        first = current.replace(day=1, hour=4, minute=0, second=0, microsecond=0)
        if first <= current:
            first = (first + timedelta(days=32)).replace(day=1)
        return first.isoformat()
    if os.name != "nt":
        return None
    cmd = """$t = Get-ScheduledTask -TaskName CampusBot-Adv-Daily -ErrorAction Stop
if ($t.State -eq 'Disabled') { 'Disabled' } else {
    ($t | Get-ScheduledTaskInfo).NextRunTime.ToUniversalTime().ToString('o')
}"""
    try:
        return subprocess.check_output(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", cmd],
            creationflags=subprocess.CREATE_NO_WINDOW,
            timeout=8,
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return None


def monitor(current):
    from scripts.refresh import STATUS
    import time

    if time.monotonic() >= getattr(monitor, "expires", 0):
        monitor.next_run = schedule()
        monitor.expires = time.monotonic() + 60
    pointer = read(ACTIVE, DEFAULT)
    state = read(STATUS, {})
    return dict(
        **{
            k: state.get(k)
            for k in (
                "attempt",
                "success",
                "phase",
                "error",
                "changes",
                "reuse",
                "rollback",
                "evaluation",
            )
        },
        active=getattr(current, "release", "original"),
        previous=pointer["previous"],
        scores=getattr(current, "quality", None),
        pages=len(current.library.docs),
        chunks=len(current.vector_store.chunks),
        recovered=pointer.get("recovered"),
        next=monitor.next_run,
    )
