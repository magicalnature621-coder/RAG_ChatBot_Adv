"""Freeze the benchmark independently of the serving code. Export local answers for Ragas."""

import argparse
import hashlib
import json
import os
from pathlib import Path
from time import perf_counter

os.environ["LLM_PROVIDER"] = "local"
os.environ["PYTHON_DOTENV_DISABLED"] = "1"
from backend.rag.pipeline import RAGPipeline
from backend.rag.library import normtext, phrases

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / ".runtime" / "ragas"
KEYS = ("slug", "kind", "question", "expected", "expected_sources")


def fingerprint(obj):
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def freeze():
    source = json.loads(
        (OUT.parent / "site-evaluation.json").read_text(encoding="utf8")
    )
    cases = [{k: row[k] for k in KEYS} for row in source["cases"]]
    benchmark = dict(version=source["version"], cases=cases)
    file = OUT / "questions.json"
    if file.exists() and json.loads(file.read_text(encoding="utf8")) != benchmark:
        raise ValueError(
            "The saved benchmark differs. Archive the existing evaluation before changing sets."
        )
    if not file.exists():
        file.write_text(json.dumps(benchmark, ensure_ascii=False), encoding="utf8")
    return benchmark


def reference(case, docs):
    """Independent source span anchored with BOTH the published clue and withheld words."""
    if case["kind"] != "passage":
        return " · ".join(case["expected"])
    quote = phrases(case["question"])[0]
    expected = normtext(case["expected"][0])
    doc = docs[case["expected_sources"][0]]
    for pair in (quote + " " + expected, expected + " " + quote):
        if " " + pair + " " not in doc:
            continue
        left, right = doc.split(" " + pair + " ", 1)
        return " ".join(left.split()[-18:] + [pair] + right.split()[:18])
    raise ValueError("Cannot reconstruct the reference span for " + case["slug"])


def vectors(rows):
    # Keep the encoder in the app environment. Split long lists into chunks so the
    # MiniLM token limit cannot silently discard most of an answer.
    from backend.rag.embeddings import net
    import numpy as np

    model = net("encoder")
    texts = sorted({r[k] for r in rows for k in ("reference", "response")})
    cached = {}
    for name in ("baseline", "current"):
        folder = OUT / name
        if not (folder / "inputs.json").exists():
            continue
        previous = json.loads((folder / "inputs.json").read_text(encoding="utf8"))
        if previous["encoder"] == model.version:
            vectors = np.load(folder / "vectors.npy", allow_pickle=False)
            cached.update(zip(previous["texts"], vectors, strict=True))
    parts = {}
    for text in texts:
        if text in cached:
            continue
        # Tokenizer supplies the exact token boundaries and all overflow chunks.
        enc = model.tokenizer.encode(text)
        parts[text] = [
            text[e.offsets[1][0] : max(b for _, b in e.offsets)] or " "
            for e in [enc, *enc.overflowing]
        ]
    unique = sorted(set(p for group in parts.values() for p in group), key=len)
    print("Encoding", len(unique), "chunks", flush=True)
    chunks = {}
    for n in range(0, len(unique), 16):
        group = unique[n : n + 16]
        chunks.update(zip(group, model.predict(group), strict=True))
    for text, group in parts.items():
        v = np.average(
            [chunks[p] for p in group], axis=0, weights=[max(len(p), 1) for p in group]
        )
        cached[text] = v / np.linalg.norm(v)
    matrix = np.stack([cached[t] for t in texts])
    if not np.isfinite(matrix).all():
        raise ValueError("Invalid embeddings")
    return model.version, texts, matrix


def run(label):

    OUT.mkdir(exist_ok=True)
    bench = freeze()
    manifest = json.loads((OUT.parent / "manifest.json").read_text(encoding="utf8"))
    if bench["version"] != manifest["version"]:
        raise ValueError("Catalogue changed. Rebuild the site benchmark.")
    app = RAGPipeline()
    docs = {url: " " + normtext(d["text"]) + " " for url, d in app.library.docs.items()}
    rows = []
    for i, case in enumerate(bench["cases"]):
        ref = reference(case, docs)
        start = perf_counter()
        answer = app.query(case["question"])
        elapsed = round((perf_counter() - start) * 1000, 2)
        sources = answer["sources"]
        rows.append(
            dict(
                **case,
                id=i + 1,
                reference=ref,
                response=answer["answer"],
                contexts=[s["snippet"] for s in sources],
                urls=[s["url"] for s in sources],
                ms=elapsed,
            )
        )
    save_export(label, bench, rows)


def save_export(label, bench, rows):
    import numpy as np

    dest = OUT / label
    dest.mkdir(exist_ok=True)
    print(label, len(rows), "responses", flush=True)
    (dest / "answers.json").write_text(
        json.dumps(rows, ensure_ascii=False), encoding="utf8"
    )
    rev, texts, matrix = vectors(rows)
    np.save(dest / "vectors.npy", matrix, allow_pickle=False)
    (dest / "inputs.json").write_text(
        json.dumps(
            dict(
                version=bench["version"],
                benchmark=fingerprint(bench),
                answers=fingerprint(rows),
                encoder=rev,
                texts=texts,
            ),
            ensure_ascii=False,
        ),
        encoding="utf8",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("label", choices=["baseline", "current"])
    run(parser.parse_args().label)
