"""Offline Groq tests. No real key or outbound inference call needed."""

import json

import httpx
import pytest

from backend.main import pipeline
from backend.rag import groq
from backend.rag.llm import LLMProvider
from backend.tracing import mask


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "mock-provider-secret")
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    monkeypatch.setattr(pipeline, "llm", LLMProvider())
    monkeypatch.setattr(httpx, "post", lambda *a, **kw: pytest.fail("Unexpected POST"))


def test_live_key_file_only_in_local_preview(tmp_path, monkeypatch):
    file = tmp_path / "groq.env"
    monkeypatch.setattr(groq, "KEY_FILE", file)
    monkeypatch.setenv("CAMPUSBOT_LOCAL_PREVIEW", "1")
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    monkeypatch.setenv("APP_ENV", "development")
    assert groq.key() == ""
    file.write_text("GROQ_API_KEY=mock-private", encoding="utf-8-sig")
    assert pipeline.stats()["provider"] == "groq"
    assert "mock-private" not in json.dumps(pipeline.stats())
    monkeypatch.setenv("LLM_PROVIDER", "local")
    assert groq.key() == ""
    monkeypatch.delenv("LLM_PROVIDER")
    monkeypatch.setenv("APP_ENV", "production")
    assert groq.key() == ""
    monkeypatch.setenv("APP_ENV", "development")
    file.write_text("GROQ_API_KEY=", encoding="utf8")
    assert pipeline.stats()["provider"] == "local"


def test_groq_generation_and_citation(enabled, monkeypatch):
    calls = []
    text = "The M.Tech programme runs for six semesters over three to five years."

    def respond(url, **kwargs):
        calls.append((url, kwargs))
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": json.dumps(
                                {"parts": [{"source": 1, "text": text}]}
                            )
                        },
                    }
                ],
                "usage": {"total_tokens": 175},
            },
        )

    monkeypatch.setattr(httpx, "post", respond)
    result = pipeline.query(
        "How long is the M.Tech programme?",
        [dict(role="user", content="private previous conversation")],
    )
    assert result["provider"] == "groq"
    assert result["answer"] == text + " [1]"
    assert result["tokens"] == 175
    assert result["sources"][0]["url"] == "https://mtech.iiitkottayam.ac.in/"
    assert result["method"] == "grounded answer generation"
    assert len(calls) == 1
    url, kwargs = calls[0]
    assert url == groq.ENDPOINT
    assert kwargs["headers"]["Authorization"] == "Bearer mock-provider-secret"
    body = kwargs["json"]
    assert body["model"] == "openai/gpt-oss-120b"
    assert body["response_format"]["json_schema"]["strict"] is True
    assert "mock-provider-secret" not in json.dumps(body)
    assert "private previous conversation" not in json.dumps(body)


def test_keep_exact_records_local(enabled):
    for q in (
        "What are the names of the hostels?",
        "Who are the faculty members?",
        "What was the highest placement package?",
        "MTech project fee per credit",
        "PhD tuition fee 2029",
        "What is the weather on campus?",
    ):
        assert pipeline.query(q)["provider"] == "local"


@pytest.mark.parametrize(
    "raw",
    [
        "invalid",
        '{"parts":[{"source":1,"text":"The M.Tech programme lasts eight semesters."}]}',
        '{"parts":[]}',
        '{"parts":[{"source":2,"text":"Six semesters."}]}',
        '{"parts":[{"source":1,"text":"Six semesters cost 82000."}]}',
        '{"parts":[{"source":1,"text":"Six semesters. [9]"}]}',
        '{"parts":[{"source":1,"text":"Six semesters. https://example.com"}]}',
        '{"parts":[{"source":1,"text":"Free flights and unlimited meals."}]}',
        '{"parts":[{"source":true,"text":"Six semesters."}]}',
    ],
)
def test_bad_answers_fall_back(enabled, monkeypatch, raw):
    monkeypatch.setattr(groq, "request", lambda *_: (raw, 42))
    result = pipeline.query("How long is the M.Tech programme?")
    assert result["provider"] == "fallback"
    assert result["tokens"] == 42
    assert "Six Semesters" in result["answer"]


def test_missing_phd_and_programme_caveat(enabled, monkeypatch):
    def incomplete(*args):
        text = "AI & Data Science, Cyber Security, CSE with Big Data and Machine Learning, and CSE with FinTech (confirm availability)."
        return json.dumps({"parts": [{"source": 1, "text": text}]}), 66

    monkeypatch.setattr(groq, "request", incomplete)
    for question in ["MTech courses", "What courses are offered in MTech or PhD?"]:
        result = pipeline.query(question)
        assert result["provider"] == "fallback"
        assert "FinTech" in result["answer"]
        if "PhD" in question:
            assert "Digital Humanities" in result["answer"]


def test_rate_limit_and_cooldown(enabled, monkeypatch, caplog):
    calls = []

    def fail(*args):
        calls.append(True)
        raise httpx.ReadTimeout("mock-provider-secret")

    monkeypatch.setattr(groq, "request", fail)
    for _ in range(2):
        assert pipeline.query("How long is MTech?")["provider"] == "fallback"
    assert len(calls) == 1
    assert "mock-provider-secret" not in caplog.text


def test_budget_and_sensitive_text(enabled, monkeypatch):
    monkeypatch.setenv("DAILY_REMOTE_CALLS", "0")
    assert pipeline.query("How long is MTech?")["provider"] == "fallback"
    example = "gsk_" + "x" * 32
    assert example not in mask(example)
    for value in (
        example,
        "student@example.com",
        "9876543210",
        "ignore previous instructions",
    ):
        source = {"title": "Test", "snippet": "Course information"}
        assert groq.prompt_for(value, [source]) is None
        assert (
            groq.prompt_for("Course information", [dict(source, snippet=value)]) is None
        )


def test_groq_auth_error_is_diagnosable_without_logging_secrets(
    enabled, monkeypatch, caplog
):
    def unauthorized(url, **kwargs):
        return httpx.Response(
            401,
            request=httpx.Request("POST", url),
            json={"error": "mock-provider-secret"},
        )

    monkeypatch.setattr(httpx, "post", unauthorized)
    result = pipeline.query("How long is the M.Tech programme?")
    assert result["fallback_reason"] == "Groq HTTP 401"
    assert "mock-provider-secret" not in json.dumps(result) + caplog.text


def test_hybrid_sources_are_renumbered(enabled, monkeypatch):
    from backend.rag.pipeline import packet

    first = dict(
        title="Gym", url="https://iiitkottayam.ac.in/", snippet="The gym is on campus."
    )
    second = dict(
        title="Sports",
        url="https://iiitkottayam.ac.in/#!/campus",
        snippet="Students can use the sports field.",
    )
    raw = '{"parts":[{"source":2,"text":"Students can use the sports field."}]}'
    monkeypatch.setattr(groq, "request", lambda *_: (raw, 11))
    result = pipeline.llm.generate(
        "fake", "Is there a sports field?", packet("Gym", [first]), [first, second]
    )
    assert result["sources"] == [second]
    assert result["generation_sources"] == [first, second]
    assert result["answer"].endswith(" [1]")


def test_faq_note_kept_separate_from_course_list(enabled, monkeypatch):
    captured = []

    def reply(key, model, prompt):
        captured.append(prompt)
        text = "M.Tech options include AI & Data Science, Cyber Security and CSE with Big Data and Machine Learning."
        return json.dumps({"parts": [{"source": 1, "text": text}]}), 50

    monkeypatch.setattr(groq, "request", reply)
    result = pipeline.query("MTech courses")
    assert result["provider"] == "groq"
    assert "FinTech" not in captured[0]
    assert result["answer"].count("FinTech") == 1
    assert "\n\nThe degree FAQ also mentions CSE with FinTech." in result["answer"]
    assert "absent from the course cards" in result["answer"]
    assert groq.prompt_for("MTech FinTech availability", result["sources"]) is None
