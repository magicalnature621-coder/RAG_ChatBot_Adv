"""These run in the serving environment, without installing the offline evaluator."""

import pytest
from backend.main import pipeline
from backend.rag.library import normtext
from scripts.ragas_export import reference


@pytest.mark.parametrize(
    "question,fact,unrelated",
    [
        ("PhD tuition fee", "22,000", "Caution Deposit"),
        ("PhD application fee", "1000", "Tuition Fee"),
        ("PhD caution deposit fee", "14,000", "APPLICATION FEE"),
        ("PhD sponsored project category", "2 years", "EXTERNAL REGISTRANTS"),
        ("What PhD categories exist?", "EXTERNAL REGISTRANTS", "A candidate"),
        ("How many credits do MTech students need?", "60 credits", "12,000"),
        ("How many credits for eMTech?", "60 credits", "3,00,000"),
    ],
)
def test_focused_programme_evidence(question, fact, unrelated):
    result = pipeline.query(question)
    assert fact in result["answer"] and unrelated not in result["answer"]
    assert fact in result["sources"][0]["snippet"]


def test_different_sources_for_hall_and_room():
    response = pipeline.query("Who is the warden at Anamudi Hostel and which cabin?")
    halls, faculty = response["sources"]
    assert "Anamudi" in halls["snippet"] and "Kanchan Lata" in halls["snippet"]
    assert "@" not in halls["snippet"] + faculty["snippet"]
    if "BD 410" in response["answer"]:
        assert "BD 410" in faculty["snippet"]


def test_count_has_no_unrelated_profiles():
    result = pipeline.query("How many faculty members are there?")
    assert len(result["sources"]) == 1
    assert result["answer"] == result["sources"][0]["snippet"]


def test_reference_uses_withheld_words_to_disambiguate():
    case = {
        "question": "What follows “a repeated quote”?",
        "expected": ["the correct ending"],
        "kind": "passage",
        "slug": "source",
        "expected_sources": ["source"],
    }
    docs = {
        "source": " "
        + normtext(
            "A repeated quote irrelevant "
            + ("padding " * 50)
            + "a repeated quote the correct ending"
        )
        + " "
    }
    value = reference(case, docs)
    assert "the correct ending" in value and "irrelevant" not in value
    with pytest.raises(ValueError):
        reference(case, {"source": " a repeated quote entirely different ending "})


def test_saved_ragas_report_is_aggregate_only():
    from scripts.ragas_export import ROOT
    import json

    data = json.loads((ROOT / "frontend/ragas.json").read_text(encoding="utf8"))
    assert len(data["pages"]) == 216
    assert data["total"]["n"] == sum(x["n"] for x in data["groups"].values()) == 3247
    assert data["total"]["n"] == sum(x["n"] for x in data["pages"].values())
    assert all(
        "response" not in x and "question" not in x for x in data["pages"].values()
    )
    assert (
        data["total"]["missing_source"]
        == data["total"]["missing_fact"]
        == data["total"]["missing_evidence"]
        == 0
    )


def test_link_lists():
    from backend.rag.library import short_answer

    text = "Internship Gallery\nhttps://example.org/gallery/1/Audio-Player\nhttps://example.org/gallery/2/Resource-Planner"
    assert (
        short_answer("From the gallery page, what is the audio project?", text)
        == "Audio Player"
    )
