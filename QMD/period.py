"""Which days can a question mean? The wording of the day a procedure was started applies to all of it (§ 376 BVergG 2018)."""
from __future__ import annotations

import calendar
import datetime
import re

IN_FORCE = datetime.date(2018, 8, 21)  # the BVergG 2018; earlier procedures follow the BVergG 2006
MONTHS = {"jänner": 1, "januar": 1, "feber": 2, "februar": 2, "märz": 3, "april": 4, "mai": 5, "juni": 6, "juli": 7, "august": 8,
          "september": 9, "oktober": 10, "november": 11, "dezember": 12}
NAMES = "|".join(MONTHS)
YEAR = r"(?P<y>20[012]\d)"
MENTION = re.compile(rf"""(?<![/\d.])(?:
    (?P<d>\d{{1,2}})\.\s*(?:(?P<m>\d{{1,2}})\.|(?P<mn>{NAMES}))\s*{YEAR}
  | (?P<iso>20[012]\d-\d\d-\d\d)
  | (?:(?P<part>Anfang|Mitte|Ende)\s+)?(?P<mn2>{NAMES})\s+{YEAR.replace("<y>", "<y2>")}
  | (?P<m3>0?[1-9]|1[0-2])/{YEAR.replace("<y>", "<y3>")}
  | (?:(?P<part4>Anfang|Mitte|Ende)\s+)?{YEAR.replace("<y>", "<y4>")}(?!\d|\s*(?:Euro|EUR|€|Stück)|[/-]\d)
  | (?P<last>(?:voriges|vergangenes|letztes|im\ (?:vorigen|vergangenen|letzten))\ Jahr)
  )""", re.I | re.X)
NOT_A_DATE = r"\b(?:bverg\w*|\w*gesetz\w*(?: konzessionen)?|\w*verordnung|(?-i:\w+G)|ÖNORM[^,.?;]*?)\s*(?:19|20)\d\d\b"
DECISION = r"VwGH|VfGH|OGH|\w*gerichtshof|\burteil|erkenntnis|rechtsprechung|\bentschied|\bentscheidung(?:en)? (?:des|der) \w*gericht"
STARTED = r"eingeleitet|einleit|gestartet|begonnen|bekannt ?gemacht|bekanntmachung|ausgeschrieben|ausschreibung"


def span(m: re.Match) -> tuple[datetime.date, datetime.date] | None:
    try:
        if m["iso"]:
            return (datetime.date.fromisoformat(m["iso"]),) * 2
        if m["d"]:
            return (datetime.date(int(m["y"]), int(m["m"] or MONTHS[m["mn"].lower()]), int(m["d"])),) * 2
    except ValueError:  # 31.2.
        return None
    if m["last"] or m["y4"]:
        year = int(m["y4"]) if m["y4"] else datetime.date.today().year - 1
        first, last = {"anfang": (1, 2), "mitte": (5, 8), "ende": (11, 12)}.get((m["part4"] or "").lower(), (1, 12))
        return datetime.date(year, first, 1), datetime.date(year, last, calendar.monthrange(year, last)[1])
    year, month = int(m["y2"] or m["y3"]), MONTHS[m["mn2"].lower()] if m["mn2"] else int(m["m3"])
    return datetime.date(year, month, 1), datetime.date(year, month, calendar.monthrange(year, month)[1])


def period(question: str) -> tuple[datetime.date, datetime.date] | None:
    """First and last day the question can mean: today without a date, None before this law was in force.

    The year of a court decision or in a law's name says nothing about the procedure.
    """
    today, one = datetime.date.today(), datetime.timedelta(days=1)
    text = re.sub(NOT_A_DATE, "", question, flags=re.I)
    text = re.sub(rf"\b({NAMES})(?=\s+(?:und|bis|auf|oder)\s+(?:{NAMES})\s+(20[012]\d))", r"\1 \2", text, flags=re.I)  # "Februar und März 2026"
    if re.search(DECISION, question, re.I):
        return today, today
    found = []
    for m in MENTION.finditer(text):
        if not (days := span(m)):
            continue
        before = text[max(0, m.start() - 25):m.start()]
        if re.search(r"\bvor(?: dem| der)?(?: Jahr)?\s*$", before, re.I):
            days = (days[0] - one,) * 2
        elif re.search(r"\bnach(?: dem| der)?(?: Jahr)?\s*$", before, re.I):
            days = (days[1] + one,) * 2
        elif re.search(r"\bbis(?: zum)?\s*$", before, re.I):
            days = (days[1],) * 2
        clause = re.split(r"[,;.?!]\s|\bund\b", text[:m.start()])[-1] + re.split(r"[,;?!]|\.\s|\bund\b", text[m.end():])[0]
        found.append((days, bool(re.search(STARTED, clause, re.I))))
    if not found:
        return today, today
    chosen = [d for d, started in found if started] or [d for d, _ in found]
    if re.search(r"\b(?:und|zu|gegenüber|mit|als) (?:heute|jetzt)\b", text, re.I):
        chosen.append((today, today))
    first, last = min(d[0] for d in chosen), max(d[1] for d in chosen)
    return None if last < IN_FORCE else (max(first, IN_FORCE), last)
