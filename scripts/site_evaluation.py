"""Measure cited-page retrieval and answer spans separately. No external LLM requests."""

import json, os, re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

os.environ["LLM_PROVIDER"] = "local"
from backend.rag.library import PATH, normtext, tokens
from backend.rag.pipeline import RAGPipeline

ROOT = Path(__file__).resolve().parents[1]


def examples():
    result = defaultdict(list)
    for filename in ["directory_questions", "short_pages"]:
        for row in (
            (ROOT / "tests" / (filename + ".tsv"))
            .read_text(encoding="utf8")
            .splitlines()
        ):
            if not row:
                continue
            routes, expected, q = row.split("|")
            result[routes.split(",")[0]].append(
                (routes.split(","), expected.split(";"), q)
            )
    return result


def passage_checks(doc):
    # Spread the samples across the whole document. The withheld answer span
    # is chosen before and independently of any search results.
    words = re.findall(r"\w+", doc["text"])
    options = {}
    for i in range(len(words) - 5):
        before = i % 2 and i >= 3
        size = min(6 if len(words) > 60 else 3, len(words) - i - 3)
        quote = " ".join(words[i : i + size])
        target = " ".join(
            words[i - 3 : i] if before else words[i + size : i + size + 3]
        )
        if len(quote) > 100 or not tokens(quote) or not tokens(target):
            continue
        if re.search(
            r"omitted|password|api key|personal|otp\b|@|https|www",
            quote + " " + target,
            re.I,
        ):
            continue
        if normtext(target) in normtext(doc["title"] + " " + quote):
            continue
        options.setdefault(quote, (target, before))
    candidates = list(options)
    for n in range(min(15, len(candidates))):
        phrase = candidates[round(n * (len(candidates) - 1) / 14)]
        expected, before = options[phrase]
        title = doc["title"]
        side = "before" if before else "after"
        q = [
            f"What does the {title} page say around “{phrase}”?",
            f"What is mentioned just {side} “{phrase}” in {title}?",
            f"Can you give the context for “{phrase}” on the {title} page?",
        ][n % 3]
        yield "passage", [doc["slug"]], [expected], q


def questions(doc, manual):
    slug = doc["slug"]
    rows = manual.get(slug, [])
    if not rows:
        yield from passage_checks(doc)
    elif len(rows) == 5:
        for routes, targets, q in rows:
            for form in [
                "On the {} page, {}?",
                "From the {} page, tell me — {}?",
                "I am looking on the {} page. {}?",
            ]:
                yield "short", routes, targets, form.format(doc["title"], q)
    else:
        for routes, targets, q in rows:
            yield "direct", routes, targets, q


def audit_directory(app):
    """Round-trip every published field without logging contact data."""
    data = app.directory

    def check(answer, person):
        return all(
            value in answer
            for value in [
                person["name"],
                person["designation"],
                *[person.get(k) or "Not listed" for k in ["phone", "email", "room"]],
            ]
        )

    faculty = sum(
        check(
            app.query("Office contact details and cabin for " + p["name"])["answer"], p
        )
        for p in data["people"]
    )
    chief = check(app.query("Who is the chief warden?")["answer"], data["chief"])
    residences = verified = 0
    for h in data["halls"]:
        for name in h["names"]:
            answer = app.query(name + " warden and assistants contact details")[
                "answer"
            ]
            residences += 1
            verified += name in answer and all(check(answer, p) for p in h["staff"])
    return dict(
        faculty=faculty,
        total_faculty=len(data["people"]),
        chief=chief,
        residences=verified,
        total_residences=residences,
    )


def run():
    manifest = json.loads(PATH.with_name("manifest.json").read_text(encoding="utf8"))
    app = RAGPipeline()
    urls = {d["slug"]: u for u, d in app.library.docs.items()}
    manual = examples()
    if not manual.keys() <= urls.keys() or len(urls) != manifest["indexed"]:
        raise ValueError("Check catalogue and labels")
    rows = []
    pages = []
    for url, doc in app.library.docs.items():
        cases = []
        for kind, slugs, targets, q in questions(doc, manual):
            response = app.query(q)
            sources = [s["url"] for s in response["sources"]]
            retrieved = all(urls[s] in sources for s in slugs)
            answer = " " + normtext(response["answer"]) + " "
            generated = all(" " + normtext(t) + " " in answer for t in targets)
            case = dict(
                slug=doc["slug"],
                kind=kind,
                question=q,
                expected_sources=[urls[s] for s in slugs],
                expected=targets,
                sources=sources,
                retrieved=retrieved,
                generated=generated,
                passed=retrieved and generated,
            )
            cases.append(case)
        if not cases:
            raise ValueError("No questions for " + doc["slug"])
        pages.append(
            dict(
                slug=doc["slug"],
                url=url,
                kind=cases[0]["kind"],
                count=len(cases),
                **{
                    k: sum(x[k] for x in cases)
                    for k in ["retrieved", "generated", "passed"]
                },
            )
        )
        rows.extend(cases)
    assert len({x["question"] for x in rows}) == len(rows)
    audit = audit_directory(app)
    print("Directory", audit)
    report = dict(
        audit=audit, **manifest, run=datetime.now(timezone.utc).isoformat(), pages=pages
    )
    PATH.with_name("site-evaluation.json").write_text(
        json.dumps(dict(**report, cases=rows), indent=2, ensure_ascii=False),
        encoding="utf8",
    )
    (ROOT / "frontend" / "site-evaluation.json").write_text(
        json.dumps(report, indent=2), encoding="utf8"
    )
    for kind in ["direct", "short", "passage"]:
        checks = [x for x in rows if x["kind"] == kind]
        print(
            kind,
            len(checks),
            sum(x["retrieved"] for x in checks),
            sum(x["generated"] for x in checks),
            sum(x["passed"] for x in checks),
        )
    insufficient = [p["slug"] for p in pages if p["count"] < 15]
    if insufficient:
        raise RuntimeError(f"Need additional questions for {insufficient}")


if __name__ == "__main__":
    run()
