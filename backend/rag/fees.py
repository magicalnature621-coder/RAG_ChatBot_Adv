"""Read both B.Tech tables before passage deduplication merges identical rows."""

import re

REGULAR = re.compile(
    r"Fee Structure for the B\.Tech program \(Admission (\d{4})\)", re.I
)
DASA = re.compile(r"DASA Admission (\d{4})\s+\(a\) CIWG Category", re.I)
SHORT = re.compile(
    r"(?:(?:what (?:is|are)|tell me|show me|how much (?:is|are)|what about|and) )?"
    r"(?:the )?(?:(?:total|overall|college|admission|full|semester) )*"
    r"(?:fees?|tuition(?: fees?)?)(?: structure| details| breakdown)?[?.! ]*"
)
ROWS = (
    ("Tuition Fee", 8),
    ("Hostel/facility maintenance fee", 8),
    ("Mess Advance", 8),
    ("Medical Insurance", 4),
    ("Mess Equipment Maintenance Fee", 4),
    ("Sports Equipment Maintenance Fee", 4),
    ("Club Activities", 4),
    ("Caution Deposit (One time Fee)", 1),
    ("Convocation Fee (One- Time Fee)", 1),
    ("Sports (One time Fee)", 1),
    ("Mess (One time Fee)", 1),
    ("Alumni Fee (One-time Fee)", 1),
)


def parse(section):
    start = section.find("Tuition Fee |")
    if start < 0:
        return None
    source = section[start:]
    values = []
    for title, count in ROWS:
        match = re.match(re.escape(title) + rf"(?:\s*\|\s*[\d,]+/-){{{count}}}", source)
        if not match:
            return None
        values.append(
            [int(n.replace(",", "")) for n in re.findall(r"(\d[\d,]*)/-", match[0])]
        )
        source = re.sub(r"^\s*(?:\|\s*-\s*)?(?:\|\s*)?", "", source[match.end() :])
    if source and not source.startswith(("In view of", "JoSAA/CSAB/DASA")):
        return None
    return values


def tables(text):
    text = " ".join(text.split())
    first = REGULAR.search(text)
    second = DASA.search(text)
    if not first:
        return None, None, None
    regular = parse(text[first.end() :].split("(2)")[0])
    ciwg = parse(text[second.end() :]) if second and second[1] == first[1] else None
    return first[1], regular, ciwg


def money(n):
    digits = str(n)
    prefix = digits[:-3]
    groups = []
    while prefix:
        groups.insert(0, prefix[-2:])
        prefix = prefix[:-2]
    return "₹" + ",".join(groups + [digits[-3:]])


def describe(rows):
    (
        tuition,
        hostel,
        mess,
        insurance,
        equipment,
        sports,
        clubs,
        deposit,
        convocation,
        kit,
        setup,
        alumni,
    ) = rows
    annual = [sum(year) for year in zip(insurance, equipment, sports, clubs)]
    once = sum(deposit + kit + setup + alumni)
    joining = tuition[0] + hostel[0] + mess[0] + annual[0] + once
    total = sum(tuition + hostel + mess + annual + convocation) + once

    def rates(series):
        if len(set(series)) == 1:
            return money(series[0])
        if len(series) == 8 and series[::2] == series[1::2]:
            series = series[::2]
        return " / ".join(map(money, series)) + (
            " (years 1–4)" if len(series) == 4 else " (semesters 1–8)"
        )

    return (
        f"Tuition per semester {rates(tuition)} · {money(sum(tuition))} over four years\n"
        f"At joining {money(joining)} · Estimated four-year total {money(total)}\n\n"
        f"Hostel per semester {rates(hostel)}\nMess advance per semester {rates(mess)}\n"
        f"Annual charges {rates(annual)} · Medical insurance {rates(insurance)}, "
        f"mess equipment {rates(equipment)}, sports equipment {rates(sports)}, clubs {rates(clubs)}\n"
        f"One-time charges at joining {money(once)} · Caution deposit {money(deposit[0])}, "
        f"sports {money(kit[0])}, mess {money(setup[0])}, alumni {money(alumni[0])}\n"
        f"One-time convocation fee {money(convocation[0])}"
    )


def answer(q, text):
    year, regular, ciwg = tables(text)
    if not year or any(y != year for y in re.findall(r"20\d\d", q)):
        return None
    if re.search(
        r"non[ -]?ciwg|saarc|international|refund|scholarship|waiver|late |reduction|deadline|due date",
        q,
    ):
        return None
    if regular is None or (ciwg is None and re.search("dasa|ciwg", q)):
        return None
    if regular == ciwg:
        body = "Regular and DASA (CIWG) have the same fees [1].\n" + describe(regular)
    else:
        body = "Regular [1]\n" + describe(regular) + "\n\nDASA (CIWG) "
        body += "[1]\n" + describe(ciwg) if ciwg else "· No complete table available."
    return f"B.Tech admission {year}\n\n{body}\n\nTotals include hostel, mess advances and the deposit. The joining payment is part of the total."
