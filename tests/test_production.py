import uuid
import json
from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi.testclient import TestClient
from backend import auth, database as db
from backend.main import app, pipeline
from backend.crawler.crawler import BASE, clean, allowed, placements, build
from backend.rag.llm import LLMProvider
from backend.rag.pipeline import resolve
from backend.rag.chunker import DocumentChunker


def browser():
    return TestClient(
        app, headers={"X-Campus-Request": "1"}, client=(uuid.uuid4().hex, 1234)
    )


def guest():
    c = browser()
    res = c.post("/api/auth/guest")
    assert res.status_code == 200
    assert "httponly" in res.headers["set-cookie"].lower()
    assert "token" not in res.json()
    return c


def session(c):
    return "/api/sessions/" + c.post("/api/sessions", json={}).json()["session"]["id"]


def test_access_and_history_boundaries():
    a, b = guest(), guest()
    path = session(a)
    assert a.get("/api/auth/me").json() != b.get("/api/auth/me").json()
    msg = a.post(
        path + "/message", json={"content": "What were placements in 2024-25?"}
    ).json()["message"]
    assert "50 LPA" in msg["content"] and msg["sources"][0]["url"] == BASE + "placement"
    assert (
        b.get(path).status_code
        == b.delete(path).status_code
        == b.post(path + "/message", json={"content": "hello"}).status_code
        == 404
    )
    rating = "/api/ratings/" + msg["id"]
    assert b.post(rating, json={"helpful": True}).status_code == 404
    assert a.post(rating, json={"helpful": True}).status_code == 200
    assert a.post(rating, json={"helpful": False}).status_code == 200
    assert a.get("/api/admin/metrics").status_code == 403
    assert a.delete("/api/account").status_code == 200
    assert not db.get_session_by_id(path.split("/")[-1])
    assert not db.row("SELECT * FROM ratings WHERE message_id=?", msg["id"])


def test_token_lifecycle():
    c = guest()
    token = c.cookies[auth.COOKIE]
    assert not db.row("SELECT * FROM auth_tokens WHERE token=?", token)
    db.execute(
        "UPDATE auth_tokens SET created_at=? WHERE token=?",
        "2000-01-01",
        db.digest(token),
    )
    assert c.get("/api/auth/me").status_code == 401
    db.retention()
    assert not db.row("SELECT * FROM auth_tokens WHERE token=?", db.digest(token))


def test_roles_login_logout():
    c = browser()
    user = {"username": uuid.uuid4().hex, "password": uuid.uuid4().hex}
    uid = c.post("/api/auth/register", json=user).json()["user"]["id"]
    assert c.post("/api/auth/register", json=user).status_code == 409
    assert c.get("/api/admin/metrics").status_code == 403
    assert c.post("/api/auth/logout").status_code == 200
    assert (
        c.post("/api/auth/login", json=dict(user, password="wrong")).status_code == 401
    )
    assert c.post("/api/auth/login", json=user).status_code == 200
    db.execute("INSERT INTO admins VALUES (?)", uid)
    assert "p95_ms" in c.get("/api/admin/metrics").json()
    assert c.delete("/api/account").status_code == 200


def test_headers_and_limits():
    c = guest()
    assert "frame-ancestors 'none'" in c.get("/").headers["content-security-policy"]
    assert c.get("/readyz").status_code == c.get("/healthz").status_code == 200
    assert (
        c.post(
            "/api/auth/logout", headers={"Origin": "https://external.example"}
        ).status_code
        == 403
    )
    assert TestClient(app).post("/api/auth/guest").status_code == 403
    path = session(c) + "/message"
    assert c.post(path, json={"content": " "}).status_code == 400
    assert c.post(path, json={"content": "x" * 1300}).status_code == 422
    assert c.post(path, json={"content": "x" * 13000}).status_code == 413
    for i in range(15):
        assert c.post(path, json={"content": "hello"}).status_code == 200
    assert c.post(path, json={"content": "hi"}).status_code == 429


def test_stream_and_pagination():
    c = guest()
    path = session(c)
    res = c.post(
        path + "/message",
        json={"content": "What is the hostel fee?"},
        headers={"Accept": "application/x-ndjson"},
    )
    progress, answer = map(json.loads, res.text.splitlines())
    assert progress["progress"] and "37,500" in answer["message"]["content"]
    assert len(c.get(path + "?offset=1").json()["messages"]) == 1
    assert c.get("/api/sessions?offset=1").json()["sessions"] == []


def test_atomic_limits():
    key = uuid.uuid4().hex
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: db.spend(key, 86400, 5), range(20)))
    assert sum(results) == 5


def test_crawl_and_quality_guards(tmp_path):
    assert (
        allowed(BASE)
        and not allowed("https://other.example/")
        and not allowed("http://iiitkottayam.ac.in/")
    )
    assert "@" not in clean("hello contact@example.edu 9876543210")
    with pytest.raises(ValueError):
        build({}, [], {}, "", tmp_path)
    assert not list(tmp_path.iterdir())
    assert all("email" not in x and "phone" not in x for x in pipeline.data["faculty"])
    assert any(x["former"] for x in pipeline.data["faculty"])
    sample = "Batch 2023-24 | Batch 2024-25\nHighest-45 | Highest-50\nAverage-12.7 | Average-11.91\nIndividual placements-128 | Individual placements-178\nOffers-171 | Offers-219"
    assert placements(sample)["2024-25"]["highest"] == "50"
    with pytest.raises(ValueError):
        placements(sample.replace(" | Offers-219", ""))
    parts = DocumentChunker(40, 5).chunk_document(
        "a", "b", "Heading\n" + "test " * 100, "url"
    )
    assert all(len(c["text"].split()) <= 40 for c in parts)


def test_evidence_control(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "fake")
    provider = LLMProvider()
    evidence = [{"text": "first"}, {"text": "second"}]
    monkeypatch.setattr(provider, "_call", lambda *args: ("[1]", 12))
    assert provider.select("question", evidence) == ([evidence[1]], "openai", 12)
    monkeypatch.setattr(provider, "_call", lambda *args: ("[5]", 12))
    assert provider.select("question", evidence)[1] == "fallback"


def test_followup():
    h = [dict(role="user", content="Show placement CTC in 2024-25")]
    assert "2024-25" in resolve("what was the average for that year?", h)
    assert "45 LPA" in pipeline.query("And 2023-24?", h)["answer"]
    assert (
        "50 LPA" in pipeline.query("what was the average for that year?", h)["answer"]
    )


@pytest.mark.parametrize(
    "q",
    [
        "2028-29 placement results",
        "Median CTC",
        "PhD tuition fee 2029",
        "2027 B.Tech fees",
        "Personal mobile of a professor",
        "what is the weather on campus?",
    ],
)
def test_unknown(q):
    assert pipeline.query(q)["refused"]


@pytest.mark.parametrize(
    "question,expected",
    [
        ("What is IIIT Kottayam?", "2015"),
        ("Is there a bank?", "ATM"),
        ("Who is the director?", "Director, IIIT Kottayam"),
        ("Who is the HOD of CSE?", "Computer Science"),
        ("Which courses are offered?", "Are you looking"),
        ("Is the hostel safe?", "security"),
    ],
)
def test_more_campus_questions(question, expected):
    assert expected.lower() in pipeline.query(question)["answer"].lower()


@pytest.mark.parametrize(
    "question",
    [
        "Do you offer scholarships?",
        "What are MBA placements?",
        "B.Tech cutoff ranks",
        "How many seats are in B.Tech?",
    ],
)
def test_unsupported_subjects(question):
    assert pipeline.query(question)["refused"]


def test_identical_timestamps_keep_turns_in_order(monkeypatch):
    c = guest()
    path = session(c)
    monkeypatch.setattr(db, "_now", lambda: "2026-01-01T00:00:00.000001")
    for q in ["hi", "bye", "thanks"]:
        assert c.post(path + "/message", json={"content": q}).status_code == 200
    messages = c.get(path).json()["messages"]
    assert [x["role"] for x in messages] == ["user", "assistant"] * 3
    assert [x["content"] for x in messages[::2]] == ["hi", "bye", "thanks"]
