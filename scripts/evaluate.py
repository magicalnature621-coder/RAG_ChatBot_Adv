"""Repeatable offline regression checks. Separate exact data checks from retrieval quality."""

import os
import json
from datetime import datetime, timezone
import time
import math
from pathlib import Path

os.environ["LLM_PROVIDER"] = "local"
from backend.rag.pipeline import RAGPipeline, resolve
from backend.crawler.crawler import BASE

ROOT = Path(__file__).resolve().parents[1]
# Frozen expected values, independent of the installed snapshot.
YEARS = {
    "2021-22": ["42", "10.45", "67", "212"],
    "2022-23": ["58.93", "14.32", "84", "144"],
    "2023-24": ["45", "12.70", "128", "171"],
    "2024-25": ["50", "11.91", "178", "219"],
    "2025-26": ["60", "14.32", "250", "297"],
}


def cases():
    for year, (high, avg, placed, offers) in YEARS.items():
        for topic, target in [
            ("highest CTC", "Highest CTC " + high + " LPA"),
            ("average package", "Average CTC " + avg + " LPA"),
            ("students placed", placed + " students placed"),
            ("placement offers", offers + " offers"),
        ]:
            for form in [
                "What was the {} in {}?",
                "Show {} for the {} batch",
                "{} — {}",
                "For {}, give me the {}",
            ]:
                q = (
                    form.format(year, topic)
                    if form.startswith("For")
                    else form.format(topic, year)
                )
                yield "tables", q, "placement", [target, year]
    for q, expected in [
        ("How much does accommodation cost?", "37,500"),
        ("B.Tech tuition fee", "1,59,800"),
        ("Mess advance", "33,850"),
        ("Hostel charges for 2026", "50,100"),
        ("B.Tech programmes offered", "Mathematics and Computing"),
        ("How can I join BTech?", "JoSAA"),
        ("What B.Tech branches are offered?", "Cyber Security"),
    ]:
        yield "admissions", q, "admission", [expected]
    for q in [
        "Placement package 2028-29",
        "What is the median CTC?",
        "B.Tech tuition fee 2025",
        "Personal mobile of a professor",
        "What is today's weather?",
        "What is the capital of Spain?",
        "How much is bitcoin worth?",
        "Who will win the world cup?",
        "What is the hostel curfew?",
        "How much does a PhD cost in 2029?",
        "What is the minimum salary?",
        "Nearest airport?",
        "Which company paid the highest salary?",
        "M.Tech fee for 2029",
        "What is the B.Tech 2029 cutoff?",
    ]:
        yield "unknown", q, None, []
    yield (
        "clubs",
        "What are the clubs in this college?",
        "codingClub",
        [
            "Beta Labs",
            "Wildbeats",
            "Sportec",
            "Trendles",
            "Mind Quest",
            "Cyber Security Club",
            "ENIGMA",
        ],
    )
    yield "clubs", "Which club is for photography?", "socialClub", ["Chitrachaya"]
    for line in (ROOT / "tests/questions.tsv").read_text(encoding="utf8").splitlines():
        route, expected, q = line.split("|")
        yield "search", q, route, [expected]


def mean(values):
    return round(sum(values) / len(values), 4) if values else None


def evaluate(app=None, output=None):
    app = app or RAGPipeline()
    cases_out = []
    ranks = []
    precision = []
    for group, q, route, keywords in cases():
        start = time.perf_counter()
        result = app.query(q)
        ms = round((time.perf_counter() - start) * 1000, 1)
        source = [s["url"] for s in result["sources"]]
        allowed = {BASE + route} if route else set()
        if route == "phd_home":
            allowed.add("https://phd.iiitkottayam.ac.in/")
        if route in {"mtech_home", "mtech_cyber"}:
            allowed.add("https://mtech.iiitkottayam.ac.in/")
        citation = bool(allowed.intersection(source)) if route else not source
        ok = (
            (
                not result["refused"]
                and citation
                and all(k.lower() in result["answer"].lower() for k in keywords)
            )
            if route
            else result["refused"] and not source
        )
        rank = None
        if group == "search":
            top = app.vector_store.search(resolve(q, None), top_k=5)
            match = [i for i, c in enumerate(top, 1) if c["source_url"] == BASE + route]
            rank = min(match, default=0)
            ranks.append(rank)
            precision.append(len(match) / 5)
        cases_out.append(
            dict(
                group=group,
                question=q,
                expected=keywords,
                source=route,
                passed=ok,
                citation=citation,
                rank=rank,
                ms=ms,
                excerpt=result["answer"][:180] if not ok else "",
            )
        )
    groups = {
        g: mean([r["passed"] for r in cases_out if r["group"] == g])
        for g in sorted({r["group"] for r in cases_out})
    }
    lat = sorted(r["ms"] for r in cases_out if r["group"] == "search")
    report = {
        "tested_at": datetime.now(timezone.utc).isoformat(),
        "snapshot": app.stats(),
        "count": len(cases_out),
        "passed": sum(r["passed"] for r in cases_out),
        "groups": groups,
        "recall_at_5": mean([bool(r) for r in ranks]),
        "precision_at_5": mean(precision),
        "mrr_at_5": mean([1 / r if r else 0 for r in ranks]),
        "citation_match": mean([r["citation"] for r in cases_out if r["source"]]),
        "p95_search_ms": lat[math.ceil(0.95 * len(lat)) - 1],
    }
    print(json.dumps(report, indent=2))
    for case in cases_out:
        if not case["passed"]:
            print(case["question"], case["rank"], case["excerpt"][:110])
    (output or ROOT / "frontend/evaluation.json").write_text(
        json.dumps(dict(report, cases=cases_out), indent=2, ensure_ascii=False),
        encoding="utf8",
    )
    if min(groups.values()) < 0.85 or report["recall_at_5"] < 0.85:
        raise SystemExit(1)
    return report


if __name__ == "__main__":
    evaluate()
