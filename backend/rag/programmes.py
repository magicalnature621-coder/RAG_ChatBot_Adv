"""Programmes are separate from student rosters and older departmental summaries."""

import json, re
from backend.tracing import retrieved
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


def phd_excerpt(kind, text, q):
    if kind == "fees":
        if re.search(r"application|applying", q):
            return text.split("PROGRAMME FEE")[0].strip()
        rows = []
        for pattern, field in [
            (r"tuition", "Tuition Fee"),
            (r"caution|deposit", "Caution Deposit"),
            (r"mess", "Mess Advance"),
            (r"hostel|maintenance", "Hostel/facility"),
        ]:
            if re.search(pattern, q):
                for line in text.splitlines():
                    if line.startswith(field):
                        name, *amounts = [x.strip() for x in line.split("|")]
                        if len(amounts) == 6 and len(set(amounts)) == 1:
                            rows.append(
                                f"{name} · ₹{amounts[0]} per semester (semesters 1–6)"
                            )
                        elif len(amounts) == 6:
                            rows.append(
                                name
                                + " · Semesters 1–6 in order · "
                                + " / ".join(amounts)
                            )
                        else:
                            rows.append(line)
        if rows:
            return "\n".join(rows)
    if kind == "categories":
        headings = [
            "SCHOLARSHIP HOLDERS (FULL-TIME)",
            "SPONSORED (FULL-TIME)",
            "SELF-FINANCED (FULL-TIME)",
            "EXTERNAL REGISTRANTS",
            "Ph.D. THROUGH SPONSORED PROJECT",
        ]
        if not all(h in text for h in headings):
            return text
        sections = [
            text.split(h, 1)[1].split(headings[i + 1], 1)[0].strip()
            if i + 1 < len(headings)
            else text.split(h, 1)[1].strip()
            for i, h in enumerate(headings)
        ]
        which = []
        if re.search("scholarship|fellowship|assistantship|stipend", q):
            which.append(0)
        if "sponsor" in q:
            which.append(4 if "project" in q else 1)
        if re.search("self.financed", q):
            which.append(2)
        if "external" in q:
            which.append(3)
        if which:
            return "\n\n".join(headings[i] + "\n" + sections[i] for i in which)
        return "\n".join("• " + h for h in headings)
    return text


def programme_levels(row, q):
    """Resolve exit points from the programme timeline and published exit options."""
    levels = re.findall(
        r"(BCA|MCA|Integrated M\.Tech)\.?\s+level\s*\((SEM [IVX]+) through (SEM [IVX]+)\)",
        row["duration"],
        re.I,
    )
    if len(levels) != 3 or not re.search(
        "BCA and MCA exit options", row["subjects"], re.I
    ):
        return None
    selected = [
        level
        for level in levels
        if re.search(r"\b" + level[0].lower() + r"\b", q)
        and level[0].lower() in {"bca", "mca"}
    ]
    lines = []
    for degree, start, end in selected or levels:
        label = degree + (
            " exit option" if degree.lower() in {"bca", "mca"} else " degree"
        )
        lines.append(f"{label} — {start} through {end}.")
    return "\n".join(lines)


def answer(question, history, data=None):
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
        r"placements?|internships?|package|salary|cutoff|deadline|20\d\d|hostel names|personal|warden|b\.?tech branches",
        q,
    ):
        return None
    local = DATA.parent / ".runtime/programmes.json"
    data = data or json.loads(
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
        original = text
        if (
            key == "imtech"
            and kind in {"duration", "subjects"}
            and re.search(r"\b(?:bca|mca|exits?|levels?|stages?|degrees)\b", q)
        ):
            text = programme_levels(row, q) or text
        elif key == "phd":
            text = phd_excerpt(kind, text, q)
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
        elif kind == "eligible" and text and "minimum marks" in q:
            threshold = re.search(r"at least (\d+%) aggregate", text)
            if threshold:
                text = (
                    "Minimum aggregate in the qualifying examination · "
                    + threshold[1]
                    + ". Other eligibility conditions apply."
                )
        elif kind == "fees" and text:
            if re.search(
                "how many credits|credits.*(?:need|required)|minimum credits|tech credits$",
                q,
            ):
                match = re.search(r"(?i)minimum of (\d+) credits", text)
                if match:
                    text = f"The degree requires a minimum of {match[1]} credits."
            elif "per credit" in q:
                rates = text.split(". ")[0].split(" and Rs ")
                if len(rates) == 2 and "project" in q:
                    text = "Rs " + rates[1] + "."
                elif len(rates) == 2 and re.search(r"theory|lab", q):
                    text = rates[0] + "."
                else:
                    text = text.split(". ")[0] + "."
            elif not re.search(
                "breakdown|credit|structure|details|project|theory|lab", q
            ):
                fee = re.search(r"total of (?:₹|Rs.?)?\s*([\d,]+)", text)
                if fee:
                    text = "Total course fee · ₹" + fee[1] + "."
        elif (
            key == "mtech"
            and kind == "subjects"
            and re.search(r"\b(fin[ -]?tech|financial technology)\b", q)
            and not re.search(r"\b(list|all|other|compare|and|or|also|both)\b", q)
        ):
            # Keep the institute's conflicting listing explicit on a focused
            # question without suggesting the other programmes are equivalent.
            note = next(
                (
                    line
                    for line in text.splitlines()
                    if line.startswith("The degree FAQ ")
                ),
                None,
            )
            if note:
                text = note
        elif kind == "subjects" and not re.search(
            r"\b(courses?|offered|speciali[sz]ations?|branches|subjects?|streams?)\b", q
        ):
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
        if not out:
            retrieved("programme portals", q)
        out.append(label + " [" + str(len(sources) + 1) + "]\n" + text)
        evidence = original if key != "phd" and kind in {"eligible", "fees"} else text
        sources.append(dict(title=label, url=portal(key), snippet=evidence))
    return "\n\n".join(out), sources
