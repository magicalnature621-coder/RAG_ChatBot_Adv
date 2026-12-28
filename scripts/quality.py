"""Frozen replay with opt-in generation on cache misses and local RAGAS."""

import math
import os
import time
from backend import database as db
from backend.rag import groq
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


FROZEN_HASH = "f7228a5b195aad6856b89762c4dbd1a015fb0a9e31cc83d4dab6886e9827eff2"


class RefreshMeter(Measured):
    """Serial background worker. Keep pacing outside the chat request timeout."""

    def _limited(self, fallback, task, *args):
        return task(*args)

    def _generate(self, key, prompt, sources, fallback, require_all):
        path = self._cache(os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"), prompt)
        if not path.exists() and self.live:
            time.sleep(max(0, self.next_call - time.monotonic()))
        result = super()._generate(key, prompt, sources, fallback, require_all)
        if self.live and result.get("provider") == "fallback":
            if self.origin == "live":
                path.unlink(missing_ok=True)
            raise RuntimeError("Missing completion after provider failure")
        return result


def frozen():
    subset = read(OUT / "sample200/frozen.json")
    if subset is not None:
        if (
            fingerprint(subset) != FROZEN_HASH
            or net("encoder").version
            != read(ROOT / "frontend/ragas-sample.json")["update"]["encoder"]
        ):
            raise ValueError("Invalid frozen sample")
        return subset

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
    live = os.getenv("REFRESH_GROQ") == "1"
    keys = groq.credentials(os.environ) if live else ()
    if live:
        if not keys:
            raise ValueError("Refresh credentials unavailable")
        db.init_db()
    app.llm = RefreshMeter(OUT / "groq-cache", live=live)
    rows = []
    todo = []
    review = []
    missing = []
    with patch("backend.rag.groq.key", return_value=keys or "offline-replay"):
        for row, old in zip(base, before, strict=True):
            if any(
                row[k] != old[k]
                for k in ("id", "question", "expected", "expected_sources", "reference")
            ):
                raise ValueError("Test labels changed")
            if stale(row, prior, app.library.docs):
                review.append(row["id"])
                continue
            app.llm.origin = "local"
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
    if review or missing or (app.llm.calls and not live):
        raise ValueError("Reference or generation review required")
    if todo:
        save(work / "changed.json", todo)
        subprocess.run(
            [
                os.getenv("RAGAS_PYTHON")
                or str(
                    OUT.parent
                    / (
                        "ragas-env/Scripts/python.exe"
                        if os.name == "nt"
                        else "ragas-env/bin/python"
                    )
                ),
                "-m",
                "scripts.refresh_judge",
                str(work),
            ],
            timeout=7200 if os.name == "posix" else 1500,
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
