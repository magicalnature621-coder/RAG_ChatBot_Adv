"""
Offline tests: no network, no LLM calls, no crawling. Run with `pytest tests`.
"""

import threading
import os
import uuid

import pytest
from fastapi.testclient import TestClient


from backend.main import app
from backend.rag.llm import LLMProvider
from backend.rag.vector_store import VectorStore

client = TestClient(app, headers={"X-Campus-Request": "1"})
from backend.auth import COOKIE


def _register(prefix="user"):
    name = f"{prefix}_{uuid.uuid4().hex[:8]}"
    res = client.post(
        "/api/auth/register",
        json={"username": name, "password": "test-password-for-suite"},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    return body["user"], {"Cookie": f"{COOKIE}={res.cookies[COOKIE]}"}


@pytest.fixture(autouse=True)
def local_llm():
    # Never call a real model from tests, even if .env holds an API key.
    os.environ["LLM_PROVIDER"] = "local"
    yield


def test_forged_token_is_rejected():
    user, _ = _register()
    res = client.get("/api/auth/me", headers={"Cookie": f"{COOKIE}=not-a-session"})
    assert res.status_code == 401


def test_login_token_works_and_logout_revokes_it():
    user, headers = _register()
    assert (
        client.get("/api/auth/me", headers=headers).json()["user"]["id"] == user["id"]
    )
    assert client.post("/api/auth/logout", headers=headers).status_code == 200
    assert client.get("/api/auth/me", headers=headers).status_code == 401


def test_short_password_rejected():
    res = client.post(
        "/api/auth/register",
        json={"username": f"u_{uuid.uuid4().hex[:6]}", "password": "abc"},
    )
    assert res.status_code == 400


def test_config_and_sync_removed():
    assert client.post("/api/config", json={"llm_provider": "groq"}).status_code in (
        404,
        405,
    )
    assert client.post("/api/crawler/sync").status_code in (404, 405)


def test_config_rejects_unknown_provider():
    _, headers = _register()
    res = client.post("/api/config", json={"llm_provider": "skynet"}, headers=headers)
    assert res.status_code in (404, 405)


def test_cannot_delete_other_users_session_messages():
    _, owner = _register("owner")
    _, other = _register("other")
    sid = client.post("/api/sessions", json={}, headers=owner).json()["session"]["id"]
    client.post(
        f"/api/sessions/{sid}/message", json={"content": "hello"}, headers=owner
    )

    assert client.delete(f"/api/sessions/{sid}", headers=other).status_code == 404
    assert (
        len(client.get(f"/api/sessions/{sid}", headers=owner).json()["messages"]) == 2
    )


def test_chat_flow_in_local_mode():
    _, headers = _register()
    sid = client.post("/api/sessions", json={}, headers=headers).json()["session"]["id"]
    res = client.post(
        f"/api/sessions/{sid}/message",
        json={"content": "What B.Tech branches are offered?"},
        headers=headers,
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["provider"] == "local"
    assert body["message"]["content"]
    history = client.get(f"/api/sessions/{sid}", headers=headers).json()
    assert [m["role"] for m in history["messages"]] == ["user", "assistant"]
    assert history["session"]["title"] != "New Conversation"


def test_explicit_provider_choice_is_honored(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "g")
    monkeypatch.setenv("GEMINI_API_KEY", "m")
    llm = LLMProvider()

    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("LLM_FALLBACKS", "groq")
    assert llm._candidate_providers() == ["gemini", "groq"]

    os.environ["LLM_PROVIDER"] = "local"
    assert llm._candidate_providers() == []
    assert llm.get_active_provider() == "local"


def test_failed_provider_falls_back_and_reports_local(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "g")
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    llm = LLMProvider()
    monkeypatch.setattr(llm, "_call", lambda *args: ("", 0))
    chunk = {"text": "The hostel fee is 5000 per semester."}
    chosen, provider, _ = llm.select("hostel fee", [chunk])
    assert provider == "fallback" and chosen == [chunk]


def test_vector_store_concurrent_upsert_and_search(tmp_path):
    store = VectorStore(index_path=str(tmp_path / "idx.json"))
    text = " ".join(f"word{i} placement hostel fees" for i in range(300))
    errors = []

    def writer():
        try:
            for i in range(15):
                store.upsert_document(
                    f"doc{i % 3}", f"Doc {i}", text, f"https://x/{i % 3}"
                )
        except Exception as e:  # pragma: no cover
            errors.append(e)

    def reader():
        try:
            for _ in range(60):
                for r in store.search("placement fees", top_k=3):
                    assert r["doc_id"] in {"doc0", "doc1", "doc2"}
        except Exception as e:  # pragma: no cover
            errors.append(e)

    threads = [threading.Thread(target=writer)] + [
        threading.Thread(target=reader) for _ in range(3)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors, errors
    assert store.get_stats()["total_documents"] == 3


def test_keys_cannot_be_stored_by_browser():
    _, headers = _register()
    res = client.post(
        "/api/config", json={"groq_api_key": "test-value"}, headers=headers
    )
    assert res.status_code in (404, 405)
    assert "groq_api_key" not in client.get("/api/status").text


def test_provider_errors_are_private(monkeypatch, caplog):
    monkeypatch.setenv("GROQ_API_KEY", "sample")
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    llm = LLMProvider()

    def fail(*args):
        raise RuntimeError("private error")

    monkeypatch.setattr(llm, "_call", fail)
    chosen, provider, _ = llm.select("hostel fee", [{"text": "Hostel"}])
    assert provider == "fallback" and "private error" not in str(chosen) + caplog.text


def _degree_store(tmp_path):
    store = VectorStore(index_path=str(tmp_path / "idx.json"))
    pages = {
        "btech_cs_home": (
            "B.Tech Computer Science",
            "The B.Tech programme offers specializations in computer science and technology.",
        ),
        "btech_ai_home": (
            "B.Tech AI & Data Science",
            "B.Tech students specialize in AI. Admission to B.Tech is through JEE.",
        ),
        "mtech_home": (
            "M.Tech Programmes",
            "The institute offers M.Tech programmes with specializations for graduates.",
        ),
        "phd_home": (
            "PhD Admissions",
            "Ph.D admission is open in computer science and electronics research areas.",
        ),
    }
    for route, (title, text) in pages.items():
        store.upsert_document(
            f"https://x/#!/{route}", title, text, f"https://x/#!/{route}"
        )
    return store


def test_degree_names_are_single_tokens():
    from backend.rag.vector_store import tokenize_cleaned

    assert tokenize_cleaned("M.Tech, M Tech, Ph.D and B. Tech") == [
        "mtech",
        "mtech",
        "phd",
        "btech",
    ]


def test_search_finds_mtech_and_phd_pages_not_btech(tmp_path):
    store = _degree_store(tmp_path)
    urls = [
        r["source_url"]
        for r in store.search(
            "What M.Tech and PhD specializations are available?", top_k=2
        )
    ]
    assert any("mtech_home" in u for u in urls)
    assert any("phd_home" in u for u in urls)


def test_search_still_prefers_btech_pages_for_btech_questions(tmp_path):
    store = _degree_store(tmp_path)
    top = store.search("What B.Tech specializations are offered?", top_k=2)
    assert all("btech" in r["source_url"] for r in top)
