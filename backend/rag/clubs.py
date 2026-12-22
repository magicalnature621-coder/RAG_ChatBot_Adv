"""Student groups span multiple institute pages. Keep each summary with its evidence."""

import re
from typing import NamedTuple

from backend.crawler.crawler import BASE
from backend.tracing import retrieved


class Group(NamedTuple):
    page: str
    title: str
    description: str
    topics: str
    excerpts: tuple[str, ...]


# Short, reviewed excerpts also work in installations without the private crawl.
GROUPS = (
    Group(
        "codingClub",
        "Beta Labs",
        "Technical club for research and hands-on projects",
        r"beta ?labs?|technical|tech|research|projects?|coding|programming",
        (
            "Beta Labs is the students' technical club of IIIT Kottayam",
            "They experience hands-on sessions in the current hot domains of research by working on self-designed projects in small groups.",
        ),
    ),
    Group(
        "culturalClub",
        "Wildbeats",
        "Cultural club for art, music, dance and drama",
        r"wild ?beats|cultur(?:e|al)|arts?|music|danc(?:e|ing)|drama|theat(?:re|er)",
        (
            "Wildbeats, the Cultural Club of IIIT Kottayam serves as a hub where students from different backgrounds come together to express themselves through art, music, dance, drama, and more.",
        ),
    ),
    Group(
        "sportsClub",
        "Sportec",
        "Sports club for cricket, badminton, football and more",
        r"sportec|sports?|cricket|badminton|football|table tennis|volleyball",
        (
            "Sportec encourages students to develop their skills in all kind of sports.",
            "Sports Club, promote and participate in many sports such as Cricket, Badminton, Football, Table Tennis",
        ),
    ),
    Group(
        "socialClub",
        "Trendles",
        "Social club with Chitrachaya (photography), Literary Club (quizzes and literature) and Manga Club",
        r"trendles|social|societal|chitrachaya|photography|literary|literature|quiz(?:zes)?|manga|sub ?clubs?",
        (
            "This is an official social club of IIIT Kottayam",
            "This club is a union various sub-clubs like Chitrachaya (for photography), Literary club (for quizzes and appreciating literary works), Manga club etc.",
            "The Trendles Club of IIIT Kottayam is a vibrant and dynamic group dedicated to fostering community engagement and social responsibility among students.",
        ),
    ),
    Group(
        "cybersecurityClub",
        "Cyber Security Club",
        "Workshops and capture-the-flag (CTF) competitions",
        r"cyber(?: ?security)?|ctfs?|capture the flag|technical|tech",
        (
            "Cyber Security Club of IIIT Kottayam",
            "Through engaging Capture The Flag (CTF) challenges, enriching workshops, and enlightening webinars, we empower members to master cyber security skills.",
        ),
    ),
    Group(
        "mindquest",
        "Mind Quest",
        "Mental well-being, puzzles, quizzes and debates",
        r"mind ?quest|mental (?:health|well ?being)|puzzles?|quiz(?:zes)?|debat(?:es?|ing)",
        (
            "whether you are interested in puzzles. quizzes, debates, or just need a group of people to talk with, Mind Quest is the place to be",
            "Mind Quest is a club that promotes mental well being",
        ),
    ),
    Group(
        "FacInCharge",
        "ENIGMA",
        "AI and machine learning club",
        r"enigma|ai(?: ?ml)?|ml|artificial intelligence|machine learning|technical|tech",
        ("Faculty In-Charge (AI-ML Club- ENIGMA)",),
    ),
    Group(
        "whyIIITK",
        "Coding clubs and chapters",
        "GeeksForGeeks, CodeChef and Google Developer Student Club",
        r"technical|tech|coding|programming|code ?chef|geeks ?for ?geeks|gfg|gdsc|google developer students?",
        (
            "Student Clubs and Chapters: The institute supports a variety of student-led clubs and chapters focused on coding and programming, such as GeeksForGeeks, Code Chef, and Google Developer Student Club.",
        ),
    ),
    Group(
        "sitemap",
        "Professional groups",
        "IEEE Student Branch and ACM Student Chapter",
        r"professional|ieee|acm|branch(?:es)?",
        ("IEEE Student Branch ACM Student Chapter",),
    ),
)

DIRECTORY = re.compile(
    r"\b(?:clubs?|societies|student (?:groups?|chapters?|branch(?:es)?)|professional groups?|sub ?clubs?|extra ?curricular activities)\b"
)
NAMES = re.compile(
    r"\b(?:beta ?labs|wild ?beats|sportec|trendles|chitrachaya|mind ?quest|enigma|gdsc|code ?chef|geeksforgeeks|acm|ieee)\b"
)
# An unrecognised subject must not turn into a claim that a particular club exists.
LIST_WORDS = set(
    """
what whats which is are r do does can could would there here any all some a an the of
to at on in for about me us you i we it this that our my have has available present
exist exists offered offer offers different various other types kinds names name list give show
tell please provide share full complete details describe explain and or also with hey hi hello
college university institute campus iiit iiitk kottayam students student s clubs club u
chapters chapter societies groups group extra curricular extracurricular activities join one ones
""".split()
)


def answer(question, history=None):
    q = " ".join(re.findall(r"[a-z0-9]+", question.casefold()))
    if not (DIRECTORY.search(q) or NAMES.search(q)):
        if not history or not re.match(
            r"^(?:what about|how about|and |which (?:one|ones) )", q
        ):
            return
        prior = next(
            (m["content"] for m in reversed(history) if m["role"] == "user"), ""
        )
        if not DIRECTORY.search(prior.casefold()):
            return
    q = re.sub(r"\bthe technical club\b", "beta labs", q)
    matches = []
    remaining = q
    for group in GROUPS:
        pattern = rf"\b(?:{group.topics})\b"
        if re.search(pattern, q):
            matches.append(group)
            remaining = re.sub(pattern, " ", remaining)
    if set(remaining.split()) - LIST_WORDS:
        return
    if not matches:
        if not DIRECTORY.search(q):
            return
        if "chapter" in q and "club" not in q:
            matches = [g for g in GROUPS if g.page in ("whyIIITK", "sitemap")]
        else:
            matches = GROUPS
    sources = [
        dict(title=g.title, url=BASE + g.page, snippet=" … ".join(g.excerpts))
        for g in matches
    ]
    retrieved("student clubs", question, sources)
    lines = [f"• {g.title} — {g.description}. [{i}]" for i, g in enumerate(matches, 1)]
    if len(lines) > 1:
        lines.insert(
            0, "IIIT Kottayam lists these student clubs and groups on its website."
        )
    return "\n".join(lines), sources


def unverified_listing(question):
    """Avoid using menu labels or activity fees to confirm an unknown club."""
    q = question.strip().casefold()
    return bool(
        DIRECTORY.search(q)
        and re.search(
            r"^(?:what (?:are|clubs)|which clubs|list\b|is there|are there|does .+ have|how many clubs)",
            q,
        )
        and not re.search(
            r"\b(?:fee|fees|cost|charges?|events?|faculty|activities fee)\b", q
        )
    )
