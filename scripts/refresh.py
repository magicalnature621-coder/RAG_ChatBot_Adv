"""Single-writer refresh supervisor."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
HOME = ROOT / ".runtime/refresh"
STATUS = HOME / "status.json"
ACTIVE = HOME / "active.json"


def now():
    return datetime.now(timezone.utc).isoformat()


def read(path, default=None):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(f".{os.getpid()}.tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False), encoding="utf8")
    temp.replace(path)


def update(**values):
    save(STATUS, {**read(STATUS, {}), **values})


@contextmanager
def exclusive(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action", choices=["run", "status", "rollback"], nargs="?", default="run"
    )
    action = parser.parse_args().action
    if action == "status":
        print(read(STATUS, {}), read(ACTIVE, {}))
        return 0
    with exclusive(HOME / "run.lock"):
        update(
            attempt=now(),
            phase=action,
            error=None,
            changes=None,
            evaluation=None,
            reuse=None,
        )
        env = dict(
            os.environ,
            PLAYWRIGHT_BROWSERS_PATH=os.getenv(
                "PLAYWRIGHT_BROWSERS_PATH", str(ROOT / ".runtime/browsers")
            ),
            CAMPUSBOT_LOCAL_PREVIEW="0",
        )
        if env.get("REFRESH_GROQ") != "1":
            for name in list(env):
                if name.startswith("GROQ_API_KEY"):
                    del env[name]
        for attempt in range(2):
            with (HOME / "worker.log").open("ab") as log:
                try:
                    result = subprocess.run(
                        [sys.executable, "-u", "-m", "scripts.refresh_worker", action],
                        cwd=ROOT,
                        env=env,
                        stdout=log,
                        stderr=log,
                        timeout=10800 if os.name == "posix" else 3000,
                    )
                except subprocess.TimeoutExpired:
                    update(error="Worker timeout", phase="failed")
                    return 1
            if not result.returncode:
                return 0
            if result.returncode != 75 or attempt:
                break
            time.sleep(15)
        state = read(STATUS)
        update(
            phase="failed",
            error=state.get("error") or "Failed during " + state["phase"],
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
