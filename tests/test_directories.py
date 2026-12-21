import json
from backend.main import pipeline
from backend.rag import directory, library, programmes
from backend.rag.structured import load_structured
from backend.crawler.crawler import DATA


def test_portable_snapshot(monkeypatch, tmp_path):
    monkeypatch.setattr(directory, "LOCAL", tmp_path / "missing.json")
    data = directory.load(load_structured())
    for q in ["can you give me the hostel names", "i want the names of the hostels"]:
        answer, sources = directory.directory(q, data)
        assert all(n in answer for h in data["halls"] for n in h["names"])
        assert "Not listed" in answer and sources[0]["url"] == directory.CAMPUS
    assert "@" not in json.dumps(data["halls"])
    assert "phone" not in (DATA / "halls.json").read_text(encoding="utf8")
    answer, _ = directory.directory(
        "can you give me the faculty names of IIIT Kottayam", data
    )
    assert all(p["name"] in answer for p in data["people"] if not p["former"])


def test_contacts_and_history():
    teacher = {
        "name": "Dr. Nita Example",
        "designation": "Professor",
        "former": False,
        "phone": "0000000000",
        "email": "office@example.org",
        "room": "AA 999",
        "areas": "Vision",
    }
    data = {"people": [teacher], "halls": []}
    history = [{"role": "user", "content": "list all hostel wardens"}]
    result, _ = directory.directory(
        "all faculty names and their cabin locations and contacts", data, history
    )
    assert all(teacher[k] in result for k in ["name", "room", "phone", "email"])
    history = [{"role": "user", "content": "Who is Dr Nita Example?"}]
    result, _ = directory.directory("what is her email?", data, history)
    assert "office@example.org" in result
    assert directory.directory("personal home address of Nita Example", data) is None


def test_profile_supplement():
    teacher = {
        "name": "Dr. Nita Example",
        "former": False,
        "email": "office@example.org",
    }
    profile = {
        "text": "Dr Nita Example\nEmail: other at example dot org Phone: 0000000000"
    }
    directory.supplement([teacher, dict(teacher)], profile, "example")
    assert "phone" not in teacher
    directory.supplement([teacher], profile, "example")
    assert teacher["email"] == "office@example.org" and teacher["phone"] == "0000000000"


def test_dual_and_followup():
    q = "what courses are offered in Mtech or Phd"
    result = pipeline.query(q)
    assert [s["url"] for s in result["sources"]] == [
        programmes.portal("mtech"),
        programmes.portal("phd"),
    ]
    assert "Bootstrap" not in result["answer"]
    assert (
        "Digital Humanities" in result["answer"]
        and "Machine Learning" in result["answer"]
    )
    assert "60%" in pipeline.query("Ph.D. Digital Humanities qualifications")["answer"]
    assert (
        "Six Semesters"
        in pipeline.query(
            "what about duration?", [{"role": "user", "content": "M.Tech programmes"}]
        )["answer"]
    )


def test_lookup_rejects_spurious_quotes_and_ranks_titles():
    lib = library.Library(
        {
            "a": {"title": "News", "text": "Testable quote from news."},
            "b": {"title": "Events", "text": "Testable quote from events."},
        }
    )
    assert (
        lib.lookup("On the Events page, explain “testable quote”")[1][0]["url"] == "b"
    )
    assert lib.lookup("On the Events page, explain “this is missing”") is None
    assert lib.lookup("On the Events page, explain “testable quote”")[0].endswith(
        " [1]"
    )


def test_ambiguous_quotes_cover_the_page():
    doc = " ".join("Shared heading entry" + str(i) + " filler" * 95 for i in range(11))
    context = library.quote_context(doc, "shared heading")
    assert "entry0" in context and "entry10" in context and "longer quote" in context
    assert len(context) < 2200


def test_directory_does_not_mean_director():
    current = [p for p in pipeline.directory["people"] if not p["former"]]
    for q in ["faculty directory", "all faculty with phone numbers, emails and cabins"]:
        assert pipeline.query(q)["answer"].count("Cabin · ") == len(current)
    assert pipeline.query("Director's contact details")["answer"].count("Cabin · ") == 1
