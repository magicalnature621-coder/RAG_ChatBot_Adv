"""Conservative, local normalization for the query router and retrieval.

Never rewrite indexed evidence. Preserve literal lookups, identifiers, names and
numbers. Use known aliases and unique near matches from a campus vocabulary.
"""

import re
from collections import defaultdict
from functools import lru_cache

_ALIASES = {
    "plz": "please",
    "pls": "please",
    "hostell": "hostel",
    "cllgs": "colleges",
    "hsotl": "hostel",
    "hstel": "hostel",
    "clg": "college",
    "cllg": "college",
    "collg": "college",
    "colege": "college",
    "uni": "university",
    "insti": "institute",
    "cmpus": "campus",
    "clbs": "clubs",
    "clb": "club",
    "socities": "societies",
    "hstl": "hostel",
    "hstls": "hostels",
    "hostl": "hostel",
    "hostls": "hostels",
    "wrdn": "warden",
    "wrdns": "wardens",
    "fac": "faculty",
    "facultys": "faculty",
    "profs": "professors",
    "dept": "department",
    "depts": "departments",
    "cabn": "cabin",
    "cabinno": "cabin number",
    "phno": "phone number",
    "cntct": "contact",
    "mob": "mobile",
    "studnt": "student",
    "plcmnt": "placement",
    "plcmnts": "placements",
    "plcmt": "placement",
    "placmnt": "placement",
    "placmnts": "placements",
    "pkg": "package",
    "pkgs": "packages",
    "avg": "average",
    "admssn": "admission",
    "admsn": "admission",
    "admision": "admission",
    "prog": "programme",
    "progs": "programmes",
    "prgm": "programme",
    "crs": "course",
    "crses": "courses",
    "subjs": "subjects",
    "sem": "semester",
    "sems": "semesters",
    "yrs": "years",
    "fess": "fees",
    "feess": "fees",
    "feees": "fees",
    "tution": "tuition",
    "schlrship": "scholarship",
    "eligiblity": "eligibility",
    "bteh": "btech",
    "mteh": "mtech",
    "btek": "btech",
    "mtek": "mtech",
    "btec": "btech",
    "mtec": "mtech",
    "btechh": "btech",
    "mtechh": "mtech",
    "btehc": "btech",
    "mtehc": "mtech",
    "phdd": "phd",
    "bw": "bandwidth",
    "spd": "speed",
    "libry": "library",
    "teh": "the",
    "whos": "who is",
    "pckg": "package",
    "lng": "long",
    "yrly": "yearly",
    "subj": "subject",
    "prev": "previous",
    "whts": "what is",
    "mch": "much",
    "wht": "what",
    "wat": "what",
    "wats": "what is",
    "whats": "what is",
    "abt": "about",
    "abou": "about",
    "hw": "how",
    "whch": "which",
    "whr": "where",
    "ppl": "people",
    "frm": "from",
    "dis": "this",
    "tht": "that",
    "wid": "with",
    "wanna": "want to",
    "gimme": "give me",
    "whn": "when",
    "duratn": "duration",
    "yr": "year",
    "examz": "exams",
    "nms": "names",
    "dtls": "details",
    "dets": "details",
    "thru": "through",
}

# Small words and degree acronyms are exact-only: a typo must not silently
# change a programme or department. Index deletions once, not per request.
_VOCAB = set(
    """
college university institute kottayam campus clubs societies student students
cultural technical sports coding developer photography literary programming
hostel hostels warden wardens residence residences accommodation facilities
laundry security safety internet network bandwidth library medical banking
directory faculty faculties professor professors lecturer lecturers teachers director department
cabin cabins contact contacts details office number phone email mobile address
placement placements salary package packages average highest lowest median
offers companies internships internship statistics recruiter recruiters
tuition payment charges scholarship scholarships admission admissions application
entrance cutoff eligibility eligible criteria deadline registration
programme programmes program programs branch branches course courses degree
degrees semester semesters duration years credits credit subjects syllabus areas structure
specialization specializations specialisation specialisations selection stipend
assistantship fellowship research doctoral integrated classes online offline
engineering science computer electronics mathematics learning artificial
intelligence computing humanities management innovation publications
available offered complete names which where
""".split()
)


def _deletions(word):
    return {word[:i] + word[i + 1 :] for i in range(len(word))}


_INDEX = defaultdict(set)
for _word in _VOCAB:
    for _key in _deletions(_word) | {_word}:
        _INDEX[_key].add(_word)


def _one_edit(a, b):
    if len(a) != len(b):
        short, long = sorted((a, b), key=len)
        return short in _deletions(long)
    diff = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
    if len(diff) == 1:
        return diff[0] != 0
    return (
        len(diff) == 2
        and diff[1] == diff[0] + 1
        and a[diff[0]] == b[diff[1]]
        and a[diff[1]] == b[diff[0]]
    )


@lru_cache(maxsize=2048)
def _correct(word):
    if (
        word in _VOCAB
        or word in _KEEP
        or not 5 <= len(word) <= 22
        or word + "s" in _VOCAB
        or (not word.endswith("ss") and word.removesuffix("s") in _VOCAB)
    ):
        return word
    options = {
        candidate
        for key in _deletions(word) | {word}
        for candidate in _INDEX.get(key, ())
        if _one_edit(word, candidate)
    }
    return options.pop() if len(options) == 1 else word


# Common valid words one edit from a campus term, e.g. hotel / hostel.
_KEEP = set(
    """
hotel hotels garden cause source officer officers other later teach teacher teaches batch
residency media completed developed named processor processors electronic contract contracts
lecture election mathematica technica compute photograph photographs completes programmers
literacy hosted charger changes instituted coping coming closed structured
""".split()
)
_WORD = re.compile(r"\b[a-zA-Z]+\b")
_LITERAL = re.compile(
    r"""https?://\S+|\b[\w.+-]+@[\w.-]+|["“][^"”]*["”]|‘[^’]*’|(?<!\w)'[^']+'(?!\w)|\x60[^\x60]+\x60""",
    re.I,
)
_EDGE = re.compile(
    r"^(?:(?:hey|hi|hello|bro|dude|yo|pls|plz|plzz+|kindly|please)[ ,!]+)+|(?:[ ,]+(?:bro|dude|pls|plz+|please|thx|ty))+(?=[?!.]*$)",
    re.I,
)


def _plain(text, protected):
    def replace(m):
        original = m.group()
        word = original.lower()
        if word in protected or len(original) > 22:
            return original
        if word in _ALIASES:
            return _ALIASES[word]
        fixed = _correct(word)
        return original if fixed == word else fixed

    text = _WORD.sub(replace, text)
    for pattern, replacement in (
        (
            r"\b(what|which|where|who|how|how many|how much|clubs|courses|facilities|hostels|fees|students|professors)\s+r\b",
            r"\1 are",
        ),
        (r"\btel\s+me\b", "tell me"),
        (r"\bcn\s+(?=u\b|you\b|i\b)", "can "),
        (r"\b(can|could|would|do|will)\s+u\b", r"\1 you"),
        (r"\b(what|where|who)['’]s\b", r"\1 is"),
        (r"\b(what|how)\s+bout\b", r"\1 about"),
        (r"\b([bm])(?:[ -]tech|[ -]?tch)\b", r"\1tech"),
        (r"\bph[- ]d\b", "phd"),
        (r"\bwi fi\b", "wifi"),
        (r"\bcut off\b", "cutoff"),
        (r"\b(net|wifi) speed\b", "internet speed"),
        (r"\b(phone|contact|cabin|room|mobile) no\b", r"\1 number"),
        (r"\b(?:plz+|pls|please)\s+(?=list|show|tell|give|share|explain|provide)", ""),
    ):
        text = re.sub(pattern, replacement, text, flags=re.I)
    return text


def protected_names(directory, docs):
    names = [p["name"] for p in directory["people"]]
    names.extend(n for h in directory["halls"] for n in h["names"])
    names.extend(doc["title"] for doc in docs.values())
    return frozenset(
        w.lower()
        for name in names
        for w in _WORD.findall(name)
        if len(w) >= 4 and w.lower() not in _ALIASES
    )


def normalize(text, protected=frozenset()):
    text = text.strip()
    if not text:
        return text
    parts = []
    start = 0
    for match in _LITERAL.finditer(text):
        parts.extend((_plain(text[start : match.start()], protected), match.group()))
        start = match.end()
    parts.append(_plain(text[start:], protected))
    result = "".join(parts)
    cleaned = _EDGE.sub("", result).strip()
    return cleaned if re.search(r"\w", cleaned) else text
