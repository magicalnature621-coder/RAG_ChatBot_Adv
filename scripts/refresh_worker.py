"""Called by the locked refresh supervisor."""

import os
import sys
import time
import traceback
import shutil

import httpx
from backend import releases
from scripts.collect_site import CACHE, collect
from scripts.refresh import HOME, ACTIVE, STATUS, now, read, save, update
from scripts.stage import stage
from scripts.quality import run

WORK = HOME / "work"


def ready():
    try:
        response = httpx.get(
            os.getenv("REFRESH_READY_URL", "http://127.0.0.1:8000/readyz"),
            headers={"Host": os.environ["APP_ORIGIN"].split("//")[-1]}
            if os.getenv("REFRESH_READY_URL")
            else {},
            timeout=4,
            trust_env=False,
        )
    except httpx.ConnectError:
        if os.getenv("REFRESH_READY_URL"):
            raise
        return None
    response.raise_for_status()
    return response.json()["release"]


def promote(version, pointer):
    update(phase="loading")
    releases.load(version)
    online = ready() is not None
    record = dict(current=version, previous=pointer["current"])
    save(ACTIVE, record)
    try:
        if online:
            for _ in range(60):
                time.sleep(2)
                if read(ACTIVE) != record:
                    raise RuntimeError("Rejected by app")
                if ready() == version:
                    return
            raise TimeoutError("Reload timed out")
    except BaseException:
        save(ACTIVE, pointer)
        update(rollback=now())
        raise


def build_id():
    from scripts.snapshot import digest
    from scripts.refresh import ROOT

    return digest(
        [
            p.read_text(encoding="utf8")
            for d in ("backend", "scripts")
            for p in sorted((ROOT / d).rglob("*.py"))
        ]
        + [p.read_text() for p in sorted((ROOT / "models").glob("*.version"))]
        + [read(ROOT / "frontend/ragas-sample.json")]
    )


def execute(action):
    pointer = read(ACTIVE, releases.DEFAULT)
    previous = releases.folder(pointer["current"])
    if action == "rollback":
        if not pointer["previous"]:
            raise ValueError("No previous version")
        promote(pointer["previous"], pointer)
        update(phase="rolled back", rollback=now())
        return
    local = previous or CACHE.parent
    update(phase="collecting", error=None)
    site = WORK / "site"
    # Resume only this source generation, and never mix yesterday's pages.
    checkpoint = WORK / "started.json"
    started = read(checkpoint, {})
    resume = started.get("base") == pointer["current"] and time.time() - started.get(
        "time", 0
    ) < (2 * 86400 if os.name == "posix" else 7200)
    if not resume:
        if WORK.exists():
            # Only the disposable, unpromoted work tree expires.
            if WORK.resolve().parent != HOME.resolve():
                raise ValueError("Unexpected stage path")
            shutil.rmtree(WORK)
        save(checkpoint, dict(time=time.time(), base=pointer["current"]))
    collect(
        reuse=resume, cache=site, previous=read(local / "site/routes.json"), strict=True
    )
    update(phase="validating")
    delta, reuse = stage(WORK, previous)
    (WORK / "evaluation.json").unlink(missing_ok=True)
    update(changes=delta, reuse=reuse, phase="offline and RAGAS")
    unchanged = (
        not any(delta.values())
        and all(
            read(WORK / (name + ".json")) == read(local / (name + ".json"))
            for name in ("programmes", "directory", "library")
        )
        and read(WORK / "structured.json")["version"]
        == read((previous or CACHE.parent.parent / "data") / "structured.json")[
            "version"
        ]
    )
    if unchanged and previous:
        # Immutable snapshot already passed both gates. Recheck on code changes.
        if read(previous / "build.json") == build_id():
            update(
                phase="unchanged",
                success=now(),
                evaluation=dict(
                    reused=200,
                    affected=0,
                    stale=0,
                    missing=0,
                    offline=read(previous / "offline.json")["passed"],
                    delta=dict.fromkeys(read(previous / "evaluation.json")["delta"], 0),
                ),
            )
            checkpoint.unlink()
            return
    from backend.rag.pipeline import RAGPipeline

    evaluation = run(
        RAGPipeline(snapshot=WORK), WORK, read(local / "library.json"), previous
    )
    update(evaluation=evaluation)
    checkpoint.unlink()
    if unchanged:
        update(phase="unchanged", success=now())
        return
    save(WORK / "build.json", build_id())
    version = releases.identity(WORK)
    destination = releases.folder(version)
    destination.parent.mkdir(exist_ok=True)
    WORK.rename(destination)
    promote(version, pointer)
    update(phase="promoted", success=now())


def main():
    os.environ["LLM_PROVIDER"] = "local"
    try:
        execute(sys.argv[1])
        return 0
    except (Exception, SystemExit):
        traceback.print_exc()
        phase = read(STATUS)["phase"]
        evaluation = (
            read(WORK / "evaluation.json") if phase == "offline and RAGAS" else None
        )
        update(error="Failed during " + phase, evaluation=evaluation)
        return 75 if phase == "collecting" else 1


if __name__ == "__main__":
    sys.exit(main())
