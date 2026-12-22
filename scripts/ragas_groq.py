"""Run the real question router with opt-in, rate-limited Groq requests.

Use --live to fill missing completions. Exact prompt matches can be replayed
through the same response checks without another API call. No labels or
reference answers are sent to the model.
"""

import argparse
from collections import Counter
import json
import os
from time import monotonic, sleep

from scripts.ragas_export import OUT, fingerprint, freeze, reference, save_export
from backend import database as db
from backend.rag import groq
from backend.rag.library import normtext
from backend.rag.llm import LLMProvider, MODELS
from backend.rag.pipeline import RAGPipeline


def save(file, data):
    tmp = file.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")
    tmp.replace(file)


class Measured(LLMProvider):
    def __init__(self, folder, live):
        super().__init__()
        self.folder = folder
        self.live = live
        self.calls = 0
        self.next_call = 0
        self.origin = "local"

    def _cache(self, model, prompt):
        stamp = fingerprint(
            [model, groq.POLICY, groq.FORMAT, prompt, "low-0.2-1200-v1"]
        )
        return self.folder / (stamp + ".json")

    def _generate(self, key, prompt, sources, fallback, require_all):
        path = self._cache(os.getenv("GROQ_MODEL", MODELS["groq"]), prompt)
        if path.is_file():
            item = json.loads(path.read_text(encoding="utf8"))
            self.origin = "replay"
            return self._render(
                item["raw"], item["tokens"], sources, fallback, require_all, prompt
            )
        if not self.live:
            raise RuntimeError("Missing completion. Run with --live to request it.")
        return super()._generate(key, prompt, sources, fallback, require_all)

    def _completion(self, key, model, prompt):
        self.next_call = monotonic() + 6.4
        self.calls += 1
        raw, units = super()._completion(key, model, prompt)
        self.origin = "live"
        save(self._cache(model, prompt), dict(raw=raw, tokens=units))
        return raw, units


def run(label, live):
    bench = freeze()
    if len(bench["cases"]) != 3247:
        raise ValueError("Expected the frozen 3,247-question benchmark")
    manifest = json.loads((OUT.parent / "manifest.json").read_text(encoding="utf8"))
    if bench["version"] != manifest["version"]:
        raise ValueError("Snapshot changed")
    os.environ.update(CAMPUSBOT_LOCAL_PREVIEW="1", APP_ENV="development")
    os.environ.pop("LLM_PROVIDER", None)
    if not groq.key():
        raise RuntimeError("Configure a local Groq key first")
    db.init_db()
    pipeline = RAGPipeline()
    folder = OUT / "groq-cache"
    folder.mkdir(exist_ok=True)
    meter = pipeline.llm = Measured(folder, live)
    docs = {
        url: " " + normtext(d["text"]) + " " for url, d in pipeline.library.docs.items()
    }
    rows = []
    counts = Counter()
    dest = OUT / label
    dest.mkdir(exist_ok=True)
    for i, case in enumerate(bench["cases"], 1):
        # Pacing outside the request/timeout. Accounts for free-tier requests per minute.
        if meter.next_call > monotonic():
            sleep(max(0, meter.next_call - monotonic()))
        meter.origin = "local"
        if not groq.key():
            raise RuntimeError("Groq key unavailable")
        start = monotonic()
        result = pipeline.query(case["question"])
        ms = round((monotonic() - start) * 1000, 2)
        reason = result.get("fallback_reason", "")
        if result["provider"] == "fallback" and reason != "answer validation":
            raise RuntimeError(
                f"Stopped at question {i}: {reason}. Resume with the same command."
            )
        sources = result["sources"]
        counts[result["provider"]] += 1
        rows.append(
            dict(
                **case,
                id=i,
                reference=reference(case, docs),
                response=result["answer"],
                contexts=[s["snippet"] for s in sources],
                urls=[s["url"] for s in sources],
                provider=result["provider"],
                origin=meter.origin,
                tokens=result["tokens"],
                reason=reason,
                ms=ms if meter.origin != "replay" else None,
            )
        )
        if meter.origin != "local" or i % 250 == 0:
            print(i, dict(counts), "new requests", meter.calls, flush=True)
            save(
                dest / "progress.json",
                dict(processed=i, counts=counts, calls=meter.calls),
            )
    if not counts["groq"]:
        raise RuntimeError("No Groq outputs")
    save_export(label, bench, rows)
    print("Completed", label, counts, "live calls", meter.calls, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("label", choices=["groq-initial", "groq", "candidate"])
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    run(args.label, args.live)
