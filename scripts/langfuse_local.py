"""Prepare a private local Langfuse project. Never print credentials."""

from pathlib import Path
import secrets
import argparse
import subprocess
import time
import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / ".runtime"
ENV = STATE / "langfuse.env"
APP = STATE / "tracing.env"
LOGIN = STATE / "Langfuse-login.txt"
BASE = "http://127.0.0.1:3000"


def setup():
    STATE.mkdir(exist_ok=True)
    if not ENV.exists():
        config = {
            k: secrets.token_hex(32)
            for k in (
                "PG_PASS",
                "SALT",
                "ENCRYPTION_KEY",
                "AUTH_SECRET",
                "REDIS_PASS",
                "CH_PASS",
                "S3_PASS",
            )
        }
        config.update(
            OWNER_PASSWORD=secrets.token_urlsafe(24) + "-A8x!",
            LF_PUBLIC="pk-lf-" + secrets.token_hex(16),
            LF_SECRET="sk-lf-" + secrets.token_hex(32),
        )
        with ENV.open("x", encoding="utf8") as f:
            f.writelines(f"{k}={v}\n" for k, v in config.items())
    values = dotenv_values(ENV, interpolate=False)
    if not LOGIN.exists():
        with LOGIN.open("x", encoding="utf8") as f:
            f.write(
                f"Local Langfuse only\n{BASE}\nEmail: owner@campusbot.local\nInitial password: {values['OWNER_PASSWORD']}\nKeep this file private.\n"
            )
    return values


def enable():
    config = dotenv_values(ENV, interpolate=False)
    with httpx.Client(base_url=BASE, trust_env=False, timeout=8) as client:
        response = client.get(
            "/api/public/projects", auth=(config["LF_PUBLIC"], config["LF_SECRET"])
        )
        response.raise_for_status()
        if not any(p["id"] == "campusbot" for p in response.json()["data"]):
            raise RuntimeError("Local CampusBot project not initialized")
    APP.write_text(
        "LF_PUBLIC="
        + config["LF_PUBLIC"]
        + "\nLF_SECRET="
        + config["LF_SECRET"]
        + "\n",
        encoding="utf8",
    )
    print("Verified the local project. Start or restart CampusBot to enable tracing.")


def compose(action):
    subprocess.run(
        [
            "docker",
            "compose",
            "--env-file",
            str(ENV),
            "-f",
            str(ROOT / "compose.langfuse.yml"),
            *action,
        ],
        cwd=ROOT,
        check=True,
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action", choices=["prepare", "start", "stop", "enable", "disable"]
    )
    action = parser.parse_args().action
    if action == "disable":
        APP.unlink(missing_ok=True)
        print("Restart CampusBot to turn off tracing.")
    elif action == "stop":
        compose(["stop"])
    elif action == "enable":
        enable()
    else:
        setup()
        if action == "start":
            compose(["up", "-d"])
            for _ in range(90):
                try:
                    enable()
                    return
                except (httpx.HTTPError, RuntimeError):
                    time.sleep(3)
            raise SystemExit("Check local Langfuse health and run enable when ready.")


if __name__ == "__main__":
    main()
