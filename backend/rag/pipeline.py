import re
from typing import Optional
from backend.rag.vector_store import VectorStore, tokenize_cleaned, normalize_degrees
from backend.rag.llm import LLMProvider
from backend.rag.structured import (
    load_structured,
    FACULTY_URL,
    PLACEMENT_URL,
    match_faculty,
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
    def __init__(self, vector_store=None):
        self.vector_store = vector_store or VectorStore()
        self.data = load_structured()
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
            "faculty": len(self.data["faculty"]),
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

    def faculty(self, q):
        former = bool(re.search(r"former|previous|retired", q))
        label = (
            "Former faculty" if former else "Directory entries excluding former staff"
        )
        records = [x for x in self.data["faculty"] if x["former"] == former]
        if re.search(r"email|phone|contact|address|salary|age|home|mobile|personal", q):
            return packet()
        if re.search(r"\b(how many|count|total)\b", q) and not re.search(
            r"department|cse|ece|professors|adjunct|lab", q
        ):
            return fact(
                "Faculty directory",
                FACULTY_URL,
                f"{label} · {len(records)}. This counts directory entries, including different teaching roles.",
            )
        matches = match_faculty(
            records,
            re.sub(
                r"\b(former|current|show|directory|name|names|members|list|all|find|works|working|researches)\b",
                "",
                q,
            ),
        )
        if "machine learning" in q:
            matches = [r for r in matches if "machine learning" in r["areas"].lower()]
        if not matches and not re.fullmatch(
            r"(?:list |show |all |current |former |the |give |me |faculty| members| directory| names|[? ])+",
            q,
        ):
            return packet()
        rows = matches or records
        return fact(
            "Faculty directory",
            FACULTY_URL,
            f"{label} · Showing {min(len(rows), 12)} of {len(rows)}\n\n"
            + "\n\n".join(
                x["name"]
                + " — "
                + x["designation"]
                + (" · " + x["areas"][:150] if matches and x["areas"] else "")
                for x in rows[:12]
            )
            + "\n\nOpen the directory for the full list.",
        )

    def fees(self, q):
        if re.search(
            r"mtech|phd|dasa|ciwg|refund|scholarship|waiver|total|combined|international|late |reduction|deadline|due date",
            q,
        ):
            return packet()
        match = re.search(
            r"Fee Structure for the B\.Tech program \(Admission (\d{4})\)",
            self.admission,
            re.I,
        )
        if not match or any(y != match[1] for y in re.findall(r"20\d\d", q)):
            return packet()
        source = self.admission[match.end() :].split("DASA")[0]
        rows = []
        for key, title in [
            ("Tuition Fee", "Tuition"),
            ("Hostel/facility maintenance fee", "Hostel and facility maintenance"),
            ("Mess Advance", "Mess advance"),
        ]:
            row = re.search(re.escape(key) + r"((?:\s*\|\s*[\d,]+/-){8})", source, re.I)
            if not row:
                return packet()
            amounts = re.findall(r"([\d,]+)/-", row[1])
            if amounts[::2] != amounts[1::2]:
                return packet()
            rows.append(title + " · " + " / ".join("₹" + v for v in amounts[::2]))
        return fact(
            "Admission fee table",
            BASE + "admission",
            f"B.Tech admission {match[1]} · Amount per semester in years 1 / 2 / 3 / 4\n\n"
            + "\n\n".join(rows)
            + "\n\nThese are selected charges. Check the full table for one-time fees and other costs.",
        )

    def query(self, user_question, history=None):
        hello = _chitchat_reply(user_question)
        if hello:
            return packet(hello, provider="chitchat")
        q = resolve(user_question.strip(), history)
        if UNTRUSTED.search(q) or re.search(
            r"\b(?:password|api key|private key|predict|forecast|personal|otp)\b", q
        ):
            return packet()
        if re.search(
            r"\b(mba|bca|bba|mbbs|bcom|civil engineering|mechanical engineering)\b", q
        ):
            return packet()
        if re.search(r"\b(hod|director|head of (the )?department)\b", q):
            if re.search(r"salary|email|phone|contact|former|age|previous|20\d\d", q):
                return packet()
            directors = "director" in q
            people = [
                r
                for r in self.data["faculty"]
                if not r["former"]
                and r["designation"]
                .lower()
                .startswith("director," if directors else "hod")
            ]
            if not directors:
                for pattern, alias in [
                    ("cyber", "cyber"),
                    ("electronics|ece", "electronics"),
                    ("cse|computer science", "computer science"),
                    ("humanities", "humanities"),
                ]:
                    if re.search(pattern, q):
                        people = [
                            r for r in people if alias in r["designation"].lower()
                        ]
                        break
            if not people:
                return packet()
            return fact(
                "Faculty directory",
                FACULTY_URL,
                "\n\n".join(r["name"] + " — " + r["designation"] for r in people),
            )
        if re.search(r"\b(faculty|professors?|prof|lecturers?|teachers?)\b", q):
            return self.faculty(q)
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
        if re.fullmatch(
            r"(?:what |which |all |list |the |are |does |iiit |kottayam |you |offer |offered|courses?|programmes?|degrees?|programs?|available|[ ?])+",
            q,
        ) and re.search("courses|program|degrees", q):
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
                    return fact(source["title"], source["source_url"], source["text"])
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
        return packet(
            "\n\n".join(f"{c['snippet']} [{i}]" for i, c in enumerate(sources, 1)),
            sources,
            provider,
            tokens,
        )
