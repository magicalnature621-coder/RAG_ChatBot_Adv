"""Create a private runtime seed for a fresh Linux host. No credentials or chat data."""

import shutil
from unittest.mock import patch
from backend import releases
from scripts.quality import FROZEN_HASH, frozen
from scripts.ragas_export import OUT, fingerprint
from scripts.ragas_groq import Measured
from scripts.refresh import ROOT, ACTIVE, HOME, exclusive, read, save

DEST = ROOT / ".runtime/cloud-seed"


def copy_site(src, dest):
    routes = read(src / "routes.json")
    save(dest / "routes.json", routes)
    for slug in routes:
        name = slug.replace("/", "__") + ".json"
        if "\\" in name or ":" in name:
            raise ValueError("Invalid page path")
        shutil.copyfile(src / name, dest / name)


def export(dest):
    if dest.exists():
        raise FileExistsError("Use a new destination for each private seed")
    sample = frozen()
    if fingerprint(sample) != FROZEN_HASH:
        raise ValueError("Frozen sample mismatch")
    pointer = read(ACTIVE)
    version = pointer["current"]
    source = releases.folder(version)
    if not source or releases.identity(source) != version:
        raise ValueError("Expected a verified release")
    prior = read(source / "sample.json")
    if len(prior) != 200:
        raise ValueError("Expected exactly 200 cases")
    app = releases.load(version)
    prompts = set()

    class Recorder(Measured):
        def _cache(self, model, prompt):
            file = super()._cache(model, prompt)
            prompts.add(file)
            return file

    app.llm = Recorder(OUT / "groq-cache", False)
    with patch("backend.rag.groq.key", return_value="offline-replay"):
        for row, case in zip(prior, sample, strict=True):
            if row["id"] != case["id"] or row["question"] != case["question"]:
                raise ValueError("Changed benchmark")
            result = app.query(row["question"])
            if (
                result["answer"] != row["response"]
                or result["provider"] != row["provider"]
                or [s["snippet"] for s in result["sources"]] != row["contexts"]
                or [s["url"] for s in result["sources"]] != row["urls"]
            ):
                raise ValueError("Changed replay")
    save(dest / "ragas/sample200/frozen.json", sample)
    cache = dest / "ragas/groq-cache"
    cache.mkdir()
    for file in prompts:
        shutil.copyfile(file, cache / file.name)
    for name in ("library", "directory", "programmes", "manifest"):
        shutil.copyfile(HOME.parent / (name + ".json"), dest / (name + ".json"))
    copy_site(HOME.parent / "site", dest / "site")
    target = dest / "refresh/versions" / version
    target.mkdir(parents=True)
    for name in (*releases.FILES, "evaluation", "build"):
        shutil.copyfile(source / (name + ".json"), target / (name + ".json"))
    copy_site(source / "site", target / "site")
    if releases.identity(target) != version:
        raise ValueError("Seed verification failed")
    save(dest / "refresh/active.json", dict(current=version, previous="original"))
    print(
        "Seed verified:", version, len(sample), "cases,", len(prompts), "cached prompts"
    )


if __name__ == "__main__":
    with exclusive(HOME / "run.lock"):
        export(DEST)
