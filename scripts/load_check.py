"""Bounded in-process capacity smoke test, with four simulated users."""

import os
import tempfile
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import time
import math


def main():
    with tempfile.TemporaryDirectory() as temp:
        os.environ["COLLEGE_RAG_DB_PATH"] = str(Path(temp) / "load.db")
        os.environ["LLM_PROVIDER"] = "local"
        os.environ["PYTHON_DOTENV_DISABLED"] = "1"
        for key in ["DATABASE_URL", "POSTGRES_URL", "APP_ENV", "VERCEL"]:
            os.environ.pop(key, None)
        from fastapi.testclient import TestClient
        from backend.main import app

        def run(index):
            client = TestClient(
                app, headers={"X-Campus-Request": "1"}, client=(f"load-{index}", 123)
            )
            client.post("/api/auth/guest").raise_for_status()
            sid = client.post("/api/sessions", json={}).json()["session"]["id"]
            path = f"/api/sessions/{sid}"
            durations = []
            queries = [
                "Hostel facilities",
                "Placement offers in 2025-26",
                "M.Tech cyber security",
                "Which B.Tech branches are offered?",
                "PhD programme",
                "Internet speed",
                "What is Wildbeats?",
                "B.Tech fees",
                "Anti-ragging documents",
                "How many hostels are there?",
            ]
            for q in queries[index:] + queries[:index]:
                start = time.perf_counter()
                r = client.post(path + "/message", json={"content": q})
                r.raise_for_status()
                assert r.json()["message"]["content"]
                durations.append(time.perf_counter() - start)
            assert len(client.get(path).json()["messages"]) == 20
            assert len(client.get("/api/sessions").json()["sessions"]) == 1
            return durations

        with ThreadPoolExecutor(max_workers=4) as pool:
            samples = sorted(t for group in pool.map(run, range(4)) for t in group)
        print(
            "4 users,",
            len(samples),
            "successful HTTP responses, p95",
            round(1000 * samples[math.ceil(0.95 * len(samples)) - 1]),
            "ms",
        )


if __name__ == "__main__":
    main()
