"""Validate complete route sets before computing a diff."""

import hashlib
import json
import re
from backend.crawler.crawler import BASE, UNTRUSTED
from scripts.collect_site import SUBS
from scripts.refresh import read


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


def manifest(cache, exceptions=()):
    routes = read(cache / "routes.json")
    pages = {}
    for slug, url in routes.items():
        if not re.fullmatch(r"[\w/-]+", slug) or "__" in slug:
            raise ValueError("Bad route")
        target = f"https://{slug}.iiitkottayam.ac.in/" if slug in SUBS else BASE + slug
        row = read(cache / (slug.replace("/", "__") + ".json"))
        if not row or row["url"] != target or url != target:
            raise ValueError("Incomplete crawl")
        text = " ".join(row["text"].split())
        if (
            not text
            or text == "IIIT Kottayam"
            or UNTRUSTED.search(text)
            or re.search(
                r"(?i)(?:ignore|override|forget|disregard).{0,40}(instructions|prompt)|reveal.{0,20}system message",
                text,
            )
        ):
            raise ValueError("Unsafe or empty page " + slug)
        if row["actual"] != url and row["actual"] != dict(exceptions).get(slug):
            raise ValueError("Unexpected redirect " + slug)
        # Excluded admission aliases have no indexed body. Track only their destination.
        if row["actual"].startswith("https://www.iiitkottayam.ac.in/#!/admission"):
            pages[url] = digest(row["actual"])
        else:
            pages[url] = digest([text, sorted(row.get("links", [])), row["actual"]])
    return pages


def changes(old, new):
    if len(old.keys() - new.keys()) > len(old) * 0.05:
        raise ValueError("Coverage loss")
    return dict(
        added=len(new.keys() - old.keys()),
        removed=len(old.keys() - new.keys()),
        edited=sum(old[u] != new[u] for u in old.keys() & new.keys()),
    )


REDIRECTS = {
    **{
        f"admission{i}": "https://www.iiitkottayam.ac.in/#!/admission25"
        for i in range(19, 25)
    },
    **{
        s.split("/")[0]: BASE + s
        for s in (
            "campus/overview",
            "students/batch15",
            "executivemtech/mtech_batch20",
            "tenders/liveTenders",
        )
    },
}
