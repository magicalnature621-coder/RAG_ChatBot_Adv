"""Check the published 200-question sample offline. No network or new judge calls."""

from collections import Counter
import json
from unittest.mock import patch

from backend.rag.pipeline import RAGPipeline
from scripts.ragas_export import OUT, ROOT, fingerprint
from scripts.ragas_groq import Measured


def check():
    report = json.loads(
        (ROOT / "frontend/ragas-sample.json").read_text(encoding="utf8")
    )
    saved = json.loads((OUT / "candidate/answers.json").read_text(encoding="utf8"))
    ids = [row["id"] for row in report["items"]]
    if (
        len(ids) != 200
        or len(set(ids)) != 200
        or fingerprint(saved) != report["update"]["candidate"]
    ):
        raise ValueError("Saved responses do not match the published sample")
    app = RAGPipeline()
    meter = app.llm = Measured(OUT / "groq-cache", live=False)
    changes = {}
    origins = Counter()
    # A placeholder selects the actual Groq routing code. Measured requires
    # an exact prompt cache hit or raises, before attempting a remote request.
    with patch("backend.rag.groq.key", return_value="offline-replay"):
        for i in ids:
            case = saved[i - 1]
            meter.origin = "local"
            result = app.query(case["question"])
            origins[meter.origin] += 1
            fields = {
                "response": result["answer"],
                "contexts": [s["snippet"] for s in result["sources"]],
                "urls": [s["url"] for s in result["sources"]],
                "provider": result["provider"],
            }
            diff = [k for k, v in fields.items() if v != case[k]]
            if diff:
                changes[i] = diff
    print(
        f"{len(ids)} questions, {dict(origins)}, {meter.calls} live calls, {len(changes)} changes"
    )
    if changes or meter.calls:
        raise RuntimeError(
            f"Re-evaluate changed inputs before reusing scores: {changes}"
        )


if __name__ == "__main__":
    check()
