"""Local directory. Contacts stay out of hosted LLM prompts and version control."""

import re, json
from backend.tracing import retrieved
from backend.crawler.crawler import BASE, DATA
from backend.crawler.dynamic_pages import (
    extract_faculty,
    extract_tables,
    _deobfuscate_email,
)
from backend.rag.structured import FACULTY_URL, match_faculty

ROOT = DATA.parent
LOCAL = ROOT / ".runtime" / "directory.json"
CAMPUS = BASE + "campus/hostel"


def norm(s):
    return re.sub(
        r"[^a-z0-9]", "", re.sub(r"^(dr|ms|mrs|prof|mr)\.?\s*", "", s.strip().lower())
    )


def prepare(faculty, campus):
    people = extract_faculty(faculty["html"])
    for r in people:
        r["former"] = bool(
            re.search(r"\bformer (faculty|director)\b", r["designation"], re.I)
        )
    halls = re.findall(r"Halls of Residence \((\w+)\)\s*-\s*([^\n]+)", campus["text"])
    tables = [
        t
        for t in extract_tables(campus["html"])
        if any("Warden" in cell for row in t for cell in row)
    ]
    if len(halls) != len(tables) or len(halls) < 6 or len(people) < 150:
        raise ValueError("Incomplete directory")

    def join(name, email):
        by_mail = [
            r for r in people if email and r["email"].casefold() == email.casefold()
        ]
        by_name = [r for r in people if norm(name) == norm(r["name"])]
        options = by_mail or by_name
        return options[0] if len(options) == 1 else {}

    groups = []
    for (gender, title), rows in zip(halls, tables, strict=True):
        staff = []
        for row in rows:
            if len(row) < 5 or "warden" not in row[2].lower():
                continue
            email = _deobfuscate_email(row[4].split(":")[-1].strip())
            p = join(row[1], email)
            staff.append(
                dict(
                    name=row[1],
                    designation=row[2],
                    phone=row[3].split(":")[-1].strip(),
                    email=email,
                    room=p.get("room", ""),
                )
            )
        if not staff or staff[0]["designation"].strip().lower() != "warden":
            raise ValueError("No lead warden")
        groups.append(
            dict(
                gender=gender, names=[s.strip() for s in title.split(",")], staff=staff
            )
        )
    chief = re.search(
        r"(Dr\.? [\w. ]+?) - Chief Warden Contact Number (.*?) Email:\s*(.*?ac\.in)",
        campus["text"],
    )
    if not chief:
        raise ValueError("No chief warden")
    email = _deobfuscate_email(chief[3])
    leader = dict(
        name=chief[1],
        designation="Chief Warden",
        phone=chief[2],
        email=email,
        room=join(chief[1], email).get("room", ""),
    )
    return dict(people=people, halls=groups, chief=leader)


def supplement(people, doc, url):
    """Fill missing public contact fields from a uniquely matched profile header."""
    header = doc["text"].splitlines()
    matches = [
        r for r in people if norm(r["name"]) == norm(header[0]) and not r["former"]
    ]
    if len(matches) != 1 or len(header) < 2:
        return
    person = matches[0]
    phone = re.search(
        r"(?:Phone|Hello at):\s*((?:\+91[- ]?)?\d{10})\b", header[1], re.I
    )
    email = re.search(
        r"Email:\s*([\w.+-]+(?: at |@)[\w.-]+(?: dot [\w.-]+)*)", header[1], re.I
    )
    if email and not person.get("email"):
        address = _deobfuscate_email(email[1])
        if re.fullmatch(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", address):
            person.update(email=address, profile=url)
    if phone and not person.get("phone"):
        person.update(phone=phone[1], profile=url)


def load(base):
    if LOCAL.exists():
        return json.loads(LOCAL.read_text(encoding="utf8"))
    return dict(
        people=base["faculty"],
        **json.loads((DATA / "halls.json").read_text(encoding="utf8")),
    )


def card(person):
    return "\n".join(
        [
            person["name"] + " · " + person["designation"],
            *[
                label + " · " + (person.get(k) or "Not listed")
                for k, label in [
                    ("room", "Cabin"),
                    ("phone", "Phone"),
                    ("email", "Email"),
                ]
            ],
        ]
    )


def source(title, url, note):
    return dict(title=title, url=url, snippet=note)


def directory(q, data, history=None):
    if re.search(r"\b(salary|home address|birthday|personal|private|age)\b", q):
        return
    q = re.sub(r"\bfaculties\b", "faculty", q.lower())
    people = data["people"]
    prior = next(
        (m["content"].lower() for m in reversed(history or []) if m["role"] == "user"),
        "",
    )
    if re.search(r"\b(their|his|her|that hostel|those|these)\b", q) and re.search(
        r"contact|phone|cabin|room|warden|email|number", q
    ):
        if not re.search(
            r"\b(faculty|professors?|teachers?|hod|director|dr|prof)\b", q
        ) and (not re.search(r"\b(hostels?|wardens?)\b", q) or "that hostel" in q):
            q += " " + prior
    lookup = norm(q)
    halls = data["halls"]
    selected = [
        h
        for h in halls
        if any(norm(re.sub(r" Hostel$", "", n)) in lookup for n in h["names"])
    ]
    hostel = bool(
        re.search(r"\b(hostels?|halls? of residence|dorms?|residences?)\b", q)
    )
    if q.strip(" ?.").lower() in {
        "hostel",
        "hostels",
        "halls of residence",
        "college hostels",
        "campus hostels",
    }:
        selected = halls
    if (
        selected
        or re.search(r"warden", q)
        or (
            hostel
            and re.search(
                r"name|list|which|all |details|contact|in.?charge|cabin|show|boys|girls",
                q,
            )
            and not re.search(
                r"fee|charg|cost|facilit|how many|wifi|laundry|common room|safety", q
            )
        )
    ):
        if not selected:
            selected = [
                h
                for h in halls
                if not re.search(r"\b(?:boys?|girls?)\b", q)
                or h["gender"].lower()[:-1] in q
            ]
        if "chief warden" in q and not re.search(
            r"\b(all|including|other|standby|assistant)\b", q
        ):
            selected = []
        retrieved("residence directory", q)
        parts = []
        if "chief" in q or len(selected) > 1:
            parts.append(card(data["chief"]))
        for h in selected:
            names = " · ".join(h["names"])
            parts.append(
                h["gender"]
                + " — "
                + names
                + "\n"
                + "\n\n".join(card(p) for p in h["staff"])
            )
        count = sum(len(h["names"]) for h in selected)
        intro = (
            f"{count} named residences in {len(selected)} warden {'groups' if len(selected) > 1 else 'group'}. Cabins are faculty office locations."
            if count
            else "Hostel administration"
        )
        if (
            len(selected) == len(halls)
            and "warden" in q
            and not re.search(
                r"\b(all|list|show|hostels|wardens|names|including|complete)\b", q
            )
        ):
            intro = (
                "I couldn't match a single residence. Here are the published assignments. "
                + intro
            )
        if selected and (len(selected) > 1 or re.search("names?|list", q)):
            intro += "\n" + "\n".join(
                h["gender"] + " · " + ", ".join(h["names"]) for h in selected
            )
        if count == 16:
            intro += "\nThe summary says 14 hostels. The assignment tables separately name 16 residences, including apartments."
        # Preserve the two provenances: appointments come from residence tables,
        # room matches from faculty records. Don't repeat phone/email lists.
        chief = [data["chief"]] if "chief" in q or len(selected) > 1 else []
        staff = chief + [p for group in selected for p in group["staff"]]
        assignments = [p["designation"] + " · " + p["name"] for p in chief]
        for group in selected:
            roles = ", ".join(
                p["name"] + " (" + p["designation"] + ")" for p in group["staff"]
            )
            assignments.append(" / ".join(group["names"]) + " — " + roles)
        rooms = [p["name"] + " · " + p["room"] for p in staff if p.get("room")]
        return "\n\n".join([intro, *parts]), [
            source(
                "Hostel and warden assignments",
                CAMPUS,
                "\n".join(assignments),
            ),
            source(
                "Faculty office directory",
                FACULTY_URL,
                "\n".join(rooms) or "No office matches in this snapshot.",
            ),
        ]
    named = [
        r for r in people if len(norm(r["name"])) >= 5 and norm(r["name"]) in lookup
    ]
    detail = bool(re.search(r"contact|phone|number|cabin|room|mail|office|mobile", q))
    if detail and not named:
        tokens = set(re.findall(r"[a-z]{4,}", q)) - set(
            "this college campus institute name contact details phone faculty cabin room email office mobile number list give name please tell show professor teachers hostel names which address what does work kottayam iiit".split()
        )
        matches = [
            r
            for r in people
            if tokens & set(re.findall(r"[a-z]{4,}", r["name"].lower()))
        ]
        if 0 < len(matches) <= 6:
            named = matches
    if not named and not re.search(
        r"\b(faculty|professors?|teachers?|lecturers?|hod|director|head of department)\b",
        q,
    ):
        return
    former = bool(re.search(r"former|retired|previous", q))
    rows = named or [
        p for p in people if p["former"] == former or "including former" in q
    ]
    if re.search(r"\bdirector\b", q):
        rows = [p for p in rows if "director" in p["designation"].lower()]
    elif "hod" in q or "head of department" in q:
        rows = [r for r in rows if r["designation"].lower().startswith("hod")]
        for pattern, label in [
            ("cyber", "cyber"),
            ("ece|electronics", "electronics"),
            ("cse|computer science", "computer science"),
            ("humanities", "humanities"),
        ]:
            if re.search(pattern, q):
                rows = [r for r in rows if label in r["designation"].lower()]
                break
    elif not named:
        rest = re.sub(
            r"\b(?:[a-z]{1,2}|faculty|faculties|professors?|teachers?|lecturers?|members?|their|names?|list|complete|this|our|institute|college|directory|full|all|current|active|former|including|retired|previous|contacts?|details?|cabins?|phones?|emails?|mails?|offices?|mobile|rooms?|numbers?|and|the|show|give|please|want|can|you|with|from|are|for|tell|iiitk?|kottayam|how|many|total|count|every|what|who|provide|there|get|send|display|prof|share|also|addresses|address|locations?|information|info|along|respective|working|currently|here|kindly|available|brief|each|me|campus|e-mails?|ids?|include|need|find|look|contacting|let|know)\b",
            " ",
            q,
        )
        if re.search("[a-z]{3}", rest):
            rows = match_faculty(rows, rest)
            if "machine learning" in q:
                rows = [r for r in rows if "machine learning" in r["areas"].lower()]
    if not rows:
        return
    retrieved("faculty directory", q)
    label = (
        "Matching"
        if named or "including former" in q
        else "Former"
        if former
        else "Current"
    ) + " faculty"
    title = f"{label} · {len(rows)} " + (
        "directory entry" if len(rows) == 1 else "directory entries"
    )
    if not detail and re.search(r"\b(how many|count|total)\b", q):
        text = title
    else:
        lines = []
        for i, p in enumerate(rows, 1):
            body = card(p)
            if (
                p.get("areas")
                and not detail
                and not re.search(r"\b(?:hod|head of department)\b", q)
                and (named or len(rows) <= 12)
            ):
                body += "\nResearch · " + p["areas"]
            lines.append(f"{i}. {body}")
        text = title + "\n\n" + "\n\n".join(lines)
    note = title
    if text != title:
        if len(rows) > 12:
            note += "\n" + ", ".join(p["name"] for p in rows)
        else:
            note += "\n" + "\n".join(
                p["name"]
                + " · "
                + p["designation"]
                + " · "
                + (p.get("room") or "Cabin not listed")
                for p in rows
            )
        note += "\nCabin, phone and email appear on the cards when published."
    sources = [source("Faculty directory", FACULTY_URL, note)]
    if text != title:
        for url in sorted({r["profile"] for r in rows if r.get("profile")}):
            names = ", ".join(r["name"] for r in rows if r.get("profile") == url)
            sources.append(
                source(
                    "Faculty profile",
                    url,
                    names + " · Additional published contact details.",
                )
            )
    return text, sources
