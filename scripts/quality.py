"""No network generation. Only new judge inputs go to local RAGAS."""

import math
import subprocess
from statistics import fmean
from unittest.mock import patch

from backend.rag.library import normtext
from backend.rag.embeddings import net
from scripts.ragas_export import OUT, fingerprint
from scripts.ragas_groq import Measured
from scripts.refresh import ROOT, read, save

METRICS = (
    "faithfulness",
    "correctness",
    "relevancy",
    "precision",
    "recall",
    "similarity",
    "presence",
    "evidence",
)


def compare(before, after):
    def mean(rows, key):
        values = [row["scores"][key] for row in rows]
        if len(values) != 200 or not all(math.isfinite(v) for v in values):
            raise ValueError("Incomplete scores")
        return fmean(values)

    return {k: mean(after, k) - mean(before, k) for k in METRICS}


def frozen():
    report = read(ROOT / "frontend/ragas-sample.json")
    saved = read(OUT / "candidate/answers.json")
    ids = [item["id"] for item in report["items"]]
    meta = report["update"]
    if (
        len(set(ids)) != 200
        or ids != read(OUT / "sample200/ids.json")
        or len(ids) != 200
        or fingerprint(saved) != meta["candidate"]
        or net("encoder").version != meta["encoder"]
    ):
        raise ValueError("Frozen inputs changed")
    return [
        {**saved[item["id"] - 1], "scores": item["after"]} for item in report["items"]
    ]


def stale(row, prior, docs):
    def evidence(source):
        return " ".join(
            normtext(source.get(url, {}).get("text", ""))
            for url in row["expected_sources"]
        )

    if any(url not in docs for url in row["expected_sources"]):
        return True
    old, new = evidence(prior), evidence(docs)
    if old == new:
        return False
    return any(normtext(t) not in new for t in row["expected"])


def run(app, work, prior, previous=None):
    from scripts.evaluate import evaluate

    report = evaluate(app, work / "offline.json")
    if (
        report["passed"] != report["count"]
        or report["count"] < 128
        or not app.vector_store.semantic
    ):
        raise ValueError("Offline regression")
    base = frozen()
    before = read(previous / "sample.json") if previous else base
    app.llm = Measured(OUT / "groq-cache", live=False)
    rows = []
    todo = []
    review = []
    missing = []
    with patch("backend.rag.groq.key", return_value="offline-replay"):
        for row, old in zip(base, before, strict=True):
            if any(
                row[k] != old[k]
                for k in ("id", "question", "expected", "expected_sources", "reference")
            ):
                raise ValueError("Test labels changed")
            if stale(row, prior, app.library.docs):
                review.append(row["id"])
                continue
            try:
                result = app.query(row["question"])
            except RuntimeError as exc:
                if "Missing completion" not in str(exc):
                    raise
                missing.append(row["id"])
                continue
            fields = dict(
                response=result["answer"],
                contexts=[s["snippet"] for s in result["sources"]],
                urls=[s["url"] for s in result["sources"]],
                provider=result["provider"],
            )
            if any(fields[k] != old[k] for k in fields):
                todo.append({**row, **fields, "scores": {}})
                rows.append(todo[-1])
            else:
                rows.append(old)
    summary = dict(
        offline=report["passed"],
        reused=len(rows) - len(todo),
        affected=len(todo),
        stale=len(review),
        missing=len(missing) + len(todo),
        live=app.llm.calls,
    )
    save(work / "evaluation.json", summary)
    save(work / "review.json", dict(stale=review, uncached=missing))
    if review or missing or app.llm.calls:
        raise ValueError("Reference or generation review required")
    if todo:
        save(work / "changed.json", todo)
        subprocess.run(
            [
                str(OUT.parent / "ragas-env/Scripts/python.exe"),
                "-m",
                "scripts.refresh_judge",
                str(work),
            ],
            timeout=1500,
            check=True,
            cwd=ROOT,
        )
        for row in todo:
            row["scores"] = read(work / "scores" / (fingerprint(row) + ".json"))
    delta = compare(before, rows)
    summary.update(missing=0, delta=delta)
    save(work / "evaluation.json", summary)
    if any(v < -1e-10 for v in delta.values()):
        raise ValueError("RAGAS regression")
    save(work / "sample.json", rows)
    return summary
