"""Paired comparison with a frozen Groq run, including a still-growing local journal.

Only the changed inputs need to be rejudged. Unchanged rows contribute their
actual measured scores in both columns, including future journal entries.
"""

import argparse
import asyncio
import json
import re
from statistics import fmean

import httpx
from scripts.ragas_score import (
    OUT,
    ROOT,
    METRICS,
    fingerprint,
    read,
    save,
    summarize,
    ragas,
)
from scripts.ragas_judge import (
    NAMES,
    MODEL,
    VERSION,
    Judge,
    Encoder,
    Faithfulness,
    AnswerCorrectness,
    AnswerRelevancy,
    score_row,
)

BASE = OUT / "groq"
CANDIDATE = OUT / "candidate"


def check_quotes(rows):
    """Independent check for exact source excerpts and directional adjacency."""

    def normalize(text):
        return " ".join(re.findall(r"\w+", text.lower()))

    counts = {
        k: {"n": 0, "adjacent": 0, "exact": 0} for k in ("around", "before", "after")
    }
    for a in rows:
        if a["kind"] != "passage":
            continue
        q = a["question"]
        match = re.search(r'["“]([^"”]+)["”]', q)
        if not match:
            raise ValueError("Missing quote")
        direction = re.search(r"\b(before|after)\s*$", q[: match.start()], re.I)
        side = direction[1].lower() if direction else "around"
        stats = counts[side]
        stats["n"] += 1
        text = a["response"].removesuffix(" [1]")
        stats["exact"] += text in a["contexts"]
        span = " " + normalize(text) + " "
        query = normalize(match[1])
        target = normalize(a["expected"][0])
        left = f" {target} {query} " in span
        right = f" {query} {target} " in span
        stats["adjacent"] += (
            left if side == "before" else right if side == "after" else left or right
        )
    return counts


def validate(before, after, bench):
    changed = []
    for i, (old, new, case) in enumerate(
        zip(before, after, bench["cases"], strict=True), 1
    ):
        for row in (old, new):
            if row["id"] != i or any(row[k] != value for k, value in case.items()):
                raise ValueError(f"Question or labels changed at {i}")
        if old["reference"] != new["reference"]:
            raise ValueError(f"Reference changed at {i}")
        if any(old[k] != new[k] for k in ("response", "contexts", "urls")):
            changed.append(i)
    return changed


def journal(path):
    # Never consume a partial line from a running baseline.
    result = {}
    with path.open(encoding="utf8") as f:
        for line in f:
            if line.endswith("\n"):
                row = json.loads(line)
                result[row["id"]] = row
    return result


def paired_summary(ids, previous, current, scores, updated, changed):
    affected = [i for i in ids if i in changed]
    return dict(
        before=summarize([scores[i - 1] for i in ids]),
        after=summarize([updated[i - 1] for i in ids]),
        changed=len(affected),
        # Add only the sum of differences to the expanding baseline numerator.
        shift={k: sum(current[i][k] - previous[i][k] for i in affected) for k in NAMES},
    )


async def run(publish):
    bench = read(OUT / "questions.json")
    before, after = [read(p / "answers.json") for p in (BASE, CANDIDATE)]
    changed = validate(before, after, bench)
    original, update = [read(p / "scores.json") for p in (BASE, CANDIDATE)]
    baseline = read(ROOT / "frontend" / "ragas-judge-live.json")
    meta = {
        k: baseline[k]
        for k in (
            "run",
            "benchmark",
            "encoder",
            "ragas",
            "answers",
            "model",
            "digest",
            "protocol",
            "strictness",
        )
    }
    if (
        meta["model"] != MODEL
        or meta["protocol"] != VERSION
        or meta["strictness"] != 1
        or meta["answers"] != fingerprint(before)
        or meta["run"] != original["run"]
        or meta["benchmark"] != fingerprint(bench)
        or meta["ragas"] != ragas.__version__
        or update["answers"] != fingerprint(after)
    ):
        raise ValueError("Mismatched score inputs")
    for report in (original, update):
        if any(meta[k] != report[k] for k in ("benchmark", "encoder", "ragas")):
            raise ValueError("Mismatched scoring method")
        for i, (s, case) in enumerate(
            zip(report["scores"], bench["cases"], strict=True), 1
        ):
            if s["id"] != i or s["kind"] != case["kind"] or s["slug"] != case["slug"]:
                raise ValueError("Misaligned retrieval scores")
    path = BASE / "judge" / fingerprint(meta)
    previous = journal(path / "scores.jsonl")
    if any(not set(NAMES) <= previous.get(i, {}).keys() for i in changed):
        raise ValueError("Wait for the baseline to finish the changed cases")
    # Only apply shifts to a snapshot known to contain every changed input.
    order = {i: pos for pos, i in enumerate(previous, 1)}
    if any(order[i] > baseline["total"]["all"]["attempted"] for i in changed):
        raise ValueError("Live snapshot has not caught up to the journal")
    model = Encoder()
    if model.model.version != meta["encoder"]:
        raise ValueError("Encoder changed")
    # Keep candidate outputs private and keyed by the exact inputs and judge.
    cache = path / "updates"
    cache.mkdir(exist_ok=True)
    current = dict(previous)
    with httpx.Client(
        base_url="http://127.0.0.1:11434", timeout=240, trust_env=False
    ) as client:
        if not any(
            m["name"] == MODEL and m["digest"] == meta["digest"]
            for m in client.get("/api/tags").json()["models"]
        ):
            raise ValueError("Judge model changed")
        judge = Judge(client, cache)
        metrics = [
            Faithfulness(llm=judge),
            AnswerCorrectness(llm=judge, embeddings=model),
            AnswerRelevancy(llm=judge, embeddings=model, strictness=1),
        ]
        for i in changed:
            row = after[i - 1]
            file = cache / (
                fingerprint(
                    [
                        i,
                        row["question"],
                        row["reference"],
                        row["response"],
                        row["contexts"],
                    ]
                )
                + ".json"
            )
            result = read(file) if file.exists() else {"id": i}
            if not all(k in result for k in NAMES):
                await score_row(row, result, metrics)
                save(file, result)
            if result["errors"]:
                raise RuntimeError(f"Unscored case {i}: {result['errors']}")
            current[i] = result
            print(
                i,
                row["provider"],
                *[round(result[k] - previous[i][k], 3) for k in NAMES],
                flush=True,
            )

    save(
        CANDIDATE / "changes.json",
        dict(inputs=update["answers"], changes=[current[i] for i in changed]),
    )

    def group(rows):
        parts = {}
        for route in ("all", "groq", "local", "fallback"):
            ids = [r["id"] for r in rows if route == "all" or r["provider"] == route]
            if ids:
                parts[route] = paired_summary(
                    ids,
                    previous,
                    current,
                    original["scores"],
                    update["scores"],
                    changed,
                )
        return parts

    def split(key):
        groups = {}
        for row in before:
            groups.setdefault(row[key], []).append(row)
        return {k: group(rows) for k, rows in groups.items()}

    report = dict(
        **meta,
        updated=update["run"],
        candidate=update["answers"],
        ready_at=baseline["updated"],
        quotes=check_quotes(after),
        total=group(before),
        groups=split("kind"),
        pages=split("slug"),
        live=sum(r["origin"] == "live" for r in after),
        replay=sum(r["origin"] == "replay" for r in after),
        fallback=sum(r["provider"] == "fallback" for r in after),
    )
    print("Retrieval", report["total"]["all"], flush=True)
    for provider in ("groq", "local"):
        ids = [
            r["id"]
            for r in before
            if r["provider"] == provider
            and all(k in previous.get(r["id"], {}) for k in NAMES)
        ]
        if ids:
            for label, values in [("old", previous), ("new", current)]:
                print(
                    provider,
                    label,
                    len(ids),
                    *[round(fmean(values[i][k] for i in ids), 5) for k in NAMES],
                    flush=True,
                )
    save(CANDIDATE / "comparison.json", report)
    if publish:
        if any(
            a["provider"] != b["provider"] for a, b in zip(before, after, strict=True)
        ):
            raise ValueError(
                "Answer source changed. Review route-specific metrics before publishing"
            )
        for route in ("all", "groq"):
            section = report["total"][route]
            for k in METRICS:
                allowance = 0.01 if k == "similarity" else 0
                if section["after"][k] < section["before"][k] - allowance:
                    raise ValueError(f"Regression in {route} {k}")
        if any(report["total"]["all"]["shift"][k] < 0 for k in NAMES):
            raise ValueError("Overall judge regression")
        groq = report["total"]["groq"]
        if groq["shift"]["faithfulness"] < -0.01 * groq["before"]["n"]:
            raise ValueError("Faithfulness fell by more than one percentage point")
        if any(groq["shift"][k] < 0 for k in ("correctness", "relevancy")):
            raise ValueError("Quality regression")
        save(ROOT / "frontend" / "ragas-update.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--publish",
        action="store_true",
        help="Update the local report after regression checks",
    )
    asyncio.run(run(parser.parse_args().publish))
