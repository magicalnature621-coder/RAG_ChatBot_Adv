"""Offline tests for the live router, validation and private completion replay."""

import json
import time
import pytest

from backend import database as db
from backend.main import pipeline
from backend.rag import groq
from backend.rag.library import Library
from backend.rag.llm import LLMProvider
from scripts.ragas_groq import Measured


def test_exact_quotes_and_link_labels_are_not_rewritten(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "dummy")
    monkeypatch.setattr(
        pipeline,
        "library",
        Library(
            {
                "https://iiitkottayam.ac.in/#!/projects": {
                    "title": "Campus projects",
                    "text": "Student projects\nhttps://campus.example/gallery/4/Student-Radio\nhttps://campus.example/gallery/2/Mobile-Tutor",
                },
                "https://iiitkottayam.ac.in/#!/study": {
                    "title": "Study",
                    "text": "Study online and earn course credits. Classes are scheduled on weekends.",
                },
            }
        ),
    )

    def unexpected(*_):
        pytest.fail("Exact text should stay local")

    monkeypatch.setattr(groq, "request", unexpected)
    result = pipeline.query(
        "What is mentioned before “Classes are scheduled” on the Study page?"
    )
    assert "earn course credits" in result["answer"]
    assert result["provider"] == "local"
    result = pipeline.query(
        "On the Campus projects page, which radio project is listed?"
    )
    assert "Student Radio" in result["answer"]
    assert result["provider"] == "local"


def test_replay_rechecks_validation_and_matches_prompt(tmp_path, monkeypatch):
    receipt = {
        "parts": [{"source": 1, "text": "Cyber Security is an M.Tech specialization."}]
    }
    snippet = "• AI & Data Science\n• Cyber Security"
    local = {"answer": snippet, "sources": [dict(title="M.Tech", snippet=snippet)]}
    calls = []

    def respond(*args):
        calls.append(1)
        return json.dumps(receipt), 75

    monkeypatch.setattr(groq, "request", respond)
    key = "placeholder"
    question = "Tell me about M.Tech Cyber Security"
    run = Measured(tmp_path, True)
    assert run.generate(key, question, local)["provider"] == "groq"
    cached = Measured(tmp_path, False)
    assert cached.generate(key, question, local)["provider"] == "groq"
    assert cached.origin == "replay"
    with pytest.raises(RuntimeError, match="Missing completion"):
        cached.generate(key, "List all M.Tech specializations", local)
    assert len(calls) == 1
    assert "placeholder" not in next(tmp_path.glob("*.json")).read_text()
    with pytest.raises(ValueError, match="Missing programme"):
        groq.validate(
            json.dumps(receipt), local["sources"], True, "List all specializations"
        )


def test_category_punctuation_is_not_an_omission():
    sources = [
        dict(
            title="PhD",
            snippet="• SELF-FINANCED (FULL-TIME)\n• Ph.D. THROUGH SPONSORED PROJECT",
        )
    ]
    raw = json.dumps(
        dict(
            parts=[
                dict(
                    source=1,
                    text="Self‑financed (full‑time) and Ph.D. through a sponsored project.",
                )
            ]
        )
    )
    assert groq.validate(raw, sources, True)[1] == sources


def test_usage_reconciliation_is_window_bound(monkeypatch):
    recorded = []
    monkeypatch.setattr(db, "execute", lambda *args: recorded.append(args))
    window = int(time.time()) // 86400
    db.reconcile_tokens(window, 400, 0)
    db.reconcile_tokens(window, 400, 500)
    assert recorded == []
    db.reconcile_tokens(window, 400, 85)
    assert recorded[0][1] == 315 and recorded[0][-1] == 400
    db.reconcile_tokens(window - 1, 400, 85)
    assert recorded[1][2] != recorded[0][2]


def test_missing_usage_keeps_full_reservation(monkeypatch):
    provider = LLMProvider()
    monkeypatch.setattr(provider, "_reserve", lambda *_: True)
    monkeypatch.setattr(groq, "request", lambda *_: ("bad JSON", 0))
    result = provider.generate(
        "dummy",
        "what programmes are offered?",
        dict(
            answer="available programmes",
            sources=[dict(title="Study", snippet="Degree programmes")],
        ),
    )
    assert result["provider"] == "fallback"
    assert result["fallback_reason"] == "answer validation"


def test_integrated_degree_timeline_and_unverified_exit():
    answer = pipeline.query("What are the integrated MTech levels?")
    assert "BCA exit option" in answer["answer"]
    assert "MCA exit option" in answer["answer"]
    assert "SEM XI through SEM XII" in answer["answer"]
    raw = json.dumps(
        {
            "parts": [
                {
                    "source": 1,
                    "text": "The integrated M.Tech degree covers SEM XI through SEM XII.",
                }
            ]
        }
    )
    with pytest.raises(ValueError, match="Incomplete degree progression"):
        groq.validate(raw, answer["sources"], True)
    one = pipeline.query("iMTech MCA exit")
    assert "SEM VII through SEM X" in one["answer"] and "BCA" not in one["answer"]


def test_groq_report_pairing_if_available():
    from scripts.ragas_export import ROOT

    path = ROOT / "frontend" / "ragas-groq.json"
    if not path.exists():
        pytest.skip("Groq comparison not generated")
    report = json.loads(path.read_text(encoding="utf8"))
    previous = json.loads((ROOT / "frontend" / "ragas.json").read_text(encoding="utf8"))
    assert report["benchmark"] == previous["benchmark"]
    assert report["total"]["all"]["local"] == previous["total"]
    assert len(report["pages"]) == 216
    assert sum(r["all"]["final"]["n"] for r in report["pages"].values()) == 3247
    assert report["total"]["groq"]["final"]["n"] > 0
    assert report["total"]["local"]["final"]["n"] > 0
    for data in [
        report["total"],
        *report["groups"].values(),
        *report["pages"].values(),
    ]:
        assert data["all"]["final"]["n"] == sum(
            value["final"]["n"] for key, value in data.items() if key != "all"
        )
        for ids in data.values():
            assert ids["final"]["n"] == ids["local"]["n"] == ids["trial"]["n"]
            for metrics in ids.values():
                assert not {
                    "response",
                    "tokens",
                    "contexts",
                    "question",
                    "urls",
                    "reference",
                }.intersection(metrics)


def test_function_words_do_not_invalidate_supported_form_name():
    evidence = [
        dict(
            title="Student forms", snippet="Affidavit and Undertaking form for Students"
        )
    ]
    raw = json.dumps(
        {
            "parts": [
                dict(
                    source=1,
                    text="The form that appears alongside the affidavits is the Undertaking form for Students.",
                )
            ]
        }
    )
    assert groq.validate(raw, evidence, True)[1] == evidence


def test_date_is_attached_to_its_column():
    from backend.rag.library import notice_date

    table = "Title | Last Date | Link\nPurchase of Lab Equipment | 12/04/2026 | Closed"
    question = "Which date is shown for the purchase?"
    assert notice_date("Which column shows deadline extensions?", table) is None
    note = notice_date(question, table)
    assert "Last date for submissions 12/04/2026" in note
    assert notice_date(question, table + "\nAnother item | 20/04/2026") is None
    raw = json.dumps(
        {
            "parts": [
                dict(
                    source=1, text="The purchase date for Lab Equipment is 12/04/2026."
                )
            ]
        }
    )
    with pytest.raises(ValueError, match="tender deadline"):
        groq.validate(raw, [dict(title="Tenders", snippet=note)], True)


def test_judge_snapshot_matches_final_answers():
    from scripts.ragas_export import ROOT

    frontend = ROOT / "frontend"
    path = frontend / "ragas-judge.json"
    if not path.exists():
        pytest.skip("Judge checkpoint not generated")
    report = json.loads(path.read_text(encoding="utf8"))
    run = json.loads((frontend / "ragas-groq.json").read_text(encoding="utf8"))
    for key in ("run", "benchmark", "encoder", "ragas"):
        assert report[key] == run[key]
    assert report["protocol"] == "verbatim-2" and report["strictness"] == 1
    for key in ("pages", "groups"):
        assert report[key].keys() == run[key].keys()
        for name, routes in report[key].items():
            for source, entry in routes.items():
                assert entry["total"] == run[key][name][source]["final"]["n"]
                assert 0 <= entry["attempted"] <= entry["total"]
                for metric in entry["metrics"].values():
                    assert 0 <= metric["n"] <= entry["attempted"]
                    assert (metric["mean"] is None) == (metric["n"] == 0)
        for metric in ("faithfulness", "correctness", "relevancy"):
            rows = [r["all"]["metrics"][metric] for r in report[key].values()]
            total = report["total"]["all"]["metrics"][metric]
            assert sum(r["n"] for r in rows) == total["n"]
            if total["n"]:
                avg = sum(r["n"] * (r["mean"] or 0) for r in rows) / total["n"]
                assert avg == pytest.approx(total["mean"], abs=1.1e-6)
