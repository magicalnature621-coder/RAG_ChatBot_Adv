"""Programmes are separate from student rosters and older departmental summaries."""

import json, re
from backend.crawler.crawler import DATA
from backend.rag.vector_store import normalize_degrees

LABELS = {
    "mtech": "M.Tech for working professionals",
    "emtech": "e-M.Tech",
    "imtech": "Integrated M.Tech",
    "phd": "PhD",
}


def portal(key):
    return "https://" + key + ".iiitkottayam.ac.in/"


def extract(pages):
    lines = {k: pages[k]["text"].splitlines() for k in LABELS}

    def find(k, pattern):
        return next(l for l in lines[k] if re.search(pattern, l, re.I))

    def after(k, label):
        t = lines[k]
        return t[t.index(label) + 1]

    def between(k, a, b):
        t = lines[k]
        start = t.index(a) + 1
        return "\n".join(t[start : t.index(b, start)])

    phd = lines["phd"]
    subjects = {}
    for i, l in enumerate(phd):
        if l == "Research Areas" and phd[i + 2] == "Eligibility":
            section = phd[i + 3 : phd.index("Close", i)]
            subjects[phd[i - 1]] = {
                "topics": phd[i + 1],
                "eligible": " ".join(
                    section[: section.index("Entrance Exam Syllabus")]
                    if "Entrance Exam Syllabus" in section
                    else section
                ),
            }
    if len(subjects) != 6:
        raise ValueError("Check PhD subject changes")
    degrees = find("mtech", r"awarded M\.Tech")
    if not all(
        x.lower() in degrees.lower()
        for x in ["FinTech", "Big Data", "Cyber Security", "Artificial Intelligence"]
    ):
        raise ValueError("Programme list changed")
    return {
        "mtech": {
            "subjects": "• AI & Data Science\n• Cyber Security\n• CSE with Big Data and Machine Learning\n\nThe degree FAQ also mentions CSE with FinTech. It is absent from the course cards, so confirm availability for your intake.",
            "duration": find("mtech", "Six Semesters"),
            "fees": find("mtech", "^The course fee is"),
            "eligible": between(
                "mtech", "Eligibility", "IIIT-Kottayam's Own Learning Platform (OSOC-P)"
            ),
            "assistant": find("mtech", "not eligible for an assistantship"),
            "classes": find("mtech", "^All classes are conducted"),
            "visits": find("mtech", "Participants are welcome"),
            "mode": find("mtech", "^The programme features"),
        },
        "emtech": {
            "mode": find("emtech", "^Online classes on")
            + " "
            + find("emtech", "^End semester examinations and"),
            "classes": find("emtech", "^All classes are conducted"),
            "subjects": find("emtech", "Digital Forensics.*$").replace(" | ", "\n"),
            "duration": find("emtech", "Four semesters"),
            "fees": find("emtech", "^The course fee is"),
            "eligible": find("emtech", "^The candidate must hold"),
        },
        "imtech": {
            "mode": find("imtech", "^Instructor-led live")
            + " "
            + find("imtech", "^End Semester Examination and"),
            "classes": find("imtech", "^Classes are conducted by the"),
            "visits": find("imtech", "^Optional 1 week"),
            "subjects": "AI & Data Science with BCA and MCA exit options",
            "duration": find("imtech", "spans across 12"),
            "eligible": find("imtech", "^The candidate must have completed"),
        },
        "phd": {
            "fields": subjects,
            "subjects": "\n".join("• " + x for x in subjects),
            "categories": between("phd", "Admission Categories", "SELECTION CRITERIA"),
            "selection": after("phd", "SELECTION CRITERIA"),
            "fees": between("phd", "Ph.D. Fee Structure", "Close").replace(
                "Tution", "Tuition"
            ),
        },
    }


def keys(q):
    q = re.sub(r"\b(?:integrated|i)[ -]?m\.?\s*tech", "imtech", q.lower())
    q = re.sub(r"\be[ -]?m\.?\s*tech", "emtech", q)
    q = re.sub(r"\bph\s*\.?\s*d\b|doctoral|doctorate", "phd", q)
    return list(
        dict.fromkeys(
            re.findall(r"\b(?:imtech|emtech|mtech|phd)\b", normalize_degrees(q))
        )
    )


def answer(question, history):
    q = question.lower()
    which = keys(q)
    if (
        not which
        and re.search(r"^(and |what about |how about )|\b(its|their|these|those)\b", q)
        and re.search(
            r"eligib|duration|fees?|cost|credits?|semester|courses?|speciali|subjects?|research areas",
            q,
        )
        and not re.search(r"hostel|b\.?tech|placement|faculty", q)
    ):
        prev = next(
            (m["content"] for m in reversed(history or []) if m["role"] == "user"), ""
        )
        which = keys(prev)
    if not which or re.search(
        r"placements?|internships?|package|salary|cutoff|deadline|202[0-9]|hostel names|personal|warden|b\.?tech branches",
        q,
    ):
        return None
    local = DATA.parent / ".runtime/programmes.json"
    data = json.loads(
        (local if local.exists() else DATA / "programmes.json").read_text(
            encoding="utf8"
        )
    )
    out = []
    sources = []
    for key in which:
        row = data[key]
        label = "PhD · Doctor of Philosophy" if key == "phd" else LABELS[key]
        if re.search(
            "eligib|qualific|minimum marks|who can|can i apply|criteria for admission",
            q,
        ):
            kind = "eligible"
        elif re.search(
            "stipend|assistantship|scholarship|sponsor|categor|external|self.financed|fellowship",
            q,
        ):
            kind = "categories" if key == "phd" else "assistant"
        elif re.search("fee|cost|price|payment|credits?|tuition", q):
            kind = "fees"
        elif re.search("duration|how long|years|semesters|exit|levels", q):
            kind = "duration"
        elif re.search("selection|interview|entrance|selected", q):
            kind = "selection"
        elif re.search("who conducts|who teaches", q):
            kind = "classes"
        elif "visit" in q:
            kind = "visits"
        elif re.search("online|offline|delivery mode|weekend|schedule|exam centres", q):
            kind = "mode"
        else:
            kind = "subjects"
        text = row.get(kind)
        if key == "phd":
            matches = []
            for pattern, subject in [
                ("cyber", "CSE - Cyber Security"),
                ("math", "Computational Mathematics"),
                ("digital|humanities", "Digital Humanities"),
                ("management", "Management"),
                ("electronics|ece", "Electronics & Communication Engineering"),
                ("computer science|cse", "Computer Science & Engineering"),
            ]:
                if re.search(pattern, q) and not (
                    "cyber" in q and subject.startswith("Computer")
                ):
                    matches.append(subject)
            if kind == "eligible" or (
                kind == "subjects" and matches and len(which) == 1
            ):
                field = "eligible" if kind == "eligible" else "topics"
                text = "\n\n".join(
                    s + " — " + row["fields"][s][field]
                    for s in (matches or row["fields"])
                )
        elif kind == "subjects":
            text += "\n\n" + row["duration"]
        if not text:
            return None
        if (
            kind == "subjects"
            and len(which) == 1
            and not re.search(
                r"m\.?\s*tech\W*$|ph\.?\s*d\.?\W*$|programme|program|course|subject|speciali|branch|stream|degree|offers?|available|about|details|research|cyber|math|humanities|management|electronics|working professional|(?:data|computer) science|admission|fields?|areas",
                q,
            )
        ):
            return None
        out.append(label + " [" + str(len(sources) + 1) + "]\n" + text)
        sources.append(dict(title=label, url=portal(key), snippet=text[:300]))
    return "\n\n".join(out), sources
