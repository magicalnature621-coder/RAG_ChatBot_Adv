import json
import httpx
import pytest

from backend.rag import groq
from backend.rag.llm import LLMProvider
from scripts.quality import RefreshMeter


@pytest.fixture
def pool(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    for i in range(1, 6):
        monkeypatch.setenv("GROQ_API_KEY" + (f"_{i}" if i > 1 else ""), f"mock-{i}")
    monkeypatch.setattr(LLMProvider, "_reserve", staticmethod(lambda n: True))
    monkeypatch.setattr("backend.database.reconcile_tokens", lambda *a: None)
    monkeypatch.setattr(httpx, "post", lambda *a, **kw: pytest.fail("no live requests"))
    return groq.keys()


def error(status):
    response = httpx.Response(
        status,
        request=httpx.Request("POST", groq.ENDPOINT),
        headers={"retry-after": "90"},
    )
    response.raise_for_status()


def generate(provider, keys):
    excerpt = "The M.Tech programme runs for six semesters over three to five years."
    local = dict(
        answer=excerpt,
        sources=[
            dict(
                title="Course", snippet=excerpt, url="https://mtech.iiitkottayam.ac.in/"
            )
        ],
        provider="local",
    )
    return provider.generate(keys, "How long is M.Tech?", local)


def success():
    return json.dumps(
        {
            "parts": [
                {
                    "source": 1,
                    "text": "The M.Tech programme runs for six semesters over three to five years.",
                }
            ]
        }
    ), 10


def test_five_credentials_and_per_key_cooldown(pool, monkeypatch, caplog):
    calls = []

    def request(key, *args):
        calls.append(key)
        if len(calls) == 1:
            raise httpx.ConnectError(key)
        if len(calls) < 5:
            error([0, 0, 401, 403, 502][len(calls)])
        return success()

    monkeypatch.setattr(groq, "request", request)
    engine = LLMProvider()
    for _ in range(2):
        assert generate(engine, pool[0])["provider"] == "groq"
    assert calls == [*pool, pool[-1]] and len(pool) == 5
    assert "mock-" not in caplog.text
    assert groq.credentials({"GROQ_API_KEY": " x ", "GROQ_API_KEY_4": "x"}) == ("x",)


@pytest.mark.parametrize("status", [400, 429])
def test_shared_rejection(pool, monkeypatch, status):
    calls = []

    def request(key, *args):
        calls.append(key)
        error(status)

    monkeypatch.setattr(groq, "request", request)
    provider = LLMProvider()
    assert generate(provider, pool)["provider"] == "fallback"
    if status == 429:
        assert generate(provider, pool)["fallback_reason"] == "cooldown"
    assert calls == [pool[0]]


def test_uncached_replay_and_failure(tmp_path, pool, monkeypatch):
    def request(key, *args):
        if key == pool[0]:
            error(401)
        return success()

    monkeypatch.setattr(groq, "request", request)
    meter = RefreshMeter(tmp_path, True)
    assert generate(meter, pool)["provider"] == "groq"
    assert meter.calls == 2
    offline = RefreshMeter(tmp_path, False)
    assert generate(offline, "offline-replay")["provider"] == "groq"
    assert offline.calls == 0
    empty = tmp_path / "missing"
    empty.mkdir()
    monkeypatch.setattr(groq, "request", lambda *a: error(429))
    with pytest.raises(RuntimeError, match="Missing completion"):
        generate(RefreshMeter(empty, True), pool)
    assert not list(empty.iterdir())


def test_shared_budget(pool, monkeypatch):
    calls = []

    def request(key, *args):
        calls.append(key)
        error(401)

    monkeypatch.setattr(groq, "request", request)
    provider = LLMProvider()
    monkeypatch.setattr(provider, "_reserve", lambda n: not calls)
    assert generate(provider, pool)["fallback_reason"] == "daily budget"
    assert calls == [pool[0]]


def test_remote_readiness_is_mandatory(monkeypatch):
    from scripts.refresh_worker import ready

    monkeypatch.setenv("REFRESH_READY_URL", "http://web:8000/readyz")
    monkeypatch.setenv("APP_ORIGIN", "https://campus.example")

    def unreachable(url, headers, **kw):
        assert headers["Host"] == "campus.example"
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx, "get", unreachable)
    with pytest.raises(httpx.ConnectError):
        ready()


def test_short_admission_render_is_not_cached():
    from scripts.collect_site import rendered

    assert not rendered(
        "admission", "Administration\nHead of Department\nFaculty\nTechnical"
    )
    assert not rendered("admission", "Tuition Fee | 1,59,800/-")
    assert not rendered("other", "IIIT Kottayam")
    assert rendered("other", "A valid institute page")
