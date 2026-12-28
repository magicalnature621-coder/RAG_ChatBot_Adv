"""Read public institute SPA views into a local, untracked staging area."""

import json, re, sys, os
from playwright.sync_api import sync_playwright
from backend.crawler.crawler import allowed, BASE, DATA
from backend.crawler.dynamic_pages import main_content_html
from backend.crawler.scraper import parse_html

CACHE = DATA.parent / ".runtime" / "site"
SUBS = ["mtech", "phd", "emtech", "imtech"]


def inventory(routes_html, homepage):
    routes = dict.fromkeys(re.findall(r'\.when\(\s*["\']/([^"\']+)', routes_html))
    links = re.findall(r'href=["\']#!/?([\w/]+)["\']', homepage)
    standard = [r for r in routes if re.fullmatch(r"[\w/-]+", r)]
    tabs = [r for r in links if "/" in r and r.split("/")[0] + "/:tab" in routes]
    return list(
        dict.fromkeys(
            [
                "campus",
                "faculty",
                "mtech_home",
                "phd_home",
                "mtech_cyber",
                "placement",
                *standard,
                *tabs,
            ]
        )
    )


def permitted(url):
    return allowed(url) or any(
        url.startswith(f"https://{s}.iiitkottayam.ac.in/") for s in SUBS
    )


def discover(ctx):
    def get(path):
        res = ctx.request.get(BASE.split("#")[0] + path, max_redirects=0, timeout=45000)
        if res.status != 200:
            raise RuntimeError("Inventory unavailable")
        return res.text()

    routes = inventory(get("scripts/app.js"), get(""))
    pages = {name: f"https://{name}.iiitkottayam.ac.in/" for name in SUBS}
    if len(routes) > 350 or any("__" in r or r in {*SUBS, "routes"} for r in routes):
        raise ValueError("Unexpected route inventory")
    pages.update({r: BASE + r for r in routes})
    return pages


def rendered(slug, body):
    if body.strip() in {"", "IIIT Kottayam"}:
        return False
    if slug == "admission":
        from backend.rag.fees import tables

        return all(tables(body))
    return True


def collect(reuse=False, only=(), cache=CACHE, previous=None, strict=False):
    cache.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch(
            headless=True,
            env={
                k: v
                for k, v in os.environ.items()
                if not k.startswith(
                    ("GROQ_", "DATABASE_", "POSTGRES_", "OLLAMA_", "APP_ORIGIN")
                )
            },
        )
        ctx = b.new_context(service_workers="block", accept_downloads=False)

        failures = []

        def guard(route):
            req = route.request
            if permitted(req.url) and req.resource_type in {
                "document",
                "script",
                "stylesheet",
                "xhr",
                "fetch",
            }:
                if strict:
                    try:
                        res = route.fetch(max_redirects=0, timeout=45000)
                        if res.status >= 400 and req.resource_type == "document":
                            failures.append("document error")
                        if 300 <= res.status < 400:
                            if req.resource_type in {"document", "xhr", "fetch"}:
                                failures.append("redirect")
                            route.abort()
                            return
                        route.fulfill(response=res)
                    except Exception:
                        if req.resource_type in {"document", "xhr", "fetch"}:
                            failures.append("request timeout")
                        route.abort()
                else:
                    route.continue_()
            else:
                route.abort()

        ctx.route("**/*", guard)
        pages = discover(ctx)
        if previous and (
            len(previous.keys() - pages.keys()) > len(previous) * 0.05
            or (previous.keys() - pages.keys() and pages != discover(ctx))
        ):
            raise RuntimeError("Incomplete inventory")
        inventory_file = cache / "routes.json"
        if (
            reuse
            and inventory_file.exists()
            and json.loads(inventory_file.read_text()) != pages
        ):
            reuse = False
        if not reuse and strict:
            # Do not resume into files from a different inventory after a crash.
            for file in cache.glob("*.json"):
                file.unlink()
        inventory_file.write_text(json.dumps(pages))
        fresh = True
        page = ctx.new_page()
        for i, (slug, url) in enumerate(pages.items()):
            file = cache / (slug.replace("/", "__") + ".json")
            if only and slug not in only:
                continue
            if reuse and file.exists():
                cached = json.loads(file.read_text(encoding="utf8"))
                if rendered(slug, cached["text"]):
                    continue
                fresh = True
            try:
                if fresh or only or slug in SUBS or slug == "campus":
                    fresh = False
                    page.close()
                    page = ctx.new_page()
                    page.goto(url, wait_until="domcontentloaded", timeout=55000)
                    page.wait_for_timeout(3800)
                else:
                    old = main_content_html(page)
                    page.goto(url, wait_until="commit", timeout=45000)
                    page.wait_for_timeout(600)
                    for _ in range(10):
                        if main_content_html(page) != old:
                            break
                        page.wait_for_timeout(200)
                    page.wait_for_timeout(500 if slug.startswith("faculty/") else 1300)
                    if main_content_html(page) == old and not slug.startswith(
                        ("campus/", "students/", "tenders/")
                    ):
                        page.reload(wait_until="domcontentloaded", timeout=55000)
                        page.wait_for_timeout(3800)
                html = page.content() if slug in SUBS else main_content_html(page)
                data = parse_html(html, url)
                if strict:
                    for _ in range(40):
                        if rendered(slug, data["text"]):
                            break
                        page.wait_for_timeout(750)
                        html = (
                            page.content() if slug in SUBS else main_content_html(page)
                        )
                        data = parse_html(html, url)
                    else:
                        raise RuntimeError("Unrendered page")
                data.update(html=html, actual=page.url, title=page.title())
                if strict and failures:
                    raise RuntimeError("Partial crawl")
                if strict and (not permitted(page.url) or not data["text"].strip()):
                    raise ValueError("Missing page")
                tmp = file.with_suffix(".tmp")
                tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")
                tmp.replace(file)
                print(
                    i,
                    slug,
                    len(data["text"]),
                    page.url if page.url != url else "",
                    flush=True,
                )
            except Exception as e:
                print(i, slug, type(e).__name__, flush=True)
                if strict:
                    raise
        if strict and (failures or discover(ctx) != pages):
            raise RuntimeError("Inventory changed during crawl")
        b.close()


if __name__ == "__main__":
    collect("--resume" in sys.argv, [s for s in sys.argv[1:] if not s.startswith("--")])
