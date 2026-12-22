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


def test_qualification_and_course_details_are_separate():
    from backend.rag.programmes import answer

    listing, sources = answer("Which M.Tech courses are available?", [])
    assert "Cyber Security" in listing and "FinTech" in listing
    assert "semesters" not in sources[0]["snippet"].lower()
    assert "duration" in answer("How long is M.Tech?", [])[0]
    caveat, sources = answer("Is FinTech offered in M.Tech programmes?", [])
    assert "absent from the course cards" in caveat
    assert "confirm" in caveat and "Cyber Security" not in caveat
    assert groq.prompt_for("Is FinTech offered in M.Tech programmes?", sources) is None
    combined, _ = answer("List M.Tech courses and PhD subjects", [])
    assert "Digital Humanities" in combined and "Machine Learning" in combined


def test_programme_prompt_preserves_limits_and_single_exit_labels():
    from backend.rag.programmes import answer

    def prompt(q):
        return json.loads(groq.prompt_for(q, answer(q, [])[1]))

    assert "minimum and maximum" in prompt("How long is e-M.Tech?")["format"]
    assert "format" not in prompt("What is the maximum duration for e-M.Tech?")
    assert "format" not in prompt("Integrated M.Tech BCA exit")
    assert "SEM VI" in prompt("Integrated M.Tech BCA exit")["sources"][0]["text"]
    assert "self-contained" in prompt("Are iMTech classes online?")["format"]
    assert "every line" in prompt("List integrated M.Tech degrees")["format"]


def test_answer_comparison_invariants():
    from scripts.ragas_export import ROOT

    folder = ROOT / "frontend"
    path = folder / "ragas-update.json"
    if not path.exists():
        pytest.skip("No paired judge update yet")
    revised = json.loads(path.read_text(encoding="utf8"))
    snapshot = json.loads((folder / "ragas-judge.json").read_text(encoding="utf8"))
    original = json.loads((folder / "ragas-groq.json").read_text(encoding="utf8"))
    for key in (
        "protocol",
        "model",
        "digest",
        "benchmark",
        "answers",
        "encoder",
        "ragas",
        "strictness",
        "run",
    ):
        assert snapshot[key] == revised[key]
    for key in ("groups", "pages"):
        assert revised[key].keys() == original[key].keys()
        for label, routes in revised[key].items():
            for route, pair in routes.items():
                assert pair["before"] == original[key][label][route]["final"]
                assert pair["after"]["n"] == pair["before"]["n"]
                assert 0 <= pair["changed"] <= pair["before"]["n"]
        for route, pair in revised["total"].items():
            parts = [group[route] for group in revised[key].values() if route in group]
            assert sum(p["changed"] for p in parts) == pair["changed"]
            for metric, delta in pair["shift"].items():
                assert sum(p["shift"][metric] for p in parts) == pytest.approx(delta)
    assert (
        sum(row["n"] for row in revised["quotes"].values())
        == original["groups"]["passage"]["all"]["final"]["n"]
    )
    for route in ("all", "groq"):
        pair = revised["total"][route]
        for key in ("precision", "recall", "presence", "evidence"):
            assert pair["after"][key] >= pair["before"][key]
        assert pair["after"]["similarity"] >= pair["before"]["similarity"] - 0.01
        assert pair["shift"]["correctness"] >= 0
        assert pair["shift"]["relevancy"] >= 0


def test_paired_sample_scores_and_filters():
    from collections import Counter
    from statistics import fmean
    from scripts.ragas_export import ROOT

    path = ROOT / "frontend/ragas-sample.json"
    if not path.exists():
        pytest.skip("No completed sample")
    report = json.loads(path.read_text(encoding="utf8"))
    items = report["items"]
    assert len(items) == len({r["id"] for r in items}) == 200
    assert report["seed"] == 42
    assert Counter(r["provider"] for r in items) == {"groq": 67, "local": 133}
    assert Counter(r["kind"] for r in items) == {
        "direct": 73,
        "short": 47,
        "passage": 80,
    }
    assert len({r["slug"] for r in items if r["kind"] == "passage"}) == 80
    assert len({r["slug"] for r in items}) == 93
    quality = {"faithfulness", "correctness", "relevancy"}
    other = {"precision", "recall", "similarity", "presence", "evidence"}
    for item in items:
        assert set(item) == {"id", "kind", "slug", "provider", "before", "after"}
        for phase in ("before", "after"):
            assert set(item[phase]) == quality | other
    for section, key in [("total", None), ("pages", "slug"), ("groups", "kind")]:
        labels = {r[key] for r in items} if key else {None}
        if key:
            assert set(report["trial"][section]) == labels
        for label in labels:
            rows = [r for r in items if not key or r[key] == label]
            for route in {"all", *(r["provider"] for r in rows)}:
                chosen = [r for r in rows if route == "all" or r["provider"] == route]
                slices = [report[k][section] for k in ("trial", "judged", "update")]
                trial, judge, update = [(s[label] if key else s)[route] for s in slices]
                n = len(chosen)
                assert n == judge["attempted"] == judge["total"]
                assert trial["final"] == update["before"]
                for phase in ("before", "after"):
                    assert n == update[phase]["n"]
                    for name in quality | other:
                        actual = fmean(r[phase][name] for r in chosen)
                        if name in quality:
                            assert judge["metrics"][name]["n"] == n
                            displayed = judge["metrics"][name]["mean"]
                            if phase == "after":
                                displayed += update["shift"][name] / n
                        else:
                            displayed = update[phase][name]
                        assert displayed == pytest.approx(actual, abs=0.00000051)
