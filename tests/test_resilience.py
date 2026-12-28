import asyncio
import threading

from fastapi.testclient import TestClient

from backend import main
from backend import cloud_release


def test_homepage_while_cloud_loads(monkeypatch):
    started, resume = threading.Event(), threading.Event()
    active = main.pipeline
    calls = []

    def slow_fetch():
        calls.append(1)
        started.set()
        assert resume.wait(8)
        return active

    monkeypatch.setattr(main, "cloud", True)
    monkeypatch.setattr(main, "pipeline", None)
    monkeypatch.setattr(main, "cloud_deadline", 0)
    monkeypatch.setattr(main.db, "init_db", lambda: None)
    monkeypatch.setattr(cloud_release, "fetch", slow_fetch)
    with TestClient(main.app) as client:
        try:
            assert started.wait(3)
            assert "CampusBot" in client.get("/").text
            assert client.get("/healthz").status_code == 200
            assert main.pipeline is None
        finally:
            resume.set()
        assert client.get("/readyz").status_code == 200
        assert client.get("/api/status").status_code == 200
        assert len(calls) == 1


def test_cloud_first_load_can_recover(monkeypatch):
    active = main.pipeline
    monkeypatch.setattr(main, "cloud", True)
    monkeypatch.setattr(main, "pipeline", None)
    monkeypatch.setattr(main, "cloud_deadline", 0)
    monkeypatch.setattr(main.db, "init_db", lambda: None)
    monkeypatch.setattr(cloud_release, "fetch", unavailable)
    with TestClient(main.app) as client:
        assert client.get("/readyz").status_code == 503
        assert client.get("/").status_code == 200
        assert client.get("/api/status").status_code == 503
        monkeypatch.setattr(cloud_release, "fetch", lambda: active)
        main.cloud_deadline = 0
        assert client.get("/readyz").status_code == 200


def test_cloud_queue_limits_and_cancellation(monkeypatch):
    monkeypatch.setattr(main, "cloud", True)
    monkeypatch.setattr(main, "slots", threading.BoundedSemaphore(1))
    monkeypatch.setattr(main, "waiting", threading.BoundedSemaphore(1))
    monkeypatch.setattr(main, "queue_order", asyncio.Lock())

    async def burst():
        assert await main.reserve_answer()
        pending = asyncio.create_task(main.reserve_answer())
        await asyncio.sleep(0)
        assert not await main.reserve_answer()
        pending.cancel()
        await asyncio.gather(pending, return_exceptions=True)
        asyncio.get_running_loop().call_later(0.01, main.slots.release)
        assert await main.reserve_answer()
        main.slots.release()

    asyncio.run(burst())


def unavailable(*args, **kwargs):
    raise ConnectionError("private diagnostic")


def test_database_unavailable(monkeypatch):
    with TestClient(main.app, headers={"X-Campus-Request": "1"}) as client:
        monkeypatch.setattr(main.db, "spend", unavailable)
        r = client.post("/api/auth/guest")
        assert r.status_code == 503
        assert r.headers["X-Request-ID"] == r.json()["ref"]
        assert "private diagnostic" not in r.text
        assert client.get("/healthz").status_code == 200


def test_capacity_and_metrics_recovery(monkeypatch):
    with TestClient(main.app, headers={"X-Campus-Request": "1"}) as client:
        client.post("/api/auth/guest").raise_for_status()
        sid = client.post("/api/sessions", json={}).json()["session"]["id"]
        path = "/api/sessions/" + sid
        slots = threading.BoundedSemaphore(1)
        monkeypatch.setattr(main, "slots", slots)
        calls = []

        def spend(key, *args):
            calls.append(key)
            return not key.startswith("minute:")

        monkeypatch.setattr(main.db, "spend", spend)

        def ask():
            return client.post(path + "/message", json={"content": "B.Tech fees"})

        with slots:
            busy = ask()
            assert busy.status_code == 503 and busy.headers["Retry-After"] == "2"
            assert not any(k.startswith(("minute:", "day:")) for k in calls)
        assert ask().status_code == 429
        monkeypatch.setattr(main.db, "spend", lambda *args: True)
        monkeypatch.setattr(main.db, "record", unavailable)
        assert ask().status_code == 200
        assert len(client.get(path).json()["messages"]) == 2
