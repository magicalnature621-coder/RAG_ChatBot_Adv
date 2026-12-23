from backend.tracing import retrieved
from backend.rag import clubs, fees, directory, programmes, library, groq
import re
from typing import Optional
from backend.rag.vector_store import VectorStore, tokenize_cleaned, normalize_degrees
from backend.rag.llm import LLMProvider
from backend.rag.normalize import normalize, protected_names
from backend.rag.structured import (
    load_structured,
    PLACEMENT_URL,
)
from backend.crawler.crawler import BASE, UNTRUSTED

# Pure small-talk gets answered directly, with NO document retrieval at all.
# Anchored to the whole (trimmed) message so it never fires on a real question
# that merely starts with "hi" (e.g. "hi, what are the hostel fees?").
_GREETING_RE = re.compile(
    r"^\s*(hi+|hey+|hello+|yo|sup|hola|greetings|good\s*(morning|afternoon|evening|night))\s*[!.?]*\s*$",
    re.IGNORECASE,
)
_THANKS_RE = re.compile(
    r"^\s*(thanks?|thank\s*you|thx|ty|appreciate\s*it)\s*[!.?]*\s*$", re.IGNORECASE
)
_BYE_RE = re.compile(
    r"^\s*(bye|goodbye|see\s*you|see\s*ya|cya|take\s*care)\s*[!.?]*\s*$", re.IGNORECASE
)
_HOWAREYOU_RE = re.compile(r"^\s*how\s*(are|r)\s*(you|u)\s*[?.!]*\s*$", re.IGNORECASE)

_GREETING_REPLY = (
    "Hi there! I'm CampusBot, your assistant for IIIT Kottayam. "
    "Ask me about admissions, courses, placements, hostels, clubs, or anything else about the college!"
)
_THANKS_REPLY = "You're welcome! Let me know if there's anything else you'd like to know about IIIT Kottayam."
_BYE_REPLY = "Take care! Come back anytime you have a question about IIIT Kottayam."
_HOWAREYOU_REPLY = (
    "I'm doing well, thanks for asking! How can I help you with IIIT Kottayam today?"
)


def _chitchat_reply(user_question: str) -> Optional[str]:
    text = user_question.strip()
    if _GREETING_RE.match(text):
        return _GREETING_REPLY
    if _THANKS_RE.match(text):
        return _THANKS_REPLY
    if _BYE_RE.match(text):
        return _BYE_REPLY
    if _HOWAREYOU_RE.match(text):
        return _HOWAREYOU_REPLY
    return None


REFUSAL = "I couldn't verify that in the indexed IIIT Kottayam material. Try naming a programme or academic year, or check the institute website."


def packet(answer=REFUSAL, sources=None, provider="local", tokens=0):
    return dict(
        answer=answer,
        sources=sources or [],
        provider=provider,
        tokens=tokens,
        refused=answer == REFUSAL,
    )


def fact(title, url, text):
    retrieved("indexed fact")
    return packet(text, [dict(title=title, url=url, snippet=text)], "local")


def resolve(question, history):
    query = normalize_degrees(question)
    query = re.sub(
        r"internet speed|how fast is (?:the )?(?:campus )?internet",
        "internet bandwidth",
        query,
    )
    query = re.sub(r"research programmes?|doctoral programmes?", "phd research", query)
    if not history:
        return query
    follow = re.search(
        r"^(what about|how about|and |then |also |for |what was (?:it|the average))|\b(it|its|those|their|that year|that course|same course|them|there)\b|^20\d\d",
        query,
    )
    if not follow:
        return query
    prior = [
        normalize_degrees(x["content"]) for x in history[-8:] if x["role"] == "user"
    ]
    for previous in reversed(prior):
        if re.search(
            r"\b(placements?|salary|package|ctc|offers|lpa|placed)\b", previous
        ):
            if re.search(r"\b(fees?|cost|hostels?|faculty|admission)\b", query):
                break
            if not re.search(r"20\d\d", query):
                match = re.search(r"20\d\d(?:-\d\d)?", previous)
                if match:
                    query += " " + match.group()
            return query + " placements"
        topics = re.findall(
            r"\b(?:btech|mtech|phd|hostel|tuition|faculty|mess|cse|cyber|campus|admission)\b",
            previous,
        )
        if topics:
            if re.search(r"\b(?:btech|mtech|phd)\b", query):
                topics = [t for t in topics if t not in ("btech", "mtech", "phd")]
            return query + " " + " ".join(topics)
    return query


class RAGPipeline:
    def __init__(self, vector_store=None, *, snapshot=None):
        import json

        def load(name):
            return json.loads((snapshot / (name + ".json")).read_text(encoding="utf8"))

        if snapshot:
            vector_store = VectorStore(str(snapshot / "vector_index.json"), staged=True)
        self.programme_data = load("programmes") if snapshot else None
        self.vector_store = vector_store or VectorStore()
        self.data = load("structured") if snapshot else load_structured()
        self.directory = load("directory") if snapshot else directory.load(self.data)
        self.library = library.Library(load("library") if snapshot else None)
        self.protected_names = protected_names(self.directory, self.library.docs)
        if (
            not self.vector_store.chunks
            or self.data.get("version") != self.vector_store.version
        ):
            raise RuntimeError("Knowledge files incomplete or version mismatch")
        self.llm = LLMProvider()
        self.admission = " ".join(
            c["text"]
            for c in self.vector_store.chunks
            if c["source_url"] == BASE + "admission"
        )

    def stats(self):
        return {
            **self.vector_store.get_stats(),
            "asof": self.data["asof"],
            "provider": self.llm.get_active_provider(),
            "faculty": len(self.directory["people"]),
            "catalogue": len(self.library.docs),
            "years": sorted(self.data["placements"]),
        }

    def placement(self, q):
        table = self.data["placements"]
        if re.search(
            r"\b(median|minimum|lowest|percentage|rate|company|companies|recruiters?|international|domestic|cse|ece|mtech|branch|internships?|off[- ]campus|predict|forecast|amazon|google|microsoft|mba|bba|medical|mbbs|bca|computer science|cyber|electronic|electronics|ai|aiml)\b",
            q,
        ):
            return packet()
        years = []
        for year, end in re.findall(r"\b(20\d\d)(?:\s*[-–/]\s*((?:20)?\d\d))?\b", q):
            candidates = [
                x
                for x in table
                if (
                    x == year + "-" + end[-2:]
                    if end
                    else x == str(int(year) - 1) + "-" + year[-2:]
                )
            ]
            if not candidates and not end:
                candidates = [x for x in table if x.startswith(year)]
            if not candidates:
                return packet()
            years.extend(candidates)
        if not years:
            years = (
                sorted(table)
                if re.search(r"trend|compare|years|history|all batches", q)
                else [max(table)]
            )
        lines = []
        for y in sorted(set(years), reverse=True):
            v = table[y]
            lines.append(
                f"{y} · Highest CTC {v['highest']} LPA · Average CTC {v['average']} LPA · {v['placed']} students placed · {v['offers']} offers"
            )
        return fact("Placement statistics", PLACEMENT_URL, "\n\n".join(lines))

    def fees(self, q):
        page = self.library.docs.get(BASE + "admission", {}).get("text", self.admission)
        text = fees.answer(q, page)
        if not text:
            return packet()
        result = fact("B.Tech admissions and fees", BASE + "admission", text)
        start = fees.REGULAR.search(page)
        if start:
            result["sources"][0]["snippet"] = (
                page[start.start() :].split("JoSAA/CSAB/DASA")[0].strip()
            )
        return result

    def query(self, user_question, history=None):
        hello = _chitchat_reply(user_question)
        if hello:
            retrieved("small talk")
            return packet(hello, provider="chitchat")
        # Keep the chat transcript unchanged. Every downstream route sees the
        # same spelling, including when a short follow-up inherits a topic.
        user_question = normalize(user_question, self.protected_names)
        if history:
            history = [
                dict(m, content=normalize(m["content"], self.protected_names))
                if m["role"] == "user"
                else m
                for m in history[-8:]
            ]
        q = resolve(user_question, history)
        retrieved("routing", q)
        if UNTRUSTED.search(q) or re.search(
            r"\b(?:password|api key|private key|predict|forecast|personal (?:data|details|contact|information|number|phone|email|address)|otp)\b",
            q,
        ):
            return packet()
        # Short fee questions otherwise become arbitrary catalogue snippets.
        if fees.SHORT.fullmatch(q):
            for message in reversed(history or []):
                if message["role"] != "user":
                    continue
                previous = normalize_degrees(message["content"])
                if fees.SHORT.fullmatch(previous):
                    continue
                if programmes.keys(previous):
                    programme = programmes.answer(
                        "what about fees", [message], self.programme_data
                    )
                    return packet(*programme) if programme else packet()
                if "btech" in previous:
                    q += " " + " ".join(re.findall(r"20\d\d", previous))
                break
            return self.fees(q)
        if (
            re.search(r"\b(?:btech|ciwg|dasa)\b", q)
            and re.search(r"\b(?:fees?|tuition|costs?|charges?)\b", q)
            and not re.search(
                r"mtech|phd|application|registration|exam|cutoff|placement|clubs?", q
            )
            and not library.phrases(user_question)
        ):
            return self.fees(q)
        if not self.library.targeted(user_question):
            groups = clubs.answer(user_question, history)
            if groups:
                return packet(*groups)
            if clubs.unverified_listing(user_question):
                retrieved("unverified club listing", user_question, [])
                return packet()
        key = groq.key()

        def compose(local, candidates=None):
            return self.llm.generate(key, q, local, candidates)

        if (
            not library.phrases(user_question)
            and programmes.keys(user_question)
            and not re.search(r"\b(?:from|on) the .+ page\b", q)
        ):
            programme = programmes.answer(user_question, history, self.programme_data)
            if programme:
                return compose(packet(*programme))
        if self.library.targeted(user_question) and not UNTRUSTED.search(user_question):
            quote = self.library.lookup(user_question)
            if quote:
                # Rewriting exact quotations changes neighbouring words. Link indexes
                # need their original labels and URLs, which generation cannot return.
                hit = quote[1][0]
                if hit.get("matched") or (
                    hit.get("title_match")
                    and "https://" in hit["snippet"]
                    and len(self.library.docs[hit["url"]]["text"].split()) <= 35
                ):
                    return packet(*quote)
                return compose(packet(*quote))
            if library.phrases(user_question):
                return packet()
        if history and not programmes.keys(user_question):
            programme = programmes.answer(user_question, history, self.programme_data)
            if programme:
                return compose(packet(*programme))
        entry = directory.directory(user_question.lower(), self.directory, history)
        if entry:
            return packet(*entry)
        if re.search(r"\b(faculty|professors?|lecturers?|wardens?|teachers?)\b", q):
            return packet()
        if re.search(
            r"\b(placements?|package|ctc|lpa|salary|placed|offers|salaries)\b", q
        ):
            return self.placement(q)
        if re.search(
            r"\b(fees?|tuition|costs?|charges?|mess advance|how much)\b", q
        ) and re.search(r"btech|hostel|tuition|mess|accommodation|housing|dorm", q):
            return self.fees(q)
        if re.search(r"\b(scholarships?|financial aid)\b", q) and "phd" not in q:
            return packet()
        if re.search(r"\b(cutoff|cut-off|ranks?|seats?|deadlines?)\b", q):
            return packet()
        words = set(re.findall(r"\w+", q))
        if words & {
            "course",
            "courses",
            "program",
            "programs",
            "programme",
            "programmes",
            "degree",
            "degrees",
        } and words <= set(
            "what which all list the are does iiit iiitk kottayam you offer offered course courses programme programmes degree degrees program programs available in of at this our college institute campus".split()
        ):
            return packet(
                "Are you looking for B.Tech branches, M.Tech for working professionals, or PhD research areas?"
            )
        for route, pattern, prefix in [
            (
                "home",
                r"^(what is|tell me about|describe|where is) (iiitk|iiit kottayam)\??$|\b(?:established|founded)\b",
                "IIIT Kottayam Welcomes You",
            ),
            ("campus", r"\b(bank|atm)\b", "Bank/ATM"),
            (
                "campus",
                r"\b(hostels?|campus)\b.*\b(safe|safety|security)\b",
                "Security The retired",
            ),
        ]:
            if re.search(pattern, q):
                source = next(
                    (
                        x
                        for x in self.vector_store.chunks
                        if x["source_url"] == BASE + route
                        and x["text"].startswith(prefix)
                    ),
                    None,
                )
                if source:
                    return compose(
                        fact(source["title"], source["source_url"], source["text"])
                    )
        if (
            "btech" in q
            and re.search(
                r"program|branch|speciali[sz]ation|courses?|degrees?|streams?|admission|eligible|entrance|apply|join",
                q,
            )
            and not re.search(
                r"cutoff|rank|date|deadline|fees?|scholarship|mtech|phd|seats?|syllabus|20\d\d|duration",
                q,
            )
        ):
            section = re.search(
                r"B\.Tech/B\.Tech-MS \(1\).*?JoSAA/CSAB", self.admission, re.I
            )
            if section:
                return fact(
                    "B.Tech admissions",
                    BASE + "admission",
                    section[0].replace(" (", "\n("),
                )
        if re.search(r"\b(phd|mtech)\b", q) and re.search(
            r"fee|cost|price|charges?|payment", q
        ):
            return packet()
        if re.search(r"anti[- ]?ragging", q) and re.search(
            r"document|form|regulation", q
        ):
            return fact(
                "Anti-ragging policy",
                BASE + "antiragging",
                "\n".join(
                    c["text"]
                    for c in self.vector_store.chunks
                    if c["source_url"] == BASE + "antiragging"
                ),
            )
        hits = self.vector_store.search(q)
        evidence = []
        terms = set(tokenize_cleaned(q)) - {
            "iiitk",
            "available",
            "provide",
            "offered",
            "offer",
            "campus",
            "students",
            "student",
            "show",
            "explain",
            "list",
            "details",
        }
        if not terms:
            retrieved("no search terms", q, [])
            return packet()
        for hit in hits:
            body = hit["text"]
            support = terms.intersection(tokenize_cleaned(body))
            degree = terms & {"btech", "mtech", "phd"}
            page_degree = {"btech", "mtech", "phd"}.intersection(
                tokenize_cleaned(hit["title"])
            )
            if degree and page_degree and not degree.intersection(page_degree):
                continue
            if not set(re.findall(r"\b20\d\d\b", q)) <= set(
                re.findall(r"\b20\d\d\b", body)
            ):
                continue
            if self.vector_store.semantic:
                if hit["rerank"] < -3.8 or (not support and hit["cosine_score"] < 0.5):
                    continue
            elif len(support) / len(terms) < 0.5:
                continue
            if re.search(
                r"\b(?:date|deadline|cutoff|rank|fees?|price|cost|scholarship|eligibility|stipend|median)\b",
                q,
            ) and not all(
                w in body.lower()
                for w in re.findall(
                    r"\b(?:deadline|cutoff|rank|fee|price|cost|scholarship|eligibility|stipend|median)",
                    q,
                )
            ):
                continue
            sentences = re.split(r"(?<=[.?!])\s+(?=[A-Z])", body)
            best = max(
                range(len(sentences)),
                key=lambda i: sum(
                    1 / (1 + self.vector_store.df[w]) ** 0.5
                    for w in sorted(terms.intersection(tokenize_cleaned(sentences[i])))
                ),
            )
            snippet = " ".join(sentences[best : best + 3])
            if len(snippet) > 670:
                snippet = snippet[:670].rsplit(" ", 1)[0] + "…"
            evidence.append(dict(hit, text=snippet))
        if (
            not evidence
            and len(terms) >= 2
            and not re.search(
                r"fee|curfew|rank|stipend|cost|forecast|deadline|weather|personal|password|salary|price",
                q,
            )
        ):
            extra = self.library.lookup(q)
            if extra and extra[1][0]["coverage"] >= 0.85:
                return compose(packet(*extra))
        retrieved(
            "hybrid search" if self.vector_store.semantic else "lexical search", q, hits
        )
        if key:
            selected, provider, tokens = evidence[:4], "local", 0
        else:
            selected, provider, tokens = self.llm.select(q, evidence[:4])
        if not selected:
            return packet(provider=provider, tokens=tokens)
        sources = [
            dict(
                title=x["title"],
                url=x["source_url"],
                snippet=x["text"],
                chunk_id=x["chunk_id"],
            )
            for x in selected
        ]
        if key:
            local = packet(sources[0]["snippet"] + " [1]", sources[:1])
            return compose(local, sources)
        return packet(
            "\n\n".join(f"{c['snippet']} [{i}]" for i, c in enumerate(sources, 1)),
            sources,
            provider,
            tokens,
        )
