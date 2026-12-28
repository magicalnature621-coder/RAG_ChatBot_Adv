"""Run inside the isolated judge environment only."""

import asyncio
import sys
import os
from pathlib import Path
import httpx
from scripts.ragas_score import (
    score_inputs,
    ragas,
    METRICS,
    ROOT,
    read,
    save,
    fingerprint,
)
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
)


async def judge(work):
    report = read(ROOT / "frontend/ragas-sample.json")
    ids = {item["id"] for item in report["items"]}
    rows = read(work / "changed.json") if work else []
    meta = report["update"]
    encoder = Encoder()
    if (
        len(ids) != 200
        or len(rows) > 200
        or any(row["id"] not in ids for row in rows)
        or ragas.__version__ != meta["ragas"]
        or MODEL != meta["model"]
        or VERSION != meta["protocol"]
        or encoder.model.version != meta["encoder"]
        or meta["strictness"] != 1
    ):
        raise ValueError("Changed judge protocol")
    with httpx.Client(
        base_url=os.getenv("OLLAMA_URL", "http://127.0.0.1:11434"),
        timeout=420,
        trust_env=False,
    ) as client:
        if not any(
            m["digest"] == meta["digest"] and m["name"] == MODEL
            for m in client.get("/api/tags").json()["models"]
        ):
            raise ValueError("Judge unavailable")
        if not work:
            print("Verified pinned Ollama model, RAGAS and encoder")
            return
        folder = work / "scores"
        folder.mkdir(exist_ok=True)
        (folder / "cache").mkdir(exist_ok=True)
        llm = Judge(client, folder / "cache", cpu=True)
        metrics = [
            Faithfulness(llm=llm),
            AnswerCorrectness(llm=llm, embeddings=encoder),
            AnswerRelevancy(llm=llm, embeddings=encoder, strictness=1),
        ]
        for row in rows:
            dest = folder / (fingerprint(row) + ".json")
            if dest.exists():
                continue
            result = (await score_inputs([row], [{}], encoder))[0]
            await score_row(row, result, metrics)
            if result["errors"]:
                raise ValueError(result["errors"])
            save(dest, {k: result[k] for k in (*METRICS, *NAMES)})


if __name__ == "__main__":
    asyncio.run(judge(None if sys.argv[1] == "--check" else Path(sys.argv[1])))
