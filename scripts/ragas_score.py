"""Score actual CampusBot responses with Ragas in an isolated, offline environment."""

import argparse
import asyncio
import hashlib
import json
import math
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from statistics import fmean

os.environ.update(
    RAGAS_DO_NOT_TRACK="true",
    LANGSMITH_TRACING="false",
    LANGCHAIN_TRACING_V2="false",
    LANGCHAIN_TRACING="false",
    HF_HUB_OFFLINE="1",
    HF_DATASETS_OFFLINE="1",
    HF_HUB_DISABLE_TELEMETRY="1",
)
import numpy as np
import ragas
from ragas import SingleTurnSample
from ragas.embeddings.base import BaseRagasEmbedding
from ragas.metrics import IDBasedContextPrecision, IDBasedContextRecall
from ragas.metrics.collections import SemanticSimilarity, StringPresence

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / ".runtime" / "ragas"
METRICS = ("precision", "recall", "similarity", "presence", "evidence")


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def save(path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(obj, ensure_ascii=False, allow_nan=False), encoding="utf8"
    )
    tmp.replace(path)


def fingerprint(obj):
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


class LocalEmbeddings(BaseRagasEmbedding):
    def __init__(self, texts, matrix):
        super().__init__()
        self.lookup = dict(zip(texts, matrix, strict=True))

    def embed_text(self, text, **kwargs):
        return self.lookup[text].tolist()

    async def aembed_text(self, text, **kwargs):
        return self.embed_text(text)


def normalized(s):
    return " " + " ".join(re.findall(r"\w+", s.lower())) + " "


def summarize(rows):
    return dict(
        n=len(rows),
        **{k: round(fmean(r[k] for r in rows), 6) for k in METRICS},
        missing_source=sum(x["recall"] < 1 for x in rows),
        extra_source=sum(x["precision"] < 1 for x in rows),
        missing_evidence=sum(x["evidence"] < 1 for x in rows),
        missing_fact=sum(x["presence"] < 1 for x in rows),
    )


async def evaluate(label):
    dest = OUT / label
    rows = read(dest / "answers.json")
    inputs = read(dest / "inputs.json")
    bench = read(OUT / "questions.json")
    if (
        fingerprint(bench) != inputs["benchmark"]
        or fingerprint(rows) != inputs["answers"]
        or len(rows) != len(bench["cases"])
    ):
        raise ValueError("Dataset changed after export")
    matrix = np.load(dest / "vectors.npy", allow_pickle=False)
    similarity = SemanticSimilarity(embeddings=LocalEmbeddings(inputs["texts"], matrix))
    precision = IDBasedContextPrecision()
    recall = IDBasedContextRecall()
    presence = StringPresence()

    async def coverage(values, text):
        if not values:
            raise ValueError("Missing fact labels")
        scores = [
            (
                await presence.ascore(
                    reference=normalized(v), response=normalized(text)
                )
            ).value
            for v in values
        ]
        return fmean(scores)

    scores = []
    for r, gold in zip(rows, bench["cases"], strict=True):
        if any(r[k] != v for k, v in gold.items()):
            raise ValueError("Mismatched test labels")
        sample = SingleTurnSample(
            user_input=r["question"],
            response=r["response"],
            reference=r["reference"],
            retrieved_context_ids=r["urls"],
            reference_context_ids=r["expected_sources"],
            retrieved_contexts=r["contexts"],
        )
        values = dict(
            precision=await precision.single_turn_ascore(sample),
            recall=await recall.single_turn_ascore(sample),
            similarity=(
                await similarity.ascore(
                    reference=r["reference"], response=r["response"]
                )
            ).value,
            presence=await coverage(r["expected"], r["response"]),
            evidence=await coverage(r["expected"], "\n".join(r["contexts"])),
        )
        if not all(math.isfinite(v) for v in values.values()):
            raise ValueError(f"Non-finite result at case {r['id']}")
        scores.append({**{k: r[k] for k in ("id", "kind", "slug")}, **values})
    pages = {
        s: summarize([x for x in scores if x["slug"] == s])
        for s in sorted({x["slug"] for x in scores})
    }
    for x in scores:
        pages[x["slug"]]["kind"] = x["kind"]
    groups = {
        s: summarize([x for x in scores if x["kind"] == s])
        for s in ("direct", "short", "passage")
    }
    report = dict(
        run=datetime.now(timezone.utc).isoformat(),
        version=inputs["version"],
        benchmark=inputs["benchmark"],
        encoder=inputs["encoder"],
        ragas=ragas.__version__,
        total=summarize(scores),
        groups=groups,
        pages=pages,
    )
    save(dest / "scores.json", dict(**report, scores=scores))
    print(label, report["total"])
    print(groups)
    if label == "current":
        before = OUT / "baseline" / "scores.json"
        if before.exists():
            prev = read(before)
            if all(
                report[k] == prev[k]
                for k in ("benchmark", "encoder", "ragas", "version")
            ):
                report["before"] = prev["total"]
        save(ROOT / "frontend" / "ragas.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("label", choices=["baseline", "current"])
    asyncio.run(evaluate(parser.parse_args().label))
