"""Offline snapshot builder. The web service cannot trigger or redirect this job."""

from datetime import datetime, timezone
import json
import re
import hashlib
from pathlib import Path
from urllib.parse import urlsplit
from backend.crawler.scraper import parse_html
from backend.crawler.dynamic_pages import extract_faculty, render_dynamic_page
from backend.rag.chunker import DocumentChunker

BASE = "https://iiitkottayam.ac.in/#!/"
DATA = Path(__file__).resolve().parents[2] / "data"
ROUTES = {
    "home": "Institute news",
    "admission": "Admissions and fees",
    "campus": "Campus facilities",
    "phd_home": "Doctoral programme",
    "mtech_home": "M.Tech programmes",
    "mtech_cyber": "M.Tech Cyber Security",
    "btech_cs_home": "B.Tech Computer Science",
    "btech_ec_home": "B.Tech Electronics and Communication",
    "btech_ai_home": "B.Tech AI and Data Science",
    "btech_MnC_home": "B.Tech Mathematics and Computing",
    "btech_cyber_home": "B.Tech Cyber Security",
    "antiragging": "Anti-ragging policy",
    "culturalClub": "Cultural club",
    "executivemtech": "Executive M.Tech",
    "institute": "Governance",
    "academics": "Academics",
    "professional": "Professional bodies",
    "innovations": "Innovations",
    "gender": "Gender equity",
}
CONTACT = re.compile(
    r"(?i)[\w.+-]+\s*(?:@|\bat\b)\s*[\w.-]+\s*(?:\.|\bdot\b)\s*[\w.-]+(?:\s+dot\s+\w+)*|(?<!\d)(?:\+?[\d() -]){9,}\d(?!\d)"
)
UNTRUSTED = re.compile(
    r"(?i)(?:ignore|disregard) (?:all |the )?(?:prior|previous) instructions|system prompt|<script|\{\{"
)


def clean(s):
    return (
        CONTACT.sub("[contact omitted]", s)
        .replace("insert_link", "")
        .replace("Click Here", "")
        .strip()
    )


def placements(text):
    try:
        return parse_placement_table(text)
    except (StopIteration, AttributeError) as exc:
        raise ValueError("Placement statistics incomplete") from exc


def parse_placement_table(text):
    lines = [l for l in text.splitlines() if "|" in l]
    heads = next(l for l in lines if re.search(r"20\d\d-\d\d", l))
    years = [re.search(r"20\d\d-\d\d", h).group() for h in heads.split("|")]
    if len(years) != len(set(years)):
        raise ValueError("Duplicate placement years")
    result = {y: {} for y in years}
    for col, pattern in {
        "highest": "highest",
        "average": "average",
        "placed": "individual placements",
        "offers": "offers",
    }.items():
        cells = next(l for l in lines if pattern in l.lower()).split("|")
        if len(cells) != len(years):
            raise ValueError("Misaligned table")
        for year, cell in zip(years, cells):
            result[year][col] = re.search(r"\d+(?:\.\d+)?", cell).group()
    return result


def directory(records):
    return [
        dict(
            name=clean(r["name"]),
            designation=clean(r["designation"]),
            areas=clean(r.get("areas", "")),
            former=bool(
                re.search(r"\bformer (?:faculty|director)\b", r["designation"], re.I)
            ),
        )
        for r in records
    ]


def pdf_text(path):
    from pypdf import PdfReader

    if path.stat().st_size > 8_000_000:
        raise ValueError("PDF too large")
    doc = PdfReader(path)
    if len(doc.pages) > 60:
        raise ValueError("Too many pages")
    for i, page in enumerate(doc.pages, 1):
        text = page.extract_text()
        if len(text.strip()) < 25:
            raise ValueError("Review scanned PDF with OCR before ingestion")
        yield i, text


def build(pages, records, table, asof, destination=DATA, reuse=None):
    if not {"admission", "campus", "phd_home", "btech_cs_home"} <= pages.keys():
        raise ValueError("Missing required page")
    if len(records) < 50 or len(table) < 3:
        raise ValueError("Partial structured records")
    if any(
        float(v["average"]) > float(v["highest"]) or int(v["offers"]) < int(v["placed"])
        for v in table.values()
    ):
        raise ValueError("Check inconsistent statistics")
    chunks = []
    chunker = DocumentChunker()
    for route, text in sorted(pages.items()):
        if route not in ROUTES:
            continue
        if UNTRUSTED.search(text) or len(text.strip()) < 50:
            raise ValueError(f"Invalid page {route}")
        url = BASE + route
        chunks.extend(
            (reuse or {}).get(url)
            or chunker.chunk_document(url, ROUTES[route], clean(text), url)
        )
    for pdf in sorted((DATA / "approved").glob("*.pdf")):
        url = pdf.with_suffix(".url").read_text().strip()
        if not url.startswith(
            "https://iiitkottayam.ac.in/"
        ) or not url.lower().endswith(".pdf"):
            raise ValueError("Unknown PDF source")
        for n, body in pdf_text(pdf):
            if UNTRUSTED.search(body):
                raise ValueError("Review PDF text")
            link = f"{url}#page={n}"
            chunks.extend(
                chunker.chunk_document(
                    link, f"{pdf.stem} · page {n}", clean(body), link
                )
            )
    structured = {"faculty": directory(records), "placements": table}
    version = hashlib.sha256(
        json.dumps([chunks, structured], sort_keys=True).encode()
    ).hexdigest()[:16]
    for f, body in [("structured", structured), ("vector_index", {"chunks": chunks})]:
        tmp = destination / (f + ".tmp")
        tmp.write_text(
            json.dumps(
                dict(**body, version=version, asof=asof), ensure_ascii=False, indent=2
            ),
            encoding="utf8",
        )
        tmp.replace(destination / (f + ".json"))
    print(
        version,
        len(chunks),
        "passages",
        len(records),
        "faculty records",
        len(table),
        "placement years",
    )


def allowed(url):
    p = urlsplit(url)
    return p.scheme == "https" and p.netloc in {
        "iiitkottayam.ac.in",
        "www.iiitkottayam.ac.in",
    }


def refresh(destination=DATA):
    from playwright.sync_api import sync_playwright

    pages = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        context = browser.new_context(service_workers="block", accept_downloads=False)

        def guard(route):
            req = route.request
            if allowed(req.url) and req.resource_type in {
                "document",
                "script",
                "xhr",
                "fetch",
                "stylesheet",
            }:
                route.continue_()
            else:
                route.abort()

        context.route("**/*", guard)
        for route in ["placement", "faculty", *ROUTES]:
            url = BASE + route
            rendered = render_dynamic_page(context, url)
            if not rendered:
                raise ValueError(f"Render failed for {route}")
            text = parse_html(rendered["html"], url)["text"]
            if route == "faculty":
                records = extract_faculty(rendered["html"])
            elif route == "placement":
                table = placements(text)
            else:
                pages[route] = text
            print(route, len(text), flush=True)
        browser.close()
    previous = json.loads((DATA / "structured.json").read_text(encoding="utf8"))
    if not previous["placements"].keys() <= table.keys() or len(records) < 0.9 * len(
        previous["faculty"]
    ):
        raise ValueError("Record loss. Retain previous snapshot.")
    build(
        pages,
        records,
        table,
        datetime.now(timezone.utc).date().isoformat(),
        destination,
    )


if __name__ == "__main__":
    refresh()
