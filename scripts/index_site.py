"""Build a local-only catalogue and keep published directory data separate from model context."""

import json, re, hashlib
from datetime import datetime, timezone
from backend.rag.library import PATH
from backend.rag.directory import LOCAL, prepare, supplement
from backend.rag.programmes import extract, LABELS
from backend.crawler.crawler import clean, BASE, UNTRUSTED, ROUTES
from scripts.collect_site import CACHE


def raw(n, cache=CACHE):
    return json.loads(
        (cache / (n.replace("/", "__") + ".json")).read_text(encoding="utf8")
    )


def title(slug, record):
    labels = {
        "magazine": "Annual magazine",
        "nationalScholarship": "National scholarship",
        "fdp_webinar": "Faculty development links",
        "iem": "Independent external monitors",
        "campus/hostel": "Hostels and campus facilities",
    }
    if slug in labels:
        return labels[slug]
    if slug in LABELS:
        return LABELS[slug]
    if slug.startswith("faculty/"):
        return record["text"].splitlines()[0][:80] + " profile"
    if slug in ROUTES:
        return ROUTES[slug]
    return re.sub(
        r"([a-z])([A-Z])", r"\1 \2", slug.replace("_", " ").replace("/", " ")
    ).title()


def prepare_site(cache=CACHE, destination=PATH.parent):
    def raw_page(slug):
        return raw(slug, cache)

    routes = raw_page("routes")
    out = {}
    issues = {}
    directory = prepare(raw_page("faculty"), raw_page("campus"))
    degrees = extract({k: raw_page(k) for k in LABELS})
    seen = {}
    for slug in sorted(routes, key=lambda s: s != "campus/hostel"):
        url = routes[slug]
        try:
            d = raw_page(slug)
        except FileNotFoundError:
            issues[slug] = "Could not load"
            continue
        if (
            url
            != (
                f"https://{slug}.iiitkottayam.ac.in/" if slug in LABELS else BASE + slug
            )
            or d["url"] != url
        ):
            raise ValueError("Unverified source " + slug)
        body = d["text"]
        if body.startswith("Administration\nHead of Department\nFaculty\nTechnical"):
            issues[slug] = "Navigation only, no page content"
            continue
        if not body.strip() or UNTRUSTED.search(body):
            issues[slug] = "Empty or unrendered page"
            continue
        if not (
            d["actual"].startswith(BASE)
            or slug in LABELS
            or d["actual"].startswith("https://www.iiitkottayam.ac.in/#!/")
        ):
            issues[slug] = "Off-site redirect"
            continue
        if d["actual"] != url and not d["actual"].startswith(url + "/"):
            issues[slug] = "Redirect to " + d["actual"]
            continue
        if slug.startswith("faculty/"):
            supplement(directory["people"], d, url)
        identity = " ".join(body.split())
        if identity in seen:
            issues[slug] = "Same content as " + seen[identity]
            continue
        seen[identity] = slug
        if slug in {"nationalScholarship", "magazine"}:
            body += "\n" + "\n".join(sorted(d["links"]))
        if slug == "fdp_webinar" and 'href="#!fdp"' in d["html"]:
            body += "\n" + BASE + "fdp"
        if slug == "faculty":
            body = "\n".join(
                " ".join([x["name"], x["designation"], x["areas"]])
                for x in directory["people"]
            )
        if slug == "placement":
            body = body.split("No.of Offers-")[0] + " ".join(body.splitlines()[5:6])
        body = clean(re.sub(r"\b(\d\d)-(\d\d)-(20\d\d)\b", r"\1/\2/\3", body))
        body = re.sub(r"(?:\[contact omitted\]\s*)+", "\n", body)
        out[url] = dict(slug=slug, title=title(slug, d), text=body)
    if len(out) < len(routes) * 0.85:
        raise RuntimeError("Incomplete collection")
    version = hashlib.sha256(
        json.dumps([out, directory, degrees], sort_keys=True).encode()
    ).hexdigest()[:16]
    manifest = dict(
        version=version,
        collected=datetime.now(timezone.utc).isoformat(),
        issues=issues,
        discovered=len(routes),
        indexed=len(out),
    )
    for f, obj in [
        (PATH, out),
        (LOCAL, directory),
        (LOCAL.with_name("programmes.json"), degrees),
        (LOCAL.with_name("manifest.json"), manifest),
    ]:
        f = destination / f.name
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf8")
        tmp.replace(f)
    print(version, len(routes), len(out), len(issues))


if __name__ == "__main__":
    prepare_site()
