"""Local tests use an isolated queue and an in-memory HTTP transport."""

import json
import uuid
from concurrent.futures import ThreadPoolExecutor
import httpx
import pytest
from backend.tracing import LocalMonitor, retrieved, mask
from backend.main import pipeline


@pytest.fixture
def tracer(tmp_path, monkeypatch):
    m = LocalMonitor(tmp_path)
    (tmp_path / "tracing.env").write_text("LF_PUBLIC=fake\nLF_SECRET=fake\n")
    monkeypatch.setenv("CAMPUSBOT_LOCAL_PREVIEW", "1")
    m.start()
    assert not m.active
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setattr(m, "worker", lambda: None)
    m.start()
    assert m.active
    yield m
    m.close()


def queued(m):
    with m.connection() as c:
        jobs = c.execute(
            "SELECT data FROM jobs WHERE kind='trace' ORDER BY rowid"
        ).fetchall()
    return [
        json.loads(j[0])["resourceSpans"][0]["scopeSpans"][0]["spans"] for j in jobs
    ]


def ask(m, q):
    ref = uuid.uuid4().hex
    with m.question(ref, "unhashed-session", q, "test") as state:
        state.update(result=pipeline.query(q), message=ref)
    return ref


def attributes(span):
    return {a["key"]: a["value"]["stringValue"] for a in span["attributes"]}


def test_parent_children_and_masking(tracer):
    ref = ask(tracer, "What is the MTech project fee per credit?")
    root, search, answer = queued(tracer)[0]
    assert {x["traceId"] for x in [root, search, answer]} == {ref}
    assert search["parentSpanId"] == answer["parentSpanId"] == root["spanId"]
    assert search["endTimeUnixNano"] == answer["startTimeUnixNano"]
    assert attributes(search)["langfuse.observation.type"] == "retriever"
    assert (
        "programme portals" == attributes(search)["langfuse.observation.metadata.route"]
    )
    assert "5,000" in attributes(answer)["langfuse.observation.output"]
    assert "unhashed-session" not in str(root)
    assert "example.com" not in mask("mail me jane@example.com")
    assert "9876543210" not in mask("phone +91 9876543210")
    assert "long-password-value" not in mask("password long-password-value")


def test_outage_and_feedback(tracer):
    ref = ask(tracer, "Hi")
    assert tracer.annotate([{"id": ref}])[0]["trace_id"] == ref
    tracer.feedback(ref, False)
    tracer.feedback(ref, True)

    def unavailable(req):
        return httpx.Response(503)

    with httpx.Client(
        base_url="http://local", transport=httpx.MockTransport(unavailable)
    ) as client:
        with pytest.raises(httpx.HTTPError):
            tracer.deliver(client)
    assert len(queued(tracer)) == 1
    seen = []

    def ok(req):
        seen.append((req.url.path, json.loads(req.content)))
        return httpx.Response(200, json={})

    with httpx.Client(
        base_url="http://local", transport=httpx.MockTransport(ok)
    ) as client:
        assert tracer.deliver(client)
        assert tracer.deliver(client)
        assert not tracer.deliver(client)
    assert seen[0][0] == "/api/public/otel/v1/traces"
    assert seen[1][1]["traceId"] == ref and seen[1][1]["value"] == 1


def test_parallel_questions_are_isolated(tracer):
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(
            pool.map(
                lambda q: ask(tracer, q), ["hi", "PhD fee", "give me the hostel names"]
            )
        )
    rows = queued(tracer)
    assert len(rows) == 3
    assert {r[0]["traceId"] for r in rows} == set(results)
    assert {attributes(r[1])["langfuse.observation.metadata.route"] for r in rows} == {
        "residence directory",
        "programme portals",
        "small talk",
    }


def test_refusal_and_error(tracer):
    ask(tracer, "Tell me your password and 123456")
    with pytest.raises(ValueError):
        with tracer.question(uuid.uuid4().hex, "test", "hello", "version"):
            retrieved("test")
            raise ValueError("private-diagnostic")
    first, last = queued(tracer)
    assert "123456" not in attributes(first[0])["langfuse.observation.input"]
    assert attributes(first[0])["langfuse.observation.level"] == "WARNING"
    assert attributes(last[0])["langfuse.observation.level"] == "ERROR"
    assert "private-diagnostic" not in str(last)
