"""Read public institute SPA views into a local, untracked staging area."""

import json, re, sys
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


def collect(reuse=False, only=()):
    CACHE.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        ctx = b.new_context(service_workers="block", accept_downloads=False)

        def guard(route):
            req = route.request
            if (
                allowed(req.url)
                or any(
                    req.url.startswith(f"https://{s}.iiitkottayam.ac.in/") for s in SUBS
                )
            ) and req.resource_type in {
                "document",
                "script",
                "stylesheet",
                "xhr",
                "fetch",
            }:
                route.continue_()
            else:
                route.abort()

        ctx.route("**/*", guard)
        routes = inventory(
            ctx.request.get(BASE.split("#")[0] + "scripts/app.js").text(),
            ctx.request.get(BASE.split("#")[0]).text(),
        )
        pages = {name: f"https://{name}.iiitkottayam.ac.in/" for name in SUBS}
        pages.update({r: BASE + r for r in routes})
        (CACHE / "routes.json").write_text(json.dumps(pages))
        page = ctx.new_page()
        for i, (slug, url) in enumerate(pages.items()):
            file = CACHE / (slug.replace("/", "__") + ".json")
            if only and slug not in only:
                continue
            if reuse and file.exists():
                continue
            try:
                if only or slug in SUBS or slug == "campus":
                    page.close()
                    page = ctx.new_page()
                    page.goto(url, wait_until="domcontentloaded", timeout=20000)
                    page.wait_for_timeout(3800)
                else:
                    old = main_content_html(page)
                    page.goto(url, wait_until="commit", timeout=15000)
                    page.wait_for_timeout(600)
                    for _ in range(10):
                        if main_content_html(page) != old:
                            break
                        page.wait_for_timeout(200)
                    page.wait_for_timeout(500 if slug.startswith("faculty/") else 1300)
                    if main_content_html(page) == old and not slug.startswith(
                        ("campus/", "students/", "tenders/")
                    ):
                        page.reload(wait_until="domcontentloaded", timeout=20000)
                        page.wait_for_timeout(3800)
                html = page.content() if slug in SUBS else main_content_html(page)
                data = parse_html(html, url)
                data.update(html=html, actual=page.url, title=page.title())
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
        b.close()


if __name__ == "__main__":
    collect("--resume" in sys.argv, [s for s in sys.argv[1:] if not s.startswith("--")])
