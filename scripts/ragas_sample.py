"""Reproducible 200-question paired evaluation, independent of the full-run queue."""

import argparse
import asyncio
import random
from datetime import datetime, timezone
import httpx
from scripts.ragas_compare import (
    BASE,
    CANDIDATE,
    check_quotes,
    journal,
    paired_summary,
    validate,
)
from scripts.ragas_score import ROOT, OUT, read, save, fingerprint, ragas, summarize
from scripts.ragas_judge import (
    MODEL,
    VERSION,
    NAMES,
    Encoder,
    Judge,
    Faithfulness,
    AnswerCorrectness,
    AnswerRelevancy,
    score_row,
    summary,
)


def select(rows):
    rng = random.Random(42)
    selection = [r for r in rows if r["provider"] == "groq"]
    if len(selection) != 67:
        raise ValueError("Unexpected Groq cohort")
    for kind, n in [("direct", 33), ("short", 20), ("passage", 80)]:
        pool = [r for r in rows if r["provider"] == "local" and r["kind"] == kind]
        if kind == "passage":
            by_page = {}
            for r in pool:
                by_page.setdefault(r["slug"], []).append(r)
            selection.extend(
                rng.choice(g) for g in rng.sample(list(by_page.values()), n)
            )
        else:
            selection.extend(rng.sample(pool, n))
    if len({r["id"] for r in selection}) != 200:
        raise ValueError("Sample IDs not unique")
    return sorted(selection, key=lambda r: r["id"])


async def main(cpu=False):
    bench = read(OUT / "questions.json")
    before, after = [read(d / "answers.json") for d in (BASE, CANDIDATE)]
    changed = validate(before, after, bench)
    if any(a["provider"] != b["provider"] for a, b in zip(before, after, strict=True)):
        raise ValueError("Provider changed")
    rows = select(before)
    ids = [r["id"] for r in rows]
    comparison = read(ROOT / "frontend/ragas-update.json")
    meta = {
        k: comparison[k]
        for k in (
            "run",
            "benchmark",
            "answers",
            "ragas",
            "model",
            "digest",
            "encoder",
            "protocol",
            "strictness",
        )
    }
    if (
        meta["benchmark"] != fingerprint(bench)
        or meta["answers"] != fingerprint(before)
        or comparison["candidate"] != fingerprint(after)
        or meta["protocol"] != VERSION
        or meta["ragas"] != ragas.__version__
        or meta["model"] != MODEL
        or meta["strictness"] != 1
    ):
        raise ValueError("Frozen inputs changed")
    folder = BASE / "judge" / fingerprint(meta)
    previous = journal(folder / "scores.jsonl")
    changes = read(CANDIDATE / "changes.json")
    newer = {r["id"]: r for r in changes["changes"]}
    if changes["inputs"] != comparison["candidate"] or set(newer) != set(changed):
        raise ValueError("Mismatched updates")
    dest = OUT / "sample200"
    dest.mkdir(exist_ok=True)
    saved = dest / (fingerprint([meta, ids]) + ".json")
    if saved.exists():
        previous.update({r["id"]: r for r in read(saved)})

    def complete(i):
        return all(k in previous.get(i, {}) for k in NAMES)

    todo = [r for r in rows if not complete(r["id"])]
    print(
        "Selected",
        len(ids),
        "Pages",
        len(set(r["slug"] for r in rows)),
        "Remaining",
        len(todo),
        flush=True,
    )
    save(dest / "ids.json", ids)
    if todo:
        encoder = Encoder()
        if encoder.model.version != meta["encoder"]:
            raise ValueError("Encoder changed")
        with httpx.Client(
            base_url="http://127.0.0.1:11434", timeout=420, trust_env=False
        ) as client:
            if not any(
                m["digest"] == meta["digest"] and m["name"] == MODEL
                for m in client.get("/api/tags").json()["models"]
            ):
                raise ValueError("Judge changed")
            judge = Judge(client, folder / "cache", cpu=cpu)
            metrics = [
                Faithfulness(llm=judge),
                AnswerCorrectness(llm=judge, embeddings=encoder),
                AnswerRelevancy(llm=judge, embeddings=encoder, strictness=1),
            ]
            for row in sorted(todo, key=lambda r: len(r["response"])):
                i = row["id"]
                result = previous.setdefault(i, {"id": i})
                await score_row(row, result, metrics)
                save(saved, [previous[x] for x in ids if x in previous])
                print(sum(complete(x) for x in ids), i, result["errors"], flush=True)
    if any(
        not complete(i) or (i in newer and not all(k in newer[i] for k in NAMES))
        for i in ids
    ):
        raise RuntimeError("Incomplete scores. Resume after reviewing failures.")
    current = {**previous, **newer}
    report(rows, after, meta, comparison, previous, current, changed, dest)


def report(rows, after, meta, comparison, previous, current, changed, dest):
    import csv
    from scripts.ragas_score import METRICS

    reports = [
        read(d / "scores.json")
        for d in (OUT / "current", OUT / "groq-initial", BASE, CANDIDATE)
    ]
    for info in reports:
        if any(info[k] != meta[k] for k in ("benchmark", "ragas", "encoder")):
            raise ValueError("Cannot compare different benchmarks")
        for r in rows:
            entry = info["scores"][r["id"] - 1]
            if any(entry[k] != r[k] for k in ("id", "kind", "slug")):
                raise ValueError("Mismatched scores")
    if (
        reports[-1]["answers"] != comparison["candidate"]
        or reports[2]["run"] != meta["run"]
    ):
        raise ValueError("Mismatched answers")

    def group(items):
        trial, judged, update = {}, {}, {}
        for route in ("all", "groq", "local"):
            selected = [r for r in items if route == "all" or r["provider"] == route]
            if not selected:
                continue
            ids = [r["id"] for r in selected]
            trial[route] = {
                key: summarize([rep["scores"][i - 1] for i in ids])
                for key, rep in zip(
                    ["local", "trial", "final"], reports[:3], strict=True
                )
            }
            judged[route] = summary(selected, previous)
            update[route] = paired_summary(
                ids,
                previous,
                current,
                reports[2]["scores"],
                reports[3]["scores"],
                changed,
            )
        return trial, judged, update

    stamp = datetime.now(timezone.utc).isoformat()
    trial = {
        "run": reports[2]["run"],
        "previous_run": reports[0]["run"],
        "version": reports[0]["version"],
        **meta,
    }
    judged = dict(**meta, updated=stamp, state="finished")
    update = dict(
        **meta,
        candidate=comparison["candidate"],
        quotes=check_quotes([after[r["id"] - 1] for r in rows]),
    )
    parts = (trial, judged, update)
    for obj, section in zip(parts, group(rows), strict=True):
        obj["total"] = section
    for key, out in (("kind", "groups"), ("slug", "pages")):
        for obj in parts:
            obj[out] = {}
        for label in sorted({r[key] for r in rows}):
            for obj, section in zip(
                parts, group([r for r in rows if r[key] == label]), strict=True
            ):
                obj[out][label] = section
    items = []
    for r in rows:
        i = r["id"]

        def metrics(data, score):
            return {
                **{k: data[i][k] for k in NAMES},
                **{k: score["scores"][i - 1][k] for k in METRICS},
            }

        items.append(
            {k: r[k] for k in ("id", "kind", "slug", "provider")}
            | dict(
                before=metrics(previous, reports[2]), after=metrics(current, reports[3])
            )
        )
    with (dest / "scores.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        names = (*NAMES, *METRICS)
        writer.writerow(
            [
                "ID",
                "Question",
                "Source page",
                "Question type",
                "Provider",
                *[f"{phase} {k}" for phase in ["before", "after"] for k in names],
            ]
        )
        for r, item in zip(rows, items, strict=True):
            q = r["question"]
            writer.writerow(
                [
                    item["id"],
                    "'" + q if q.lstrip().startswith(("=", "+", "-", "@")) else q,
                    r["slug"],
                    r["kind"],
                    r["provider"],
                    *[item[phase][k] for phase in ("before", "after") for k in names],
                ]
            )
    save(
        ROOT / "frontend/ragas-sample.json",
        dict(trial=trial, judged=judged, update=update, items=items, seed=42),
    )
    print("Scores", summary(rows, current), update["total"]["all"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cpu",
        action="store_true",
        help="Use CPU for pending Ollama requests if GPU memory is limited",
    )
    asyncio.run(main(cpu=parser.parse_args().cpu))
