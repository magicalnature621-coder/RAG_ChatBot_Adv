"""Passage lookup across the locally collected site, including faculty profile pages."""

from collections import Counter, defaultdict
import json, math, re
from backend.tracing import retrieved
from backend.crawler.crawler import DATA


PATH = DATA.parent / ".runtime" / "library.json"
STOP = set(
    "the that this and with for from about which give does what who how say why where are was can here click information there their page show find into has his she her have its you under listed mention mentions related details view website section tell describe list were when more look specific following iiit kottayam".split()
)


def tokens(s):
    return [
        w for w in re.findall(r"[a-z0-9]+", s.lower()) if len(w) > 1 and w not in STOP
    ]


def normtext(s):
    return " ".join(re.findall(r"\w+", s.lower()))


def phrases(s):
    return [
        normtext(x) for x in re.findall(r'["“]([^"”]{2,150})["”]', s) if normtext(x)
    ]


def quote_context(text, phrase):
    """Include surrounding words from up to three distinct occurrences."""
    pattern = r"(?<!\w)" + r"\W+".join(map(re.escape, phrase.split())) + r"(?!\w)"
    spans = []
    for match in re.finditer(pattern, text, re.I):
        start = max(
            match.start() - 200, text.rfind(" ", 0, max(0, match.start() - 170)), 0
        )
        end = text.find(" ", match.end() + 170)
        end = min(match.end() + 200, len(text) if end == -1 else end)
        if spans and start <= spans[-1][1] and end - spans[-1][0] <= 650:
            spans[-1] = (spans[-1][0], end)
        else:
            spans.append((start, end))
    prefix = ""
    if len(spans) > 3:
        prefix = "This phrase occurs throughout the page. Here are three excerpts. Add a name or a longer quote to narrow the results.\n\n"
        spans = [spans[0], spans[len(spans) // 2], spans[-1]]
    return prefix + "\n\n…\n\n".join(text[a:b].strip() for a, b in spans)


def notice_date(question, text):
    """Preserve the field name when the only date belongs to a tender deadline."""
    if re.search("extend|extension|column|header", question, re.I):
        return None
    if not re.search(r"\b(?:date|when|deadline)\b", question, re.I):
        return None
    rows = [
        [cell.strip() for cell in line.split("|")]
        for line in text.splitlines()
        if "|" in line
    ]
    if len(rows) != 2 or len(rows[1]) < 2:
        return None
    header, record = rows
    if [x.casefold() for x in header[:2]] != ["title", "last date"]:
        return None
    if not re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", record[1]) or any(
        re.search(r"\d{1,2}/\d{1,2}/\d{4}", c) for c in record[2:]
    ):
        return None
    return f"{record[0]} — Last date for submissions {record[1]}."


def short_answer(q, text):
    """Preserve row boundaries and prefer the most relevant item on compact link pages."""
    lines = list(
        dict.fromkeys(
            l.strip()
            for l in text.splitlines()
            if l.strip() and l.strip() not in {"arrow_back", "file_download"}
        )
    )
    if not lines:
        return text
    subject = re.split(r"\bpage\b", q.lower(), maxsplit=1)[-1]
    terms = set(tokens(subject))
    if "guardians" in terms:
        terms.add("parent")
    if "students" in terms:
        terms.add("student")
    labels = [line for line in lines if "https://" not in line]
    if not labels:
        return "\n".join(lines)
    if any("/gallery/" in line for line in lines):
        projects = [
            line.split("?")[0].rsplit("/", 1)[-1].replace("-", " ")
            for line in lines
            if "/gallery/" in line
        ]
        scores = [len(terms.intersection(tokens(label))) for label in projects]
        if max(scores) > 0:
            return "\n".join(
                label for label, n in zip(projects, scores) if n == max(scores)
            )
        return "\n".join(projects)
    if " | " in text:
        return "\n".join(lines)
    if re.search(
        r"\b(website|url|link|links|portal|domain|download|file|pdf|route|apply|where|government)\b",
        subject,
    ):
        urls = [line for line in lines if "https://" in line]
        if "pdf" in terms or "file" in terms:
            pdfs = [line for line in urls if ".pdf" in line.lower()]
            if pdfs:
                return "\n".join(pdfs)
        return "\n".join(lines)
    people = [l for l in labels if re.match(r"^(?:Dr|Prof|Mrs?|Ms)\. ", l)]
    if people:
        if "first" in terms:
            return people[0]
        if "second" in terms and len(people) >= 2:
            return people[1]
        if "who" in subject:
            return "\n".join(people)
    scores = [len(terms.intersection(tokens(label))) for label in labels]
    if max(scores) > 0:
        return "\n".join(l for l, n in zip(labels, scores) if n == max(scores))
    if len(labels) == 1:
        return labels[0]
    return "\n".join(lines)


def passages(text):
    words = text.split()
    for i in range(0, len(words), 48):
        yield " ".join(words[i : i + 82])
        if i + 82 >= len(words):
            break


class Library:
    def __init__(self, docs=None):
        self.docs = (
            docs
            if docs is not None
            else json.loads(PATH.read_text(encoding="utf8"))
            if PATH.exists()
            else {}
        )
        self.items = []
        self.post = defaultdict(list)
        self.labels = {}
        for url, doc in self.docs.items():
            label = doc["title"]
            self.labels[url] = normtext(label)
            for passage in passages(doc["text"]):
                i = len(self.items)
                self.items.append((url, passage, normtext(passage)))
                counts = Counter(tokens(passage))
                for w, c in counts.items():
                    self.post[w].append((i, 1 + math.log(c) * 0.25))
        self.idf = {
            w: math.log(1 + len(self.items) / len(v)) for w, v in self.post.items()
        }

    def search(self, q, limit=5):
        terms = set(tokens(q))
        quotes = phrases(q)
        norm = " " + normtext(q) + " "
        scores = defaultdict(float)
        if quotes and tokens(quotes[0]):
            # Exact phrases must contain even their rarest searchable term.
            anchor = min(tokens(quotes[0]), key=lambda t: len(self.post.get(t, ())))
            for i, _ in self.post.get(anchor, []):
                if all(" " + x + " " in " " + self.items[i][2] + " " for x in quotes):
                    scores[i] = 0.0
        for w in sorted(terms) if not quotes else ():
            for i, tf in self.post.get(w, []):
                scores[i] += self.idf[w] * tf
        if not scores:
            return []
        titles = {
            url
            for url, label in self.labels.items()
            if len(label) >= 3 and " " + label + " " in norm
        }
        explicit = {
            url
            for url in titles
            if " " + self.labels[url] + " page " in norm
            or norm.endswith(" in " + self.labels[url] + " ")
        }
        if explicit:
            longest = max(len(self.labels[u]) for u in explicit)
            explicit = {u for u in explicit if len(self.labels[u]) == longest}

        def score(i):
            url, _, line = self.items[i]
            return (
                url in explicit,
                scores[i]
                + sum(45 for phrase in quotes if phrase in line)
                + (25 if url in titles else 0),
            )

        hits = []
        for i in sorted(scores, key=score, reverse=True)[:limit]:
            url, line, body = self.items[i]
            if quotes:
                if hits and any(h["url"] == url for h in hits):
                    continue
                line = quote_context(self.docs[url]["text"], quotes[0]) or line
            hits.append(
                dict(
                    url=url,
                    title=self.docs[url]["title"],
                    snippet=line,
                    coverage=len(terms.intersection(tokens(line))) / max(len(terms), 1),
                    matched=bool(quotes and all(x in body for x in quotes)),
                    title_match=url in titles,
                )
            )
        return hits

    def lookup(self, q):
        hits = self.search(q)
        retrieved("site catalogue", q, hits)
        if not hits:
            return None
        result = hits[0]
        if phrases(q) and not result["matched"]:
            return None
        if (
            not result["matched"]
            and result["coverage"] < 0.6
            and not (
                result["title_match"]
                and len(self.docs[result["url"]]["text"].split()) <= 35
                and " page" in q.lower()
            )
        ):
            return None
        answer = result["snippet"]
        text = self.docs[result["url"]]["text"]
        if (
            not phrases(q)
            and result["title_match"]
            and " page" in q.lower()
            and len(text.split()) <= 35
        ):
            dated = notice_date(q, text)
            if dated:
                answer = result["snippet"] = dated
            else:
                answer = short_answer(q, text)
        return answer + " [1]", [result]

    def targeted(self, q):
        if not self.docs:
            return False
        if phrases(q) or re.search(r"\b(?:on|from) (?:the )?.{2,70} page\b", q, re.I):
            return True
        return bool(
            re.search(
                r"\b(publications?|published|papers?|journal|patents?|biography|profile|qualifications?|conference|authored|research interests)\b",
                q,
                re.I,
            )
        )
