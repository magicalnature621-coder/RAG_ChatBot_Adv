import json
import pytest
from backend.crawler import scheduler, crawler
from backend import auth
from backend.rag import llm
from backend.main import app
from fastapi.testclient import TestClient


def test_secure_session_cookie(monkeypatch):
    monkeypatch.setattr(auth, "PROD", True)
    monkeypatch.setattr(auth, "COOKIE", "__Host-campus")
    c = TestClient(
        app, base_url="https://testserver", headers={"X-Campus-Request": "1"}
    )
    created = c.post("/api/auth/guest")
    assert all(
        x in created.headers["set-cookie"].lower()
        for x in (
            "__host-campus=",
            "secure",
            "httponly",
            "samesite=strict",
            "max-age=43200",
            "path=/",
        )
    )
    assert c.get("/api/auth/me").status_code == 200
    assert c.post("/api/auth/logout").status_code == 200
    assert c.get("/api/auth/me").status_code == 401


@pytest.mark.parametrize("name", ["gemini", "groq", "openai"])
def test_remote_contract(monkeypatch, name):
    monkeypatch.setenv("LLM_PROVIDER", name)
    monkeypatch.setenv(name.upper() + "_API_KEY", "placeholder-value")

    class Good:
        def raise_for_status(self):
            pass

        def json(self):
            if name == "gemini":
                return {
                    "candidates": [{"content": {"parts": [{"text": "[0]"}]}}],
                    "usageMetadata": {"totalTokenCount": 15},
                }
            return {
                "choices": [{"message": {"content": "[0]"}}],
                "usage": {"total_tokens": 15},
            }

    def fake(url, **kw):
        assert "placeholder-value" not in url
        assert "contact@example.edu" not in json.dumps(kw["json"])
        return Good()

    monkeypatch.setattr(llm.httpx, "post", fake)
    passage = [{"text": "This passage."}]
    assert llm.LLMProvider().select("contact@example.edu", passage) == (
        passage,
        name,
        15,
    )


def test_disabled_remote_budget(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "fake")
    monkeypatch.setenv("DAILY_REMOTE_CALLS", "0")
    p = llm.LLMProvider()
    monkeypatch.setattr(p, "_call", lambda *args: pytest.fail("Remote budget exceeded"))
    assert p.select("test", [{"text": "Text"}])[1] == "fallback"


def test_reject_failed_candidate(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    (tmp_path / "frontend").mkdir()
    files = [
        data / "vector_index.json",
        data / "structured.json",
        tmp_path / "frontend/evaluation.json",
    ]
    for path in files:
        path.write_text('{"chunks":[0]}')

    def refresh(folder):
        for f in files[:2]:
            (folder / f.name).write_text('{"chunks":[1]}')

    def fail(*args, **kwargs):
        raise ValueError("bad snapshot")

    monkeypatch.setattr(scheduler, "refresh", refresh)
    monkeypatch.setattr(scheduler, "DATA", data)
    monkeypatch.setattr(scheduler.subprocess, "run", fail)
    with pytest.raises(ValueError, match="bad snapshot"):
        scheduler.main()
    assert all(json.loads(p.read_text())["chunks"] == [0] for p in files)


def test_reject_ocr_required(tmp_path):
    from pypdf import PdfWriter

    pdf = tmp_path / "notice.pdf"
    w = PdfWriter()
    w.add_blank_page(100, 100)
    w.write(pdf)
    with pytest.raises(ValueError, match="OCR"):
        list(crawler.pdf_text(pdf))


def test_snapshot_generation(tmp_path):
    pages = {
        route: "The institute publishes teaching information for all academic years."
        for route in crawler.ROUTES
    }
    records = [dict(name="Prof. Test", designation="Teacher", phone="0123456789")] * 50
    table = {
        str(year): {"average": "11", "highest": "22", "offers": "45", "placed": "40"}
        for year in range(2023, 2026)
    }
    crawler.build(pages, records, table, "2026-12-20", tmp_path)
    d = json.loads((tmp_path / "structured.json").read_text())
    assert "phone" not in d["faculty"][0]
    assert (
        d["version"]
        == json.loads((tmp_path / "vector_index.json").read_text())["version"]
    )
    pages["admission"] = ""
    with pytest.raises(ValueError):
        crawler.build(pages, records, table, "", tmp_path)
