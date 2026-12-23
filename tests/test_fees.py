import pytest
from backend.crawler.crawler import BASE
from backend.rag.pipeline import RAGPipeline
from backend.rag import fees


@pytest.fixture(scope="module")
def app():
    bot = RAGPipeline()
    # The compact offline index deduplicates repeated table rows.
    first = bot.admission.rsplit("(2)", 1)[0]
    table = first[first.index("Tuition Fee |") : first.index("In view of")]
    bot.library.docs = dict(bot.library.docs)
    bot.library.docs[BASE + "admission"] = {
        "text": first + "(2) DASA Admission 2026 (a) CIWG Category: " + table
    }
    return bot


@pytest.mark.parametrize(
    "q",
    [
        "fee",
        "fees",
        "tution",
        "tuition fees",
        "total fees",
        "B.Tech total fees",
        "DASA fee",
        "what is the fee structure?",
    ],
)
def test_both_categories(app, q):
    result = app.query(q)
    assert result["provider"] == "local"
    assert result["sources"][0]["url"] == BASE + "admission"
    for value in (
        "Regular",
        "DASA (CIWG)",
        "₹1,59,800",
        "₹12,78,400",
        "₹2,52,040",
        "₹19,75,010",
    ):
        assert value in result["answer"]


def test_fee_context(app):
    def follow(previous):
        return app.query("total fees", [{"role": "user", "content": previous}])

    assert "19,75,010" in follow("fees")["answer"]
    assert "22,000" in follow("PhD admission")["answer"]
    assert follow("B.Tech fees 2025")["refused"]
    assert app.query("non-CIWG DASA fees")["refused"]


def test_independent_tables(app):
    first, second = app.library.docs[BASE + "admission"]["text"].rsplit("(2)", 1)
    updated = first + "(2)" + second.replace("1,59,800", "1,60,800")
    result = fees.answer("fees", updated)
    assert "₹19,83,010" in result and "₹19,75,010" in result
    assert "same fees" not in result
    assert fees.answer("dasa fees", first) is None
    assert not all(fees.tables(updated.replace("Mess Advance", "Unknown")))
