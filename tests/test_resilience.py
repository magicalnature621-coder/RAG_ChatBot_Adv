import threading

from fastapi.testclient import TestClient

from backend import main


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
