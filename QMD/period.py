"""Which days can a question mean? The wording of the day a procedure was started applies to all of it (§ 376 BVergG 2018)."""
from __future__ import annotations

import calendar
import datetime
import re

from words import WORDS

IN_FORCE = datetime.date(2018, 8, 21)  # the BVergG 2018; earlier procedures follow the BVergG 2006
MONTHS = {"jänner": 1, "januar": 1, "feber": 2, "februar": 2, "märz": 3, "april": 4, "mai": 5, "juni": 6, "juli": 7, "august": 8,
          "september": 9, "oktober": 10, "november": 11, "dezember": 12}
NAMES = "|".join(MONTHS)
YEAR = r"(?P<y>20[012]\d)"
ORDER = {"1": 1, "2": 2, "3": 3, "4": 4, "erste": 1, "zweite": 2, "dritte": 3, "vierte": 4}
PAST = r"(?:vorige|vergangene|letzte)[snm]?"
MENTION = re.compile(rf"""(?<![/\d.])(?:
    (?:\bQ(?P<q>[1-4])\b|\b(?:(?P<qn>[1-4])\.|(?P<qw>erste|zweite|dritte|vierte)[sn]?)\s*(?P<half>Quartal|Halbjahr)s?)\s*(?:/|\bdes\ Jahres\b|\bvon\b)?\s*{YEAR.replace("<y>", "<y5>")}
  | \bvor\ (?:etwa\ |ca\.\ |rund\ |über\ |fast\ )?(?P<ago>\d{{1,3}}|[a-zäöüß]+)\ (?P<unit>Tag|Woche|Monat|Jahr)(?:en|n)?\b(?!\s+(?:vor|nach)\b)
  | (?:(?P<part6>Anfang|Mitte|Ende)\s+)?(?:(?P<before_last>(?:\bim\ )?\bvorletzte[snm]?\ Jahr(?:es)?)|(?P<last>(?:\bim\ )?\b{PAST}\ Jahr(?:es)?|\b(?:im|aus\ dem|vom)\ Vorjahr\b))\b
  | \b{PAST}\ (?P<mn7>{NAMES})\b(?!\s+20\d\d)
  |     (?P<d>\d{{1,2}})\.\s*(?:(?P<m>\d{{1,2}})\.|(?P<mn>{NAMES}))\s*{YEAR}
  | (?P<iso>20[012]\d-\d\d-\d\d)
  | (?:(?P<part>Anfang|Mitte|Ende)\s+)?(?P<mn2>{NAMES})\s+{YEAR.replace("<y>", "<y2>")}
  | (?P<m3>0?[1-9]|1[0-2])/{YEAR.replace("<y>", "<y3>")}
  | (?:(?P<part4>Anfang|Mitte|Ende)\s+)?{YEAR.replace("<y>", "<y4>")}(?!\d|\s*(?:Euro|EUR|€|Stück)|[/-]\d)
  )""", re.I | re.X)
NOT_A_DATE = r"\b(?:bverg\w*|\w*gesetz\w*(?: konzessionen)?|\w*verordnung|(?-i:\w+G)|ÖNORM[^,.?;]*?)\s*(?:19|20)\d\d\b"
DECISION = r"VwGH|VfGH|OGH|\w*gerichtshof|\burteil|erkenntnis|rechtsprechung|\bentschied|\bentscheidung(?:en)? (?:des|der) \w*gericht"
AWARDED = r"eingeleitet|gestartet|begonnen|ausgeschrieben|bekannt ?gemacht|vergeben|vergab|beauftragt|beschafft|gekauft"
BOUGHT = r"\b(?:hat|habe|haben|hatten?)\b[^.?!]*\b(?:gekauft|vergeben|beauftragt|beschafft|bestellt|angeschafft|besorgt|saniert|gebaut|errichtet)\b"
LEARNED = r"erfahren|mitgekriegt|mitbekommen|gehört|erhalten|bekommen|mitgeteilt|weiß|wissen|wusste|informiert|verständigt"
STARTED = r"eingeleitet|einleit|gestartet|begonnen|bekannt ?gemacht|bekanntmachung|ausgeschrieben|ausschreibung"

NOW = (r"\b(?:jetzt|nun|heuer|dieses jahr|aktuell)\b[^.?!]*\b{0}\b|\b{0}\b[^.?!]*\b(?:jetzt|nun|heuer|dieses jahr|aktuell)\b").format(r"(?:will|wollen|möchten?|brauch\w*|benötig\w*|plan(?:t|en))")


def month_span(year: int, first: int, last: int) -> tuple[datetime.date, datetime.date]:
    return datetime.date(year, first, 1), datetime.date(year, last, calendar.monthrange(year, last)[1])


def ago(m: re.Match) -> tuple[datetime.date, datetime.date] | None:
    """ "vor zwei Jahren" is rarely exact, so half a unit on either side counts too."""
    today, word = datetime.date.today(), m["ago"].lower()
    count = int(word) if word.isdigit() else WORDS["numbers"].get(word) or WORDS["numbers"].get(re.sub(r"e[nrsm]?$", "", word))
    if not count:
        return None
    unit = m["unit"].lower()
    if unit in ("jahr", "monat"):
        months = today.year * 12 + today.month - 1 - count * (12 if unit == "jahr" else 1)
        year, month = months // 12, months % 12 + 1
        middle = datetime.date(year, month, min(today.day, calendar.monthrange(year, month)[1]))
    else:
        middle = today - datetime.timedelta(days=count * (7 if unit == "woche" else 1))
    margin = datetime.timedelta(days={"jahr": 183, "monat": 15, "woche": 3, "tag": 0}[unit])
    return middle - margin, min(middle + margin, today)


def span(m: re.Match) -> tuple[datetime.date, datetime.date] | None:
    try:
        if m["iso"]:
            return (datetime.date.fromisoformat(m["iso"]),) * 2
        if m["d"]:
            return (datetime.date(int(m["y"]), int(m["m"] or MONTHS[m["mn"].lower()]), int(m["d"])),) * 2
    except ValueError:  # 31.2.
        return None
    if m["y5"]:
        size = 6 if (m["half"] or "").lower() == "halbjahr" else 3
        end = size * int(m["q"] or m["qn"] or ORDER[m["qw"].lower()])
        return month_span(int(m["y5"]), end - size + 1, end) if end <= 12 else None
    if m["ago"]:
        return ago(m)
    today = datetime.date.today()
    if m["mn7"]:  # "letzten Februar": the latest one that is over
        month = MONTHS[m["mn7"].lower()]
        return month_span(today.year - (month >= today.month), month, month)
    if m["last"] or m["before_last"] or m["y4"]:
        year = int(m["y4"]) if m["y4"] else today.year - (2 if m["before_last"] else 1)
        first, last = {"anfang": (1, 2), "mitte": (5, 8), "ende": (11, 12)}.get((m["part4"] or m["part6"] or "").lower(), (1, 12))
        return month_span(year, first, last)
    year, month = int(m["y2"] or m["y3"]), MONTHS[m["mn2"].lower()] if m["mn2"] else int(m["m3"])
    return month_span(year, month, month)


def period(question: str) -> tuple[datetime.date, datetime.date] | None:
    """First and last day the question can mean: today without a date, None before this law was in force.

    The year of a court decision or in a law's name says nothing about the procedure.
    """
    today, one = datetime.date.today(), datetime.timedelta(days=1)
    text = re.sub(NOT_A_DATE, "", question, flags=re.I)
    text = re.sub(rf"\b({NAMES})(?=\s+(?:und|bis|auf|oder)\s+(?:{NAMES})\s+(20[012]\d))", r"\1 \2", text, flags=re.I)  # "Februar und März 2026"
    text = re.sub(r"\b(Q[1-4])(?=\s*(?:und|bis|oder|-|–)\s*Q[1-4]\s*/?\s*(20[012]\d))", r"\1 \2", text)  # "Q1 und Q2 2026"
    if re.search(DECISION, question, re.I):
        return today, today
    found, last_date = [], 0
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
        if m["ago"] and (not re.search(rf"\b(?:{AWARDED})", clause, re.I) or re.search(LEARNED, clause, re.I)):
            continue  # "vor drei Wochen erfahren" says nothing about the procedure
        last_date = m.end()
        found.append((days, bool(re.search(STARTED, clause, re.I))))
    if not found:
        return today, today
    if not re.search(STARTED, text, re.I) and re.search(NOW, text[last_date:], re.I) and re.search(BOUGHT, text[:last_date + 200], re.I):
        return today, today  # "hat 2024 eine Software gekauft. Jetzt will sie Bildschirme": the date belongs to the earlier purchase
    chosen = [d for d, started in found if started] or [d for d, _ in found]
    if re.search(r"\b(?:und|zu|gegenüber|mit|als) (?:heute|jetzt)\b", text, re.I):
        chosen.append((today, today))
    first, last = min(d[0] for d in chosen), max(d[1] for d in chosen)
    return None if last < IN_FORCE else (max(first, IN_FORCE), last)
