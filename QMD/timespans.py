"""Time spans compared by rule: is a document too old, is an application for a declaration (Feststellungsantrag) late?

Language models call seven months "about 30 days" and a document of exactly six months older than six months. Months are counted
in the calendar, not as 30 days. Whatever is not clear-cut gives None, the model then decides alone.
"""
from __future__ import annotations

import calendar
import datetime
import re

from period import LEARNED, MONTHS, NAMES
from words import WORDS

SPAN = r"(?P<{0}n>\d{{1,3}}|[a-zäöüß]+)\s+(?P<{0}u>Tage?n?|Wochen?|Monate?n?|Jahre?n?)\b"
DATE = re.compile(r"(?<![\d.])(\d{1,2})\.\s?(\d{1,2})\.\s?(20\d\d)\b")
LIMIT = re.compile(rf"(?:(?P<incl>nicht\s+älter\s+(?:als|wie))|(?P<strict>jünger\s+als))\s+{SPAN.format('a')}"
                   rf"|(?:höchstens|maximal|max\.|nicht\s+mehr\s+als|bis\s+zu)\s+{SPAN.format('b')}\s+alt\b", re.I)
AGE = re.compile(rf"\b{SPAN.format('c')}\s+alt(?:e[nrsm]?)?\b", re.I)
ISSUED = r"\bvom\s*$|\bdatiert\b[^,.]*$|\bausgestellt\b[^,.]*$|\bAusstellungs(?:datum|tag)\b[^,.]*$|\bstammt\b[^,.]*$|\bDatum\b[^,.]*$"
MEASURED = r"(?:öffnung|öffnet|geöffnet|Stichtag|frist|Zuschlag\w*)\b[^,;.]*$"
STARTED = r"(?:eingeleitet|bekannt ?gemacht|Bekanntmachung|Einleitung)\b[^,;.]*$"
FILED = r"einbring|eingebracht|einreich|eingereicht|stelle|gestellt|beantrag|antrag"
# the sentence is the same in the BVergG and the state laws
DECLARATION = re.compile(r"(?:binnen|innerhalb von) (\w+) Monaten ab dem Zeitpunkt einzubringen, in dem [^.]{0,80}(?:bzw\. ?[^.]{0,60})?Zuschlag")


def number(word: str) -> int | None:
    word = word.lower()
    return int(word) if word.isdigit() else WORDS["numbers"].get(word) or WORDS["numbers"].get(re.sub(r"e[nrsm]?$", "", word))


def shift(day: datetime.date, months: int) -> datetime.date:
    """The same day of another month, or its last day if it is shorter (as in § 902 ABGB)."""
    total = day.year * 12 + day.month - 1 + months
    year, month = total // 12, total % 12 + 1
    return datetime.date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def back(day: datetime.date, count: int, unit: str) -> datetime.date:
    unit = unit.lower()
    if unit.startswith(("monat", "jahr")):
        return shift(day, -count * (12 if unit.startswith("jahr") else 1))
    return day - datetime.timedelta(days=count * (7 if unit.startswith("woche") else 1))


def in_days(count: int, unit: str) -> tuple[int, int]:
    """Shortest and longest number of days; a month has 28 to 31, but six of them never have 168."""
    unit = unit.lower()
    if not unit.startswith(("monat", "jahr")):
        return (count * (7 if unit.startswith("woche") else 1),) * 2
    ends = [(shift(d, count * (12 if unit.startswith("jahr") else 1)) - d).days for d in (datetime.date(y, m, 1) for y in range(2023, 2027) for m in range(1, 13))]
    return min(ends), max(ends)


def compare(a: tuple[int, str], b: tuple[int, str]) -> int | None:
    """-1, 0 or 1 for shorter, equal, longer; None if it depends on the months."""
    months = [n * (12 if u.lower().startswith("jahr") else 1) if u.lower().startswith(("monat", "jahr")) else None for n, u in (a, b)]
    if None not in months:
        return (months[0] > months[1]) - (months[0] < months[1])
    (a1, a2), (b1, b2) = in_days(*a), in_days(*b)
    return -1 if a2 < b1 else 1 if a1 > b2 else 0 if a1 == a2 == b1 == b2 else None


def named(count: int, unit: str) -> str:
    base = next(u for u in ("Tag", "Woche", "Monat", "Jahr") if unit.lower().startswith(u.lower()))
    return f"{count} {base if count == 1 else base + ('n' if base == 'Woche' else 'e')}"


def german(day: datetime.date) -> str:
    return f"{day.day}.{day.month}.{day.year}"


def dates_in(question: str) -> tuple[str, list[tuple[datetime.date, int, int]]] | None:
    """The question with every date written in digits, and the dates with their positions. None for a day that does not exist."""
    text = re.sub(rf"\b(\d{{1,2}})\.\s*({NAMES})\s+(20\d\d)\b", lambda m: f"{m[1]}.{MONTHS[m[2].lower()]}.{m[3]}", question, flags=re.I)
    try:
        return text, [(datetime.date(int(m[3]), int(m[2]), int(m[1])), m.start(), m.end()) for m in DATE.finditer(text)]
    except ValueError:
        return None


def age_check(question: str) -> dict | None:
    """The highest age the tender allows against the age of the one document named: by two dates or as "sieben Monate alt"."""
    if not (found := dates_in(question)):
        return None
    text, dates = found
    limits = list(LIMIT.finditer(text))
    if len(limits) != 1:
        return None
    m = limits[0]
    count, unit = number(m["an"] or m["bn"]), m["au"] or m["bu"]
    if not count:
        return None
    allowed = f"{'jünger als' if m['strict'] else 'nicht älter als'} {named(count, unit)}"
    rest = text[:m.start()] + " " * (m.end() - m.start()) + text[m.end():]
    ages = [(number(a["cn"]), a["cu"]) for a in AGE.finditer(rest)]
    issued, measured = [], []
    for day, start, end in dates:
        before = rest[max(0, start - 70):start]
        if re.search(ISSUED, before, re.I) or re.match(r"\s*(?:ausgestellt|datiert)\b", rest[end:], re.I):
            issued.append(day)
        elif re.search(MEASURED, before, re.I):
            measured.append(day)
        elif not re.search(STARTED, before, re.I):
            return None
    if len(issued) == len(measured) == 1 and not ages:
        issue, day = issued[0], measured[0]
        if issue > day:  # a document issued later raises another question
            return None
        first = back(day, count, unit)
        old = issue <= first if m["strict"] else issue < first
        exact = " Das Dokument ist genau so alt wie die Grenze." if issue == first else ""
        return {"kind": "age", "late": old, "text": f"Verlangt ist: {allowed}, gerechnet zum {german(day)}. Dafür muss das Dokument {'nach dem' if m['strict'] else 'vom'} {german(first)}"
                f"{'' if m['strict'] else ' oder später'} ausgestellt sein. Es ist vom {german(issue)}, also {(day - issue).days} Tage alt.{exact} Es ist nach dieser Vorgabe {'zu alt' if old else 'nicht zu alt'}."}
    if len(ages) == 1 and not issued and ages[0][0]:
        order = compare(ages[0], (count, unit))
        if order is None:
            return None
        old = order > 0 or order == 0 and bool(m["strict"])
        size = {-1: "kürzer als", 0: "genau so lang wie", 1: "länger als"}[order]
        return {"kind": "age", "late": old, "text": f"Verlangt ist: {allowed}. Alter: {named(*ages[0])}, das ist {size} {named(count, unit)}. "
                f"Das Dokument ist nach dieser Vorgabe {'zu alt' if old else 'nicht zu alt'}."}
    return None


def citation(hit: dict, position: int) -> str:
    """Section and, where the section has any, the Absatz that holds this position."""
    absatz = re.findall(r"^\((\d+[a-z]?)\)", hit["body"][:position + 1], re.M)
    section = hit["section"] if hit.get("state") else " ".join(hit["file"].split()[:2])
    return f"{section}{f' Abs. {absatz[-1]}' if absatz else ''} {hit['law'] if hit.get('state') else 'BVergG 2018'}"


def declaration_check(question: str, hits: list[dict]) -> dict | None:
    """Time since the award became known against the months the law allows for a Feststellungsantrag."""
    if not re.search(r"feststell", question, re.I) or not re.search(LEARNED, question, re.I) or not re.search(r"zuschlag|vergeben|vergabe|widerruf", question, re.I):
        return None
    sources = [(number(m[1]), citation(h, m.start())) for h in hits if not h.get("case") for m in DECLARATION.finditer(h.get("body") or "")]
    allowed = {n for n, _ in sources} - {None}
    if len(allowed) != 1 or not (found := dates_in(question)):
        return None
    months, (text, dates) = allowed.pop(), found
    spans = list(re.finditer(rf"\b(?:vor|seit)\s+(?:über\s+|mehr\s+als\s+)?{SPAN.format('d')}", text, re.I))
    ending = "Dieselbe Frist läuft schon ab dem Tag, an dem man vom Zuschlag oder Widerruf hätte wissen können."
    if len(spans) == 1 and not dates and (count := number(spans[0]["dn"])):
        order = compare((count, spans[0]["du"]), (months, "Monate"))
        if not order:
            return None
        said = f"Seit der Kenntnis ist diese Zeit vergangen: {named(count, spans[0]['du'])}, das ist {'länger' if order > 0 else 'kürzer'} als {months} Monate."
    elif len(dates) in (1, 2) and not spans:
        learned, filed = [], []
        for day, start, end in dates:
            clause = re.split(r"[,;?!]\s|\.\s|\b(?:und|aber|sowie)\b", text[:start])[-1] + " " + re.split(r"[,;?!]|\.\s|\b(?:und|aber|sowie)\b", text[end:])[0]
            if re.search(LEARNED, clause, re.I):
                learned.append(day)
            elif re.search(FILED, clause, re.I):
                filed.append(day)
        if len(learned) != 1 or len(learned) + len(filed) != len(dates):
            return None
        day, last = (filed or [datetime.date.today()])[0], shift(learned[0], months)
        if day < learned[0] or 0 < (day - last).days <= 4:  # a last day on a weekend or holiday moves the end
            return None
        order = 1 if day > last else -1
        said = f"Kenntnis am {german(learned[0])}, {months} Monate später ist der {german(last)}. Der Antrag {'kommt' if filed else 'käme'} am {german(day)}, also {'nach' if order > 0 else 'vor'} Ablauf der Frist."
    else:
        return None
    names = " und ".join(dict.fromkeys(name for _, name in sources))
    return {"kind": "declaration", "late": order > 0, "text": f"Der Feststellungsantrag ist binnen {months} Monaten ab Kenntnis vom Zuschlag oder Widerruf einzubringen ({names}). {said} "
            f"Er ist damit {'verspätet' if order > 0 else 'nach dieser Frist noch rechtzeitig'}. {ending}"}


def check(question: str, hits: list[dict]) -> dict | None:
    return declaration_check(question, hits) or age_check(question)


def contradiction(text: str, question: str, result: dict | None) -> str | None:
    """The computed result if a finished answer states the opposite, None if it fits."""
    if not result:
        return None
    plain = re.sub(r"[*_„“\"]", "", text)
    verdicts = re.findall(r"Ergebnis:?\s*(Ja|Nein)\b", plain) or re.findall(r"\A\s*(Ja|Nein)\b", plain)
    end = re.split(r"Ergebnis:?", plain)[-1][:400]
    if result["kind"] == "age":
        bad, good = r"(?<!nicht )(?<!nicht als )\bzu alt\b|(?<!nicht )\bälter als\b|überschreitet|überschritten|übersteigt|älter als erlaubt", r"\bnicht (?:als )?zu alt\b|\bnoch (?:verwendbar|gültig)"
        asked_bad = re.search(r"\bzu alt\b", question, re.I)
    else:
        bad, good = r"(?<!nicht )\b(?:verspätet|zu spät|abgelaufen|verfristet|verstrichen)\b|nicht mehr", r"\b(?:noch|nicht verspätet|rechtzeitig|gewahrt)\b"
        asked_bad = re.search(r"\b(?:verspätet|zu spät|abgelaufen|verfristet|versäumt)\b", question, re.I)
    says_bad, says_good = re.search(bad, end, re.I), re.search(good, end, re.I)
    claims = verdicts[-1:] == (["Ja"] if asked_bad else ["Nein"])  # the verdict says: too old, late
    if result["late"]:
        wrong = not says_bad and (says_good or verdicts and not claims)
    else:
        wrong = claims and re.search(bad, plain, re.I) and not says_good
    return result["text"] if wrong else None
