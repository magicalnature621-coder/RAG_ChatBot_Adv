"""Run a reviewed refresh outside the request handler, locally or from a scheduled job."""

import json
import tempfile
from pathlib import Path
import shutil
import subprocess
import sys
from backend.crawler.crawler import refresh, DATA


def main():
    root = DATA.parent
    report = root / "frontend/evaluation.json"
    files = [DATA / "vector_index.json", DATA / "structured.json", report]
    with tempfile.TemporaryDirectory(dir=DATA) as work:
        directory = Path(work)
        refresh(directory)
        candidate = json.loads(
            (directory / "vector_index.json").read_text(encoding="utf8")
        )
        previous = json.loads(files[0].read_text(encoding="utf8"))
        if len(candidate["chunks"]) < len(previous["chunks"]) * 0.85:
            raise ValueError("Too much content disappeared in a single refresh.")
        for file in files:
            shutil.copyfile(file, directory / (file.name + ".bak"))
        try:
            for file in files[:2]:
                (directory / file.name).replace(file)
            subprocess.run(
                [sys.executable, "-m", "scripts.evaluate"], cwd=root, check=True
            )
            result = json.loads(report.read_text(encoding="utf8"))
            if result["passed"] != result["count"]:
                raise ValueError("One or more regression checks failed.")
            subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=root, check=True)
        except BaseException:
            for file in files:
                (directory / (file.name + ".bak")).replace(file)
            raise
        print("Candidate prepared. Review changes before publishing.")


if __name__ == "__main__":
    main()
