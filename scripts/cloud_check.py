"""Offline Linux acceptance check. No public traffic, no promotion, no Groq calls."""

import os
import shutil
import tempfile
from pathlib import Path
import subprocess
from backend import releases
from backend.rag.pipeline import RAGPipeline
from scripts.refresh import ACTIVE, HOME, exclusive, read
from scripts.stage import stage
from scripts.quality import run


def main():
    os.environ["REFRESH_GROQ"] = "0"
    os.environ["LLM_PROVIDER"] = "local"
    with exclusive(HOME / "run.lock"), tempfile.TemporaryDirectory(dir=HOME) as temp:
        version = read(ACTIVE)["current"]
        prior = releases.folder(version)
        if not prior or releases.identity(prior) != version:
            raise ValueError("Expected a verified initial release")
        work = Path(temp)
        shutil.copytree(prior / "site", work / "site")
        delta, reused = stage(work, prior)
        if any(delta.values()):
            raise ValueError("Staged content differs from seed")
        app = RAGPipeline(snapshot=work)
        report = run(app, work, read(prior / "library.json"), prior)
        if report["live"] or report["reused"] != 200:
            raise ValueError("Expected exact replay")
        print("Verified", version, reused, "embeddings", report)
        if os.getenv("RAGAS_PYTHON"):
            subprocess.run(
                [os.environ["RAGAS_PYTHON"], "-m", "scripts.refresh_judge", "--check"],
                timeout=120,
                check=True,
            )
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            page = browser.new_page()
            page.set_content("<main>CampusBot</main>")
            if page.inner_text("main") != "CampusBot":
                raise ValueError("Chromium unavailable")
            browser.close()
        print("Browser ready")


if __name__ == "__main__":
    main()
