"""Build the public Amplify Hosting ZIP and generate its reverse proxy rules."""

import json
import re
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = (
    "index.html",
    "coverage.html",
    "report.html",
    "campus.svg",
    "mark.svg",
    "css/style.css",
    "js/app.js",
    "js/coverage.js",
    "js/ragas.js",
    "js/report.js",
    "evaluation.json",
    "site-evaluation.json",
    "ragas-groq.json",
    "ragas-judge.json",
    "ragas-sample.json",
    "ragas-update.json",
    "ragas.json",
)


def hosting_config(host):
    if not re.fullmatch(r"[a-z0-9]+\.lambda-url\.[a-z0-9-]+\.on\.aws", host):
        raise ValueError("Expected a Lambda Function URL hostname")
    return {
        "cacheConfig": {"type": "AMPLIFY_MANAGED"},
        "customRules": [
            {"source": path, "target": f"https://{host}{path}", "status": "200"}
            for path in ("/api/<*>", "/readyz", "/healthz")
        ],
        "customHeaders": """customHeaders:
  - pattern: '**/*'
    headers:
      - key: Cache-Control
        value: no-store
      - key: X-Content-Type-Options
        value: nosniff
      - key: Referrer-Policy
        value: no-referrer
      - key: X-Frame-Options
        value: DENY
      - key: Content-Security-Policy
        value: "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'; object-src 'none'"
""",
    }


def package(target):
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in PUBLIC:
            archive.write(ROOT / "frontend" / name, name)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--lambda-host")
    args = parser.parse_args()
    output = ROOT / ".runtime" / "amplify"
    package(output / "site.zip")
    if args.lambda_host:
        (output / "hosting.json").write_text(
            json.dumps(hosting_config(args.lambda_host)), encoding="utf8"
        )
