import os
import json
import re
import math
import threading
import numpy as np
from typing import List

from backend.rag.chunker import DocumentChunker
from backend.rag import embeddings
from collections import Counter
from functools import lru_cache

INDEX_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
    "data",
    "vector_index.json",
)

# Domain & General Stopwords
STOPWORDS = {
    "what",
    "is",
    "are",
    "was",
    "were",
    "the",
    "a",
    "an",
    "and",
    "or",
    "for",
    "in",
    "on",
    "at",
    "to",
    "from",
    "of",
    "with",
    "by",
    "iiit",
    "kottayam",
    "college",
    "institute",
    "i",
    "u",
    "you",
    "me",
    "my",
    "we",
    "our",
    "about",
    "not",
    "no",
    "right",
    "answer",
    "giving",
    "tell",
    "can",
    "please",
    "know",
    "how",
    "much",
    "many",
    "good",
    "some",
    "any",
    "which",
    "who",
    "where",
    "when",
    "there",
    "their",
    "this",
    "that",
    "these",
    "those",
    "as",
    "it",
    "its",
    "be",
    "been",
    "being",
    "have",
    "has",
    "had",
    "do",
    "does",
    "did",
    "asked",
    "give",
}

# Domain Intent Mappings (Keyword intent -> URL keywords to boost)
INTENT_BOOSTS = {
    (
        "ctc",
        "placement",
        "placements",
        "salary",
        "package",
        "lpa",
        "placed",
        "companies",
        "recruiter",
        "recruiters",
        "internship",
    ): ["placement", "training"],
    # Branch/programme questions boost ONLY the actual B.Tech branch pages.
    # This used to be bundled with "admission" below, but "admission" as a
    # target substring also matches "PhD Admissions" / "M.Tech Admissions"
    # titles, which wrongly outranked the real B.Tech branch pages for a
    # plain "what branches does btech offer" question.
    (
        "btech",
        "b.tech",
        "branch",
        "branches",
        "specialization",
        "specializations",
        "degree",
        "degrees",
    ): ["btech"],
    # Generic admission-process questions (eligibility/cutoff/how to apply).
    (
        "admission",
        "admissions",
        "course",
        "courses",
        "programme",
        "programmes",
        "program",
        "programs",
        "eligibility",
        "cutoff",
        "josaa",
        "csab",
        "seat",
        "jee",
        "apply",
    ): ["admission", "btech"],
    # NOTE: deliberately no "home" target here - this site names EVERY
    # programme page's route "..._home" (btech_cs_home, mtech_home,
    # phd_home, etc.), so "home" as a substring boost matched 7 unrelated
    # pages instead of just the actual homepage, drowning out the one page
    # that actually covers hostels (Campus Facilities, url "#!/campus").
    (
        "hostel",
        "hostels",
        "mess",
        "curfew",
        "food",
        "room",
        "rooms",
        "warden",
        "accommodation",
        "dormitory",
    ): ["campus", "hostel"],
    # NOTE: deliberately does NOT include "btech" - the 5 individual B.Tech
    # programme pages each contain several chunks that mention "fee"/
    # "scholarship" in passing, and boosting all of them let their raw
    # keyword frequency bury the one page that actually covers hostel/mess
    # fees (Campus Facilities).
    ("fee", "fees", "tuition", "cost", "scholarship", "dues", "payment"): [
        "admission",
        "campus",
    ],
    (
        "faculty",
        "professor",
        "professors",
        "teacher",
        "teachers",
        "hod",
        "dean",
        "director",
    ): ["faculty", "dept_head", "adminstaff"],
    (
        "club",
        "clubs",
        "cultural",
        "wildbeats",
        "trendles",
        "technical",
        "fest",
        "fests",
        "activities",
        "student activities",
        "extracurricular",
        "societies",
        "society",
    ): ["culturalclub", "socialclub", "technical", "club"],
    ("ragging", "antiragging", "harassment", "grievance", "rules"): ["antiragging"],
    # Postgraduate programmes. Degree names are normalized to one token
    # ("M.Tech" -> "mtech", "Ph.D" -> "phd") by tokenize_cleaned.
    ("mtech",): ["mtech"],
    ("phd",): ["phd"],
}

# "M.Tech", "M. Tech", "M Tech" and "MTech" all mean the same degree. Without
# this, "M.Tech" became the tokens "m" + "tech", and "tech" matched every
# B.Tech page instead of the M.Tech ones.
_DEGREE_PATTERNS = [
    (re.compile(r"\bb\.?\s?tech\b"), "btech"),
    (re.compile(r"\bm\.?\s?tech\b"), "mtech"),
    (re.compile(r"\bph\.?\s?d\b"), "phd"),
]


def normalize_degrees(text: str) -> str:
    text = text.lower()
    for pattern, replacement in _DEGREE_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def tokenize_cleaned(text: str) -> List[str]:
    # Extract alphanumeric words and lowercase
    words = re.findall(r"\b[a-zA-Z0-9_]+\b", normalize_degrees(text))
    return [w for w in words if w not in STOPWORDS]


class VectorStore:
    """Immutable at serving time. Build updated snapshots in a separate process."""

    def __init__(self, index_path=INDEX_PATH, *, staged=False):
        self.index_path = index_path
        self._lock = threading.RLock()
        self.chunker = DocumentChunker()
        self.chunks = []
        self.version = "unpublished"
        self.semantic = (
            (staged or index_path == INDEX_PATH)
            and embeddings.available()
            and os.getenv("SEARCH_MODE") != "lexical"
        )
        if os.path.isfile(index_path):
            with open(index_path, encoding="utf8") as stream:
                data = json.load(stream)
            self.chunks = data["chunks"]
            self.version = data.get("version", "unknown")
        self._build()

    def _build(self):
        self.terms = [Counter(tokenize_cleaned(c["text"])) for c in self.chunks]
        self.df = Counter(t for terms in self.terms for t in terms)
        self.avg = sum(sum(t.values()) for t in self.terms) / max(1, len(self.terms))
        self.vectors = (
            embeddings.matrix([c["text"] for c in self.chunks])
            if self.semantic and self.chunks
            else None
        )
        self._rank.cache_clear()

    def save(self):
        with self._lock:
            tmp = self.index_path + ".tmp"
            with open(tmp, "w", encoding="utf8") as out:
                json.dump(
                    {"chunks": self.chunks, "version": self.version},
                    out,
                    ensure_ascii=False,
                )
            os.replace(tmp, self.index_path)

    def upsert_document(self, doc_id, title, text, source_url):
        chunks = self.chunker.chunk_document(doc_id, title, text, source_url)
        if not chunks:
            return 0
        with self._lock:
            self.chunks = [c for c in self.chunks if c["doc_id"] != doc_id] + chunks
            self._build()
            self.save()
        return len(chunks)

    def search(self, query, top_k=5):
        with self._lock:
            return [dict(c) for c in self._rank(query, top_k)]

    @lru_cache(maxsize=96)
    def _rank(self, query, top_k):
        if not self.chunks:
            return []
        terms = set(tokenize_cleaned(query))
        if not terms:
            return []
        n = len(self.chunks)
        cos = (
            self.vectors @ embeddings.net("encoder").predict([query])[0]
            if self.semantic
            else np.zeros(n)
        )
        sites = set(
            target
            for keys, targets in INTENT_BOOSTS.items()
            if terms.intersection(keys)
            for target in targets
        )
        if terms & {"mtech", "phd"} and "btech" not in terms:
            sites.discard("btech")
        scores = []
        for i, c in enumerate(self.chunks):
            tf = self.terms[i]
            norm = 1.4 * (0.25 + 0.75 * sum(tf.values()) / max(self.avg, 1))
            bm = sum(
                math.log(1 + (n - self.df[t] + 0.5) / (self.df[t] + 0.5))
                * tf[t]
                * 2.4
                / (tf[t] + norm)
                for t in terms
                if t in tf
            )
            route = c["source_url"].split("/")[-1].lower()
            boost = 2.2 if any(site in route for site in sites) else 0.0
            scores.append(
                dict(
                    **c,
                    bm25_score=round(bm, 3),
                    cosine_score=round(float(cos[i]), 4),
                    score=bm + boost + float(cos[i]) * 12,
                )
            )
        scores.sort(key=lambda x: -x["score"])
        if self.semantic:
            candidates = scores[:12]
            logits = embeddings.net("ranker").predict(
                [(query, c["text"]) for c in candidates]
            )
            for c, logit in zip(candidates, logits):
                c["rerank"] = round(float(logit), 3)
                requested = terms & {"btech", "mtech", "phd"}
                page = set(tokenize_cleaned(c["title"]))
                degree = page & {"btech", "mtech", "phd"}
                penalty = (
                    6
                    if requested and degree and not requested.intersection(degree)
                    else 0
                )
                title_match = len(page & terms) / max(1, len(terms))
                coverage = len(terms.intersection(tokenize_cleaned(c["text"]))) / max(
                    1, len(terms)
                )
                c["score"] = round(
                    float(logit)
                    + 0.09 * c["score"]
                    + 2 * coverage
                    + 2 * title_match
                    - penalty,
                    4,
                )
            scores = sorted(candidates, key=lambda c: -c["score"])
        degrees = terms & {"mtech", "btech", "phd"}
        if len(degrees) > 1:
            first = []
            for d in sorted(degrees):
                match = next((c for c in scores if d in c["source_url"].lower()), None)
                if match:
                    first.append(match)
            scores = first + [c for c in scores if c not in first]
        return scores[:top_k]

    def get_stats(self):
        return {
            "total_chunks": len(self.chunks),
            "total_documents": len({c["doc_id"] for c in self.chunks}),
            "version": self.version,
            "mode": "Hybrid + reranker" if self.semantic else "Lexical",
        }
