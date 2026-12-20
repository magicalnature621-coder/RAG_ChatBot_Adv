"""Year-labelled placement and minimized faculty records."""

import json
import os
import re
from typing import Any, Dict, List

STRUCTURED_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "data",
    "structured.json",
)

FACULTY_URL = "https://iiitkottayam.ac.in/#!/faculty"
PLACEMENT_URL = "https://iiitkottayam.ac.in/#!/placement"

FACULTY_INTENT_RE = re.compile(
    r"\b(faculty|faculties|professor|professors|prof|teacher|teachers|hod|dean|"
    r"director|lecturer|lecturers|email|mail\s*id|department\s*head)\b",
    re.IGNORECASE,
)
PLACEMENT_INTENT_RE = re.compile(
    r"\b(placement|placements|placed|package|packages|ctc|lpa|recruiter|recruiters|"
    r"recruitment|company|companies|internship|internships|salary)\b",
    re.IGNORECASE,
)


def load_structured() -> Dict[str, Any]:
    if not os.path.exists(STRUCTURED_PATH):
        return {"faculty": [], "placement_lines": [], "placement_text": ""}
    try:
        with open(STRUCTURED_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"faculty": [], "placement_lines": [], "placement_text": ""}


def save_structured(data: Dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(STRUCTURED_PATH), exist_ok=True)
    with open(STRUCTURED_PATH + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(STRUCTURED_PATH + ".tmp", STRUCTURED_PATH)


FACULTY_DETAIL_FIELDS = [
    ("department", "Department"),
    ("designation", "Designation"),
    ("areas", "Research areas"),
    ("qualification", "Background"),
    ("phone", "Phone"),
    ("email", "Email"),
    ("room", "Room"),
]

# Words too common in faculty questions to identify a specific person or topic.
_FACULTY_QUERY_STOPWORDS = {
    "faculty",
    "faculties",
    "professor",
    "professors",
    "prof",
    "teacher",
    "teachers",
    "list",
    "all",
    "who",
    "what",
    "which",
    "the",
    "and",
    "are",
    "about",
    "tell",
    "give",
    "show",
    "email",
    "mail",
    "phone",
    "contact",
    "number",
    "details",
    "iiit",
    "kottayam",
    "college",
    "department",
    "dept",
    "with",
    "does",
    "from",
    "their",
    "them",
    "there",
    "teaches",
    "works",
    "work",
    "research",
    "area",
    "areas",
}


def _faculty_line(r: Dict[str, str], detailed: bool) -> str:
    fields = (
        FACULTY_DETAIL_FIELDS
        if detailed
        else [("designation", "Designation"), ("email", "Email")]
    )
    parts = [r.get("name", "")]
    for key, label in fields:
        if r.get(key):
            parts.append(f"{label}: {r[key]}")
    return " | ".join(parts)


def faculty_document(records: List[Dict[str, str]], detailed: bool = True) -> str:
    """One line per faculty member so the LLM can filter by name, area or email."""
    lines = ["IIIT Kottayam Faculty Directory. Complete list of faculty members:"]
    lines.extend(_faculty_line(r, detailed) for r in records)
    lines.append(f"Total faculty listed: {len(records)}.")
    return "\n".join(lines)


def match_faculty(records: List[Dict[str, str]], question: str) -> List[Dict[str, str]]:
    """Faculty whose name, designation or research areas mention a word from the question."""
    words = [
        w
        for w in re.findall(r"[a-z]{3,}", question.lower())
        if w not in _FACULTY_QUERY_STOPWORDS
    ]
    if not words:
        return []
    matched = []
    for r in records:
        haystack = " ".join(
            r.get(k, "") for k in ("name", "designation", "areas", "department")
        ).lower()
        if any(re.search(rf"\b{re.escape(w)}", haystack) for w in words):
            matched.append(r)
    return matched


def faculty_context_document(records: List[Dict[str, str]], question: str) -> str:
    """
    Context for the LLM. Sending every field for all faculty would blow past
    small rate limits (e.g. Groq's free tier), so: full details for the people
    the question is about, otherwise a compact name/designation/email list.
    """
    matched = match_faculty(records, question)
    if matched and len(matched) <= 40:
        lines = [
            f"IIIT Kottayam Faculty Directory ({len(records)} members in total). "
            f"Faculty matching the question, with full details:"
        ]
        lines.extend(_faculty_line(r, detailed=True) for r in matched)
        return "\n".join(lines)
    return faculty_document(records, detailed=False)
