from collections import defaultdict
from datetime import date

from backend.crawler.crawler import BASE, DATA, ROUTES, build, placements
from backend.crawler.dynamic_pages import extract_faculty
from backend.rag import embeddings, fees
from backend.rag.clubs import GROUPS
from scripts.collect_site import CACHE
from scripts.index_site import prepare_site, raw
from scripts.refresh import read, save
from scripts.snapshot import changes, digest, manifest, REDIRECTS


def baseline(folder=None):
    return (folder or DATA, folder or CACHE.parent)


def stage(work, previous=None):
    core, local = baseline(previous)
    site = work / "site"
    pages = manifest(site, REDIRECTS)
    old = read(local / "pages.json") or manifest(local / "site", REDIRECTS)
    delta = changes(old, pages)
    save(work / "pages.json", pages)
    prepare_site(site, work)
    library = read(work / "library.json")
    issues = read(work / "manifest.json")["issues"]
    prior = read(local / "library.json")
    if len(library) < 0.95 * len(prior) or any(
        BASE + s in prior or BASE + s not in old for s in issues
    ):
        raise ValueError("Incomplete catalogue")
    if not all(fees.tables(library[BASE + "admission"]["text"])):
        raise ValueError("Review regular and DASA fee tables")
    for group in GROUPS:
        text = " ".join(library[BASE + group.page]["text"].split())
        if any(" ".join(line.split()) not in text for line in group.excerpts):
            raise ValueError("Review club evidence " + group.page)
    directory = read(work / "directory.json")
    before = read(local / "directory.json")
    for key in ("people", "halls"):
        if len(directory[key]) < len(before[key]) * 0.95:
            raise ValueError("Directory loss")
    if sum(len(h["staff"]) for h in directory["halls"]) < sum(
        len(h["staff"]) for h in before["halls"]
    ):
        raise ValueError("Warden loss")
    for label in ("BCA", "MCA", "AI & Data Science"):
        if label.lower() not in raw("imtech", site)["text"].lower():
            raise ValueError("Review integrated programme")
    degrees = read(work / "programmes.json")
    for k, fields in read(local / "programmes.json").items():
        if any(v and not degrees[k].get(f) for f, v in fields.items()):
            raise ValueError("Incomplete programme")
    records = extract_faculty(raw("faculty", site)["html"])
    table = placements(raw("placement", site)["text"])
    last = read(core / "structured.json")
    if not last["placements"].keys() <= table.keys() or len(records) < 0.95 * len(
        last["faculty"]
    ):
        raise ValueError("Incomplete records")
    chunks = read(core / "vector_index.json")["chunks"]
    reuse = defaultdict(list)
    for c in chunks:
        url = c["source_url"]
        if old.get(url) == pages.get(url):
            reuse[url].append(c)
    texts = {s: raw(s, site)["text"] for s in ROUTES}
    build(texts, records, table, date.today().isoformat(), work, reuse)
    new = read(work / "vector_index.json")["chunks"]
    if len(new) < 0.95 * len(chunks):
        raise ValueError("Chunk loss")
    a, b = [[c["text"] for c in rows] for rows in (chunks, new)]
    known = set(a)
    embeddings.matrix(b, previous=a)
    delta.update(
        chunks_added=len({digest(c) for c in new} - {digest(c) for c in chunks}),
        chunks_removed=len({digest(c) for c in chunks} - {digest(c) for c in new}),
    )
    return delta, sum(t in known for t in b)
