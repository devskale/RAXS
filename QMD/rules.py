"""Thresholds and direct award limits decided by rules: the model explains the result, it does not calculate it.

All amounts are read from the law (amounts.py). What the question leaves open is answered for every case.
"""
from __future__ import annotations

import datetime
import functools
import itertools
import re

import details
from amounts import UnreadableLaw, current, facts, first, former, regulation, regulations, resolve_references, section, thresholds_12, versions
from period import IN_FORCE, period
from words import WORDS, either

KINDS = {kind: "|".join(patterns) for kind, patterns in WORDS["contract_kinds"].items()}
LABELS = {"works": "Bauauftrag", "goods": "Liefer- oder Dienstleistungsauftrag", "annex16": "besondere Dienstleistung nach Anhang XVI"}
CENTRAL, OTHER = either("central_authorities"), either("other_authorities", whole=True)
MAYBE_ANNEX16, TOPIC, SMALL = either("maybe_annex16"), either("award_topic"), WORDS["numbers"]
GAP = r"[ .\u00a0\u202f’']"  # between thousands
NUMBER = rf"(?<![\d.,])(?:\d{{1,3}}(?:{GAP}\d{{3}})+(?:,\d{{1,2}})?|\d+(?:,\d+)?)(?![\d’']|[.,]\d)"  # never starts or ends inside a number
FACTORS = {"mrd": 1e9, "millia": 1e9, "mi": 1e6, "k": 1e3, "tsd": 1e3, "tau": 1e3, "t": 1e3}
FACTOR = r"(?:Mrd\b\.?|Milliarden?\b|Mio\b\.?|Millionen\b|Million\b|Tsd\b\.?|Tausend\b|k\b|k(?=€)|T(?=€|EUR))"
CURRENCY = r"(?:Euros?\b|EUR\b|€)"
AMOUNT = re.compile(rf"(?P<n>{NUMBER})(?:,-{{1,2}}|\.-|,–|,—)?\s*(?P<f>{FACTOR})?\s*{CURRENCY}"
                    rf"|{CURRENCY}\s*(?P<n2>{NUMBER})(?:,-{{1,2}}|\.-|,–|,—)?(?:\s*(?P<f2>{FACTOR}))?(?!\s*(?:{CURRENCY}|\d))"
                    r"|(?P<n3>(?<![\d.,])\d+(?:,\d+)?)\s*(?P<f3>k\b|Tsd\b\.?|tausend\b)", re.I)
RANGE = re.compile(rf"(?:zwischen\s+(?:{CURRENCY}\s*)?(?P<a>{NUMBER})\s*(?P<af>{FACTOR})?\s*(?P<ac>{CURRENCY})?\s+und"
                   rf"|(?:{CURRENCY}\s*)?(?P<b>{NUMBER})\s*(?P<bf>{FACTOR})?\s*(?P<bc>{CURRENCY})?\s*(?:bis(?: zu)?\b|-|–))\s*(?P<high>{AMOUNT.pattern.replace("?P<", "?P<h_")})", re.I)


def euro(number: float) -> str:
    """Cents only where there are any: 139 999,99 Euro must not be shown as 140 000 Euro."""
    cents = round(number * 100) % 100
    return (f"{number:,.2f}" if cents else f"{number:,.0f}").replace(",", " ").replace(".", ",") + " Euro"


def number_word(word: str) -> int | None:
    """ "hundertfünfzigtausend" -> 150000. """
    if "tausend" in word:
        left, right = word.split("tausend", 1)
        high, low = number_word(left) if left else 1, number_word(right) if right else 0
        return None if high is None or low is None else high * 1000 + low
    if "hundert" in word:
        left, right = word.split("hundert", 1)
        high, low = SMALL.get(left, 1 if not left else None), number_word(right) if right else 0
        return None if high is None or low is None else high * 100 + low
    if word in SMALL:
        return SMALL[word]
    ones, _, tens = word.partition("und")
    return SMALL[ones] + SMALL[tens] if ones in SMALL and tens in SMALL else None


def spelled_out(text: str) -> str:
    """Write number words in front of Euro as digits."""
    text = re.sub(rf"\bein(?:e[nrm]?)?(?=\s+(?:Million|Milliarde)\s+{CURRENCY})", "1", text, flags=re.I)
    return re.sub(rf"\b([a-zäöüß]+)(?=\s+(?:{FACTOR}\s*)?{CURRENCY})", lambda m: str(n) if (n := number_word(m[1].lower())) else m[0], text, flags=re.I)


def value_of(number: str, factor: str | None) -> float | None:
    """ "150.000,00" -> 150000.0. None for "150,000", which may be meant as 150 or as 150 000."""
    if not factor and re.search(r",\d{3,}$", number):
        return None
    scale = FACTORS[next(k for k in FACTORS if factor.lower().startswith(k))] if factor else 1
    return round(float(re.sub(GAP, "", number).replace(",", ".")) * scale, 2)


def written(value: float) -> str:
    return f"{value:.2f}".removesuffix(".00").replace(".", ",") + " Euro"


def normalised(text: str) -> str:
    """Every amount in the same form, so that the rules below need to know only one: "€ 150.000,00", "150k" -> "150000 Euro"."""
    def one(m: re.Match) -> str:
        number, factor = m["n"] or m["n2"] or m["n3"], m["f"] or m["f2"] or m["f3"]
        if m["n2"] and not factor and re.fullmatch(r"(?:19|20)\d\d", number):  # "in Euro 2026"
            return m[0]
        value = value_of(number, factor)
        return m[0] if value is None else written(value)
    return AMOUNT.sub(one, spelled_out(text))


def amounts_in(text: str) -> list[float]:
    return [float(n.replace(",", ".")) for n in re.findall(r"(?<![\d.,’'])(\d+(?:,\d{1,2})?) Euro\b", normalised(text))]


def ends_of_range(question: str) -> list[tuple[str, str]]:
    """The question once with the lower and once with the upper end of "zwischen 135 000 und 145 000 Euro", else as it is."""
    text = spelled_out(question)
    for m in RANGE.finditer(text):
        number, factor, currency = m["a"] or m["b"], m["af"] or m["bf"], m["ac"] or m["bc"]
        found = amounts_in(m["high"])
        if not found or not currency and not factor and re.fullmatch(r"(?:19|20)\d\d", number):
            continue
        low, high = value_of(number, factor or (None if currency else m["h_f"] or m["h_f2"] or m["h_f3"])), found[0]
        if low and high / 10 <= low < high:  # otherwise "Los 2 - 150 000 Euro"
            return [(text[:m.start()] + written(v) + text[m.end():], f"am {name} Ende der Spanne") for v, name in ((low, "unteren"), (high, "oberen"))]
    return [(question, "")]


ALL_PARTS = "Gesamtwert aller Teile, wenn sie zu einem Vorhaben gehören"
LOTS = {False: {"works": "§ 14 Abs. 4", "goods": "§ 15 Abs. 5 bzw. § 16 Abs. 6", "annex16": "§ 16 Abs. 6"},
        True: {"works": "§ 187 Abs. 4", "goods": "§ 188 Abs. 5 bzw. § 189 Abs. 6", "annex16": "§ 189 Abs. 6"}}


def lots_in(question: str) -> list[tuple[float, int]]:
    """(value, number of parts with it) for all parts if the question splits one purchase into parts, [] otherwise: "zwei Lose zu je ...", "zwei Aufträge zu 90 000 und 80 000 Euro"."""
    lower = normalised(question).lower()
    m = re.search(r"\b(\d+|zwei|drei|vier|fünf|sechs)\s+(?:gleich\w*\s+)?(?:aufträge|teile|tranchen|bestellungen|pakete|teillose|lose|gewerke)\w*,?\s*(?:zu|von|à|um|jede\w*)?\s*(?:um|zu)?\s*(?:je|jeweils)?", lower)
    values = amounts_in(lower)
    if not m or not values:
        return []
    parts = int(m[1]) if m[1].isdigit() else SMALL[m[1]]
    if len(values) == 1 and re.search(r"los|gewerk", m[0]) and not re.search(r"\bje\b|jeweils|\bjede", m[0]):
        return []  # one amount, but whether it is the total or the value of a part is open
    if len(values) == 1 or len(values) == 2 and abs(min(values) * parts - max(values)) < 1:
        return [(min(values), parts)] if parts else []
    return [(value, 1) for value in values] if len(values) == parts else []


def quantity_before_price(lower: str) -> bool:
    """ "200 Laptops zu 1500 Euro", but not "drei Laptops um insgesamt 1500 Euro" or "im Mai 2026 Möbel um 1500 Euro"."""
    for m in re.finditer(r"(?<![\d.,§] )(?<![\w.,])(\d+|[a-zäöüß]+)\s+(?!(?:monat|jahr|tag|woche|stunde|prozent|euro)\w*\b)[a-zäöüß][\w-]*\s+(?:zu|um|für|à)\s+(?=\d[\d,]* euro)", lower):
        count = int(m[1]) if m[1].isdigit() else SMALL.get(m[1])
        if count and count > 1 and not re.fullmatch(r"(?:19|20)\d\d", m[1]):
            return True
    return False


EARLIER = r"\b(?:hat|habe|haben|hatten?)\b[^.?!]*?\d euro\b[^.?!]*?\b(?:gekauft|vergeben|beauftragt|beschafft|bestellt|angeschafft)\b(?P<rest>.*)"


def adds_to_earlier(question: str) -> str:
    """The part about the earlier purchase, "" if there is none. "hat Laptops um 135 000 Euro gekauft und will jetzt noch Zubehör": the only amount belongs to the earlier purchase, the new one has none."""
    done = re.search(EARLIER, normalised(question).lower(), re.S)
    if not done or amounts_in(done["rest"]):
        return ""
    new = (re.search(r"\b(?:brauch|benötig)\w*\b.*\b(?:jetzt|nun|noch|dazu|weitere\w*|zusätzlich\w*)\b|\b(?:jetzt|nun|noch|dazu)\b.*\b(?:brauch|benötig)\w*"
                          r"|\b(?:will|wollen|möchten?|sollen?|dürfen|darf|können|kann)\b.*(?:\bnoch\b.*\bdazu\b|\bweitere\w*\b|\bzusätzlich\w*\b|\bnach(?:kauf|bestell)\w*|\b(?:jetzt|nun|noch)\b.*\b(?:kaufen|bestellen|beschaffen|anschaffen)\b)",
                          done["rest"], re.S))
    return normalised(question)[:done.start("rest")] if new else ""


VAT = r"(?:umsatzsteuer|ust|mwst|mehrwertsteuer)\b"


def vat_rate(lower: str) -> int | None:
    """The percentage that belongs to the VAT, not to a discount next to it."""
    found = re.search(rf"(\d+)\s*(?:%|prozent)(?:iger)?\s+(?:\w+\s+)?{VAT}", lower) or re.search(rf"(?:{VAT}|\bbrutto)\.?\s*(?:\(|von\s+|:\s*)?(\d+)\s*(?:%|prozent)(?!\s+(?:skonto|rabatt|nachlass))", lower)
    return int(found[1]) if found else None


def traded_in(lower: str, values: list[float]) -> tuple[float, str] | None:
    """Value of a purchase that is partly paid with an old thing, (0, "") if its value is missing, None if nothing is traded in.

    That the old thing counts as part of the price is an interpretation of "Gesamtwert" in § 13 Abs. 1, the law does not say it in these words."""
    if not re.search(r"\b(?:ein|um)?tausch(?:t|en|e)?\b|\bin zahlung\b|\binzahlung", lower):
        return None
    if re.search(r"\bdrauf|\baufzahl|\bzuzahl|\bzahl\w*\b[^.?!]*\bdazu\b", lower):
        return (sum(values), " + ".join(map(euro, values)) + ", das in Zahlung gegebene alte Stück ist Teil der Gegenleistung") if len(values) == 2 and re.search(r"\bwert\b|in zahlung", lower) else (0, "")
    if len(values) == 2 and re.search(rf"(?:\bneue\w*\s+[\w-]+|kaufpreis|listenpreis)\s+(?:kostet|beträgt|ist|von|um|zu)\s+{max(values):g}\b".replace(".", ","), lower):
        return max(values), f"voller Preis, ohne Abzug der {euro(min(values))} für das in Zahlung gegebene alte Stück"
    return (0, "") if len(values) == 2 else None


OPEN_END = (r"unbefristet|unbestimmte\w* (?:zeit|dauer)|ohne (?:feste\w* |bestimmte\w* )?(?:vertragsdauer|laufzeit|befristung|enddatum|ablaufdatum|ende\b)|bis auf weiteres"
            r"|\bkein(?:e[ns]?)? (?:ende\b|enddatum|laufzeit|befristung|vertragsdauer)|\b(?:ende|enddatum|laufzeit|vertragsdauer|dauer) (?:(?:ist|wurde|wird|steht|haben wir|noch) ){0,2}nicht (?:vereinbart|festgelegt|vorgesehen|bestimmt|fest\b)")


def months_in(lower: str) -> int | None:
    """The first time span in the question, in months."""
    for number, unit in re.findall(r"\b(\d+|[a-zäöüß]+)[\s-]*(monate?n?|jahre?n?)\b", lower):
        count = int(number) if number.isdigit() else SMALL.get(number) or SMALL.get(re.sub(r"e[nrsm]?$", "", number))
        if count and count < 100:  # not "2026 Jahr"
            return count * (12 if unit.startswith("jahr") else 1)
    adjective = re.search(r"\b(\d+|[a-zäöüß]+?)-?jährig", lower)  # "fünfjährigen Servicevertrag"
    count = adjective and (int(adjective[1]) if adjective[1].isdigit() else SMALL.get(adjective[1]))
    return count * 12 if count and count < 100 else None


BUYERS = r"(?:nachbar)?(?:gemeinden?|städten?|stadt|gemeindeverbände[n]?|bezirken?|ländern?|schulen?|universitäten?|krankenhäusern?|spitälern?)"


def bought_together(lower: str, values: list[float]) -> tuple[float, str] | None:
    """Value if several authorities buy together for the same amount each, (0, "") if their number is open, None if the question is about something else.

    "zwei Nachbargemeinden gemeinsam mit ihr Möbel um je 60 000 Euro" -> three buyers. That the total counts is an interpretation of § 13 Abs. 1."""
    each = re.search(r"\b(?:je|jeweils|jede[rs]?)\b[^.?!]*?\d euro", lower)
    if not each or not re.search(rf"\b{BUYERS}\b", lower):
        return None
    together = re.search(r"\bgemeinsam|\bzusammen\b|\bmiteinander\b", lower)
    if not together and (not re.search(rf"\b(?:auf|für) (?:jede|jeden)\b|\bjede\w* (?:{BUYERS} )?(?:zahlt|trägt|übernimmt)", lower) or re.search(r"unabhängig|getrennt|für sich|eigene\w*", lower)):
        return None
    quantity = re.search(r"\b(\d+|[a-zäöüß]+)\s+([\w-]+)\s+(?:(?:zu|um|für|von)\s+)?(?:je|jeweils|à)\s+\d", lower)
    if quantity and (quantity[1].isdigit() or quantity[1] in SMALL) and not re.fullmatch(BUYERS, quantity[2]):
        return None  # "gemeinsam 100 Laptops um je 1 500 Euro": the price of one laptop
    found = list(re.finditer(rf"\b(?:(\d+|[a-zäöüß]+)\s+)?((?:andere|weitere|benachbarte)[nr]?\s+)?({BUYERS})\b", lower))
    counted = [(int(m[1]) if m[1].isdigit() else SMALL[m[1]], m) for m in found if m[1] and (m[1].isdigit() or m[1] in SMALL and not m[1].startswith("ein"))]
    if not together or len(values) != 1 or len(counted) != 1 or re.search(r"jährlich|monatlich|(?:pro|je|im)\s+(?:jahr|monat)\b(?!\s+\d)", lower):
        return 0, ""
    count, m = counted[0]
    count += bool(m[2] or m[3].startswith("nachbar") or re.search(r"\bmit\s*$", lower[:m.start()]))  # and the one that asks
    return (count * values[0], f"{count} × {euro(values[0])}, gemeinsamer Einkauf von {count} Auftraggebern in einem Auftrag") if count > 1 else (0, "")


def by_role(question: str, *wanted: str) -> list[float]:
    """The amounts with these roles, in this order, if the model read the question (details.py) and these are all its amounts. [] otherwise."""
    roles = details.known(question).get("roles", [])
    found = {role: amount for role, amount in roles}
    return [found[w] for w in wanted] if len(roles) == len(wanted) and set(found) == set(wanted) and all(found.values()) else []


def without(question: str, amount: float) -> str:
    """The question in its normalised form without the first mention of this amount, for the rules that know one amount only."""
    return normalised(question).replace(written(amount), "", 1)


def value_by_role(question: str, general: str) -> tuple[float, str] | None:
    """Contract value where only the roles of the amounts tell it, (0, "") if they show that it is open, None if they say nothing more than the words."""
    lower = normalised(question).lower()
    if share := by_role(question, "je_auftraggeber"):
        count = details.known(question)["buyers"]
        if count == 1:
            return share[0], ""
        named = {int(w) if w.isdigit() else SMALL.get(w) for w in re.findall(r"\w+", lower)}
        if count < 1 or count > 2 and not {count, count - 1} & named:
            return 0, ""  # the number is not in the question
        return count * share[0], f"{count} × {euro(share[0])}, gemeinsamer Einkauf von {count} Auftraggebern in einem Auftrag ({general} Abs. 1)"
    if found := by_role(question, "altes_stueck", "aufzahlung"):
        return sum(found), f"{euro(found[1])} + {euro(found[0])}, das in Zahlung gegebene alte Stück ist Teil der Gegenleistung ({general} Abs. 1)"
    if (found := by_role(question, "altes_stueck", "preis")) and found[1] > found[0]:
        if not re.search(r"preis|\bkostet|\bliste\b", lower):
            return 0, ""  # the price, or what is paid on top of the old thing
        return found[1], f"voller Preis, ohne Abzug der {euro(found[0])} für das in Zahlung gegebene alte Stück ({general} Abs. 1)"
    for role in ("frueher", "frueher_laufend"):
        if (found := by_role(question, role, "preis")) and not details.known(question)["similar"] and not re.search(rf"{VAT}|\bbrutto\b", lower):
            return found[1], f"nur die neue Anschaffung, ohne die {euro(found[0])} aus dem früheren Auftrag ({general} Abs. 1)"
    return None


def contract_value(question: str, services: bool | None, sectors: bool = False) -> tuple[float, str] | None:
    """Estimated contract value and how it was derived (§§ 13, 15, 16, for sectors §§ 186, 188, 189), or None if the question leaves it open."""
    asked, question = question, normalised(question)
    values = amounts_in(question)
    if not values or not all(values):  # "0 Euro" is no contract value, probably misread
        return None
    if re.search(r"\b(?:unter|weniger als|mehr als)\s+\d[\d,]* Euro", question, re.I):
        return None  # only a bound ("über 150 000 Euro" also means "worth", so it counts)
    if cost_more(asked):
        return None  # the estimate before the award counts, not the later price: extra_note
    if adds_to_earlier(question):
        return None  # both may count together (§ 13), and the value of the new purchase is unknown
    general, goods, service = ("§ 186", "§ 188", "§ 189") if sectors else ("§ 13", "§ 15", "§ 16")

    def source(for_goods: str, for_services: str) -> str:
        return f"{service} {for_services}" if services else f"{goods} {for_goods}" if services is False else f"{goods} {for_goods} bzw. {service} {for_services}"

    if (read := value_by_role(asked, general)) is not None:
        return read if read[0] else None
    lower = re.sub(r"\bim jahre? (?:19|20)\d\d", "", question.lower())
    if not lots_in(question) and (joint := bought_together(lower, values)) is not None:
        return (joint[0], f"{joint[1]} ({general} Abs. 1)") if joint[0] else None
    months = months_in(lower)
    running = running_cost(asked)
    each_year = r"|jedes\s+jahr" if months or re.search(OPEN_END, lower) else ""  # "kauft jedes Jahr Streusalz": one purchase a year, no contract over several
    if (period := re.search(rf"monatlich|(?:im|pro|je|jeden)\s+monat|/\s*monat|jährlich|(?:im|pro|je)\s+jahr|/\s*jahr{each_year}", lower)) or running:
        yearly = bool(period) and ("jahr" in period[0] or "jähr" in period[0])
        monthly = values[0] / (12 if yearly else 1)
        open_end = re.search(OPEN_END, lower)
        if (months or open_end) and running:
            once, cost, yearly, _ = running
            count = 48 if open_end else months
            return once + cost * count / (12 if yearly else 1), f"{euro(once)} einmalig + laufende Kosten für {count} Monate, je {euro(cost)} pro {'Jahr' if yearly else 'Monat'} ({general} Abs. 1{f' und {service} Abs. 2 Z 2' if open_end else ''})"
        if len(values) != 1 or not (months or open_end):
            return None
        if services is None and not open_end and months > 48:
            return None  # services are capped at 48 months, supplies are not
        if open_end or services and months > 48:
            return monthly * 48, f"48 × {euro(monthly)} Monatsentgelt ({source('Abs. 1 Z 3', 'Abs. 2 Z 2')})"
        rest = " ohne Restwert, der bei Miete oder Leasing über zwölf Monate dazukommt" if not services and months > 12 else ""
        return monthly * months, f"{months} × {euro(monthly)} Monatsentgelt{rest} ({source('Abs. 1', 'Abs. 2 Z 1')})"
    if lots := lots_in(question):
        return sum(value * count for value, count in lots), f"{ALL_PARTS} ({general} Abs. 1 und 5)"
    if (trade := traded_in(lower, values)) is not None:
        return (trade[0], f"{trade[1]} ({general} Abs. 1)") if trade[0] else None
    if re.search(r"\blose?s?\b|teillos", lower):
        return None  # §§ 14 to 16 need all lots
    if re.search(r"\boption|verlänger", lower):
        return (sum(values), " + ".join(map(euro, values)) + f", Optionen und Verlängerungen zählen mit ({general} Abs. 1)") if len(values) == 2 else None
    if len(values) == 1 and (m := re.search(r"\b(\d+|[a-zäöüß]+)\s+[\w-]+\s+(?:(?:zu|um|für|von)\s+)?(?:je|jeweils|à)\s+[\d ]", lower)):
        count = int(m[1]) if m[1].isdigit() else SMALL.get(m[1])
        return (values[0] * count, f"{count} × {euro(values[0])} ({general} Abs. 1)") if count else None
    if re.search(r"\b(?:je|pro|per)\s+(?!jahr|monat|direkt)[a-zäöüß]+|\b(?:je|jeweils|à)\s+\d|stückpreis|einzelpreis|stundensatz|tagsatz", lower):
        return None  # a unit price without a quantity
    if len(values) == 1 and quantity_before_price(lower):
        return None  # "200 Laptops zu 1 500 Euro": the price of one or of all
    if by_role(asked, "je_stueck"):
        return None
    if len(values) == 2 and (net := re.search(r"\d\s*(?:euro|eur|€)\s+(?:netto|exkl\w*|ohne (?:ust|umsatzsteuer|mwst))", lower)):
        before = amounts_in(lower[:net.end()])
        return (before[-1], f"ohne Umsatzsteuer ({general} Abs. 1)") if before else None
    if len(values) != 1:
        return None
    if re.search(r"(?:inkl\w*|einschließlich|mit)\.?\s+(?:\d+\s*(?:%|prozent)(?:iger)?\s+)?(?:umsatzsteuer|ust|mwst|mehrwertsteuer)|\bbrutto\b", lower):
        rate = vat_rate(lower)
        return (values[0] / (1 + rate / 100), f"ohne {rate} % Umsatzsteuer ({general} Abs. 1)") if rate else None
    return values[0], ""


def paragraph(name: str, absatz: str, day: datetime.date) -> str:
    text = resolve_references(current(section(name, day), day), thresholds_12(day))
    return first(rf"^\({absatz}\) .*$", text, f"{name} Abs. {absatz}") if absatz else text  # some sections have no numbered Absätze


@functools.lru_cache(maxsize=32)
def limits(sectors: bool, day: datetime.date) -> dict:
    """{"threshold": {kind: amount}, "direct": ..., "announced": ...}. Direct award limits must stay below, Anhang XVI: up to."""
    def item(name: str, absatz: str, marker: str) -> float:
        text = paragraph(name, absatz, day)
        found = re.search(marker, text)  # until 28.2.2026 one amount applied to every kind of contract
        amounts = amounts_in(text[found.start() if found else 0:])
        if not amounts or amounts[0] < 10_000:  # no limit was ever that low, so it is misread
            raise UnreadableLaw(f"{name}{f' Abs. {absatz}' if absatz else ''}: Betrag „{marker}“ am {day} nicht lesbar")
        return amounts[0]
    closed = {"works": item("§ 43", "", "geschätzte Auftragswert")}
    if former("§ 43", day):
        closed["goods"] = item("§ 43", "", "bei Liefer-")
    if sectors:
        return {"threshold": {"annex16": item("§ 185", "1", "gemäß Anhang XVI"), "goods": item("§ 185", "1", "bei Lieferaufträgen"),
                              "works": item("§ 185", "1", "bei Bauaufträgen")},
                "direct": {"works": item("§ 213", "2", "bei Bauaufträgen"), "goods": item("§ 213", "2", "bei Liefer-"),
                           "annex16": item("§ 312", "6", "gemäß § 213")},
                "announced": {"works": item("§ 214", "2", "bei Bauaufträgen"), "goods": item("§ 214", "2", "bei Liefer-"),
                              "annex16": item("§ 312", "6", "gemäß § 214")}}
    t = {k: float(v.replace(" ", "")) for k, v in thresholds_12(day).items()}
    if set(t) != set("1234"):
        raise UnreadableLaw(f"§ 12 Abs. 1: nicht alle vier Schwellenwerte am {day} lesbar")
    return {"threshold": {"annex16": t["2"], "central": t["1"], "goods": t["3"], "works": t["4"]},
            "direct": {"works": item("§ 46", "2", "bei Bauaufträgen"), "goods": item("§ 46", "2", "bei Liefer-"),
                       "annex16": item("§ 151", "6", "gemäß § 46")},
            "closed": closed,
            "announced": {"works": item("§ 47", "2", "bei Bauaufträgen"), "goods": item("§ 47", "2", "bei Liefer-"),
                          "annex16": item("§ 151", "6", "gemäß § 47")}}


SOURCES = {False: {"threshold": {"works": "§ 12 Abs. 1 Z 4", "central": "§ 12 Abs. 1 Z 1", "goods": "§ 12 Abs. 1 Z 3", "annex16": "§ 12 Abs. 1 Z 2"},
                   "direct": {"works": "§ 46 Abs. 2 Z 1", "goods": "§ 46 Abs. 2 Z 2", "annex16": "§ 151 Abs. 6"},
                   "announced": {"works": "§ 47 Abs. 2 Z 2", "goods": "§ 47 Abs. 2 Z 1", "annex16": "§ 151 Abs. 6"}},
           True: {"threshold": {"works": "§ 185 Abs. 1 Z 3", "goods": "§ 185 Abs. 1 Z 2", "annex16": "§ 185 Abs. 1 Z 1"},
                  "direct": {"works": "§ 213 Abs. 2 Z 1", "goods": "§ 213 Abs. 2 Z 2", "annex16": "§ 312 Abs. 6"},
                  "announced": {"works": "§ 214 Abs. 2 Z 2", "goods": "§ 214 Abs. 2 Z 1", "annex16": "§ 312 Abs. 6"}}}


def sources(sectors: bool, day: datetime.date) -> dict:
    """Where the amounts of this day stand. The former §§ 46 and 213 had no Ziffern, and regulations replaced amounts."""
    result = {k: dict(v) for k, v in SOURCES[sectors].items()}
    for kind, name in (("direct", "§ 213" if sectors else "§ 46"), ("announced", "§ 214" if sectors else "§ 47")):
        applied = regulation(name, day) if former(name, day) else None
        for group in ("works", "goods"):
            if kind == "direct" and former(name, day):
                result[kind][group] = f"{name} Abs. 2"
            if applied and (kind == "direct" or group == "goods"):
                result[kind][group] += f" in Verbindung mit der {applied['name']}"
    return result


@functools.lru_cache(maxsize=2)
def history(sectors: bool) -> list[tuple[datetime.date, datetime.date | None, dict]]:
    """Every period with the same limits: (first day, last day or None, limits)."""
    one, days = datetime.timedelta(days=1), {IN_FORCE}
    for name in ("§ 12", "§ 43", "§ 46", "§ 47", "§ 151", "§ 185", "§ 213", "§ 214", "§ 312"):
        days |= {datetime.date.fromisoformat(v["to"]) + one for v in versions().get(name, [])}
        days |= {datetime.date(int(y), int(m), int(d)) for d, m, y in re.findall(r"\bab (\d+)\.(\d+)\.(\d{4}): [\d ]+ Euro", section(name))}
    for r in regulations():
        days |= {datetime.date.fromisoformat(r["from"]), datetime.date.fromisoformat(r["to"]) + one}
    result: list = []
    for day in sorted(d for d in days if d >= IN_FORCE):
        found = limits(sectors, day)
        if not result or result[-1][2] != found:
            if result:
                result[-1] = (result[-1][0], day - one, result[-1][2])
            result.append((day, None, found))
    return result


@functools.cache
def problem() -> str:
    """Why the amounts cannot be read from the law, "" if they can. Tried for every period, so a new wording shows up at once.

    Then no rule decides, and the answer has to say so: a limit guessed by the model would look just as certain.
    """
    try:
        for sectors in (False, True):
            history(sectors)
        facts()
    except UnreadableLaw as e:
        return str(e)
    return ""


def in_period(first: datetime.date, last: datetime.date, sectors: bool) -> list[tuple[datetime.date, datetime.date | None, dict]]:
    return [h for h in history(sectors) if h[0] <= last and (h[1] is None or h[1] >= first)]


def period_name(first: datetime.date, last: datetime.date | None) -> str:
    show = lambda d: f"{d.day}.{d.month}.{d.year}"  # noqa: E731
    return f"ab {show(first)}" if last is None else f"bis {show(last)}" if first == IN_FORCE else f"vom {show(first)} bis {show(last)}"


def limits_text(question: str, sectors: bool | None = None) -> str:
    """Thresholds and direct award limits of every wording the question can mean, "" if it is only about today."""
    start, end = period(question) or (None, None)
    if not start or start == end == datetime.date.today() or problem():
        return ""
    sectors = bool(re.search(r"sektor", question, re.I)) if sectors is None else sectors
    lines = []
    for start, end, limit in in_period(start, end, sectors):
        source = sources(sectors, start)
        names = LABELS | {"central": "Liefer- oder Dienstleistungsauftrag der in Anhang III genannten Auftraggeber, etwa der Bundesministerien"}
        parts = ["Schwellenwerte (Oberschwellenbereich ab): " + ", ".join(f"{names[g]} {euro(v)} ({source['threshold'][g]})" for g, v in limit["threshold"].items())]
        parts += [f"{name}: " + ", ".join(f"{LABELS[g]} {'bis' if g == 'annex16' else 'unter'} {euro(v)} ({source[k][g]})" for g, v in limit[k].items())
                 for k, name in (("direct", "Direktvergabe"), ("announced", "Direktvergabe mit vorheriger Bekanntmachung"))]
        if "closed" in limit:
            parts.append("Nicht offenes Verfahren ohne vorherige Bekanntmachung (§ 43): " + ", ".join(f"{LABELS[g]} unter {euro(v)}" for g, v in limit["closed"].items()))
        lines.append(f"- Verfahren eingeleitet {period_name(start, end)}: " + ". ".join(parts) + ".")
    return "\n".join(lines)


def day_of(question: str) -> datetime.date:
    """Day whose wording is shown: the last one the question can mean."""
    found = period(question)
    return found[1] if found else datetime.date.today()


def decide(question: str, sectors: bool | None = None) -> list[dict]:
    """One result per case that fits the question, or [] if it is not about one contract value. A range is decided at both ends."""
    if problem():
        return []
    ends = [(decide_value(text, sectors), end) for text, end in ends_of_range(question)]
    return [r | {"condition": ", ".join(filter(None, (end, r["condition"])))} for results, end in ends for r in results]


def decide_value(question: str, sectors: bool | None) -> list[dict]:
    if not re.search(TOPIC, question, re.I) or re.search(r"gebühr|umsatz(?!steuer)|strafe|\bverk(?:auf|äuf)\w*", question, re.I):
        return []
    sectors = bool(re.search(r"sektor", question, re.I)) if sectors is None else sectors
    kinds = [k for k, pattern in KINDS.items() if re.search(pattern, question, re.I)]
    if not kinds and traded_in(normalised(question).lower(), amounts_in(question)):
        kinds = ["supplies"]
    estimate = contract_value(question, services=True if "services" in kinds else False if kinds else None, sectors=sectors)
    if not estimate:
        return []
    (value, derivation), asked = estimate, period(question)
    lots = {value for value, _ in lots_in(question)} if derivation.startswith(ALL_PARTS) else set()
    lot = max(lots, default=None)
    value = round(value, 2)
    if not asked:  # before this law
        return []
    if re.search(r"Anhang XVI\b|besondere\w* Dienstleistung|soziale\w* Dienstleistung", question, re.I):
        groups = ["annex16"]
    elif kinds == ["works"]:
        groups = ["works"]
    elif kinds and "works" not in kinds:
        groups = ["goods"]
    else:
        groups = ["works", "goods"]
    if "goods" in groups and re.search(MAYBE_ANNEX16, question, re.I):
        groups.append("annex16")
    results, dated = [], asked != (datetime.date.today(),) * 2
    for (start, end, limit), group in itertools.product(in_period(*asked, sectors), groups):
        source = sources(sectors, start)
        cases = [(group, "falls die Leistung in Anhang XVI genannt ist" if group == "annex16" and "goods" in groups else
                  "falls die Leistung nicht in Anhang XVI genannt ist" if group == "goods" and "annex16" in groups else "")]
        if group == "goods" and not sectors:
            central = ("central", "Auftraggeber in Anhang III genannt")
            other = ("goods", "Auftraggeber nicht in Anhang III genannt")
            defence = re.search(r"landesverteidigung|bundesheer", question, re.I)  # Anhang IV decides there
            general = cases[0][1]
            is_central, is_other = re.search(CENTRAL, question, re.I), re.search(OTHER, question, re.I)
            cases = [central, other] if defence or bool(is_central) == bool(is_other) else [central] if is_central else [other]
            if general:
                cases = [(k, f"{c}, {general}") for k, c in cases]
        for case, condition in cases:
            if dated and (len(in_period(*asked, sectors)) > 1 or end):
                condition = ", ".join(filter(None, (f"Verfahren eingeleitet {period_name(start, end)}", condition)))
            below = (lambda a, b: a <= b) if group == "annex16" else (lambda a, b: a < b)
            results.append({
                "value": value, "derivation": derivation, "contract": LABELS[group], "condition": condition, "sectors": sectors,
                "above_threshold": value >= limit["threshold"][case], "threshold": limit["threshold"][case], "threshold_source": source["threshold"][case],
                "direct_award": below(value, limit["direct"][group]), "direct_limit": limit["direct"][group], "direct_source": source["direct"][group],
                "announced_award": below(value, limit["announced"][group]), "announced_limit": limit["announced"][group],
                "announced_source": source["announced"][group]})
            if group != "annex16" and results[-1]["direct_award"] and (offers := three_offers(sectors, start)):
                results[-1] |= {"offers_above": offers[0], "offers_source": offers[1]}
            if not sectors and re.search(r"nicht[ -]offen|welche\w* verfahren|verfahrensart", question, re.I):
                results[-1] |= {"closed_works_only": True} if group == "goods" and group not in limit["closed"] else {} if group == "annex16" else {"closed_award": value < limit["closed"][group], "closed_limit": limit["closed"][group], "closed_source": "§ 43"}
    if lot is None:
        return results
    both = []
    for r in results:  # below the threshold, the value of the single lot decides on the procedure, not the total
        if r["above_threshold"]:
            both.append(r)
            continue
        group = next(g for g in groups if LABELS[g] == r["contract"])
        below = (lambda a, b: a <= b) if group == "annex16" else (lambda a, b: a < b)
        single = {k: v for k, v in r.items() if not k.startswith("offers")} | {
            "lot": lot, "direct_award": below(lot, r["direct_limit"]), "announced_award": below(lot, r["announced_limit"]),
            "condition": ", ".join(filter(None, (r["condition"], f"falls es Lose sind, die je für sich vergeben werden: Für die Wahl des Verfahrens zählt dann das einzelne Los mit {'höchstens ' if len(lots) > 1 else ''}{euro(lot)}, {LOTS[sectors][group]}")))}
        if "closed_award" in r:
            single["closed_award"] = lot < r["closed_limit"]
        if group != "annex16" and single["direct_award"] and (offers := three_offers(sectors, asked[1])):
            single |= {"offers_above": offers[0], "offers_source": offers[1]}
        both += [single, r | {"condition": ", ".join(filter(None, (r["condition"], "falls es ein einziger Auftrag ist, der nur zum Schein geteilt wird")))}]
    return both


def three_offers(sectors: bool, day: datetime.date) -> tuple[float, str] | None:
    """(amount, source): above it, a direct award needs an effort to get three offers. None if this wording has no such rule."""
    name = "§ 213" if sectors else "§ 46"
    rule = re.search(r"^\((\d+)\) Übersteigt der geschätzte Auftragswert [^,]+, hat sich .{0,80}zumindest drei Angeboten oder unverbindlichen Preisauskünften", current(section(name, day), day), re.M)
    return (amounts_in(rule[0])[0], f"{name} Abs. {rule[1]}") if rule else None


def required_sections(question: str, sectors: bool | None = None, review: bool = False) -> list[str]:
    """Sections an answer to this question cannot do without, whatever the search finds. `review`: see plan.py."""
    sectors = bool(re.search(r"sektor", question, re.I)) if sectors is None else sectors
    kinds = [k for k, pattern in KINDS.items() if re.search(pattern, question, re.I)]
    names = []
    if decided := decide(question, sectors):  # where the contract value comes from
        names += re.findall(r"§ \d+", decided[0]["derivation"] + " ".join(r["condition"] for r in decided if "lot" in r))
        names += dict.fromkeys(r["direct_source"].split(" Abs.")[0] for r in decided)
        if not decided[0]["sectors"] and re.search(r"welche\w* verfahren|verfahrensart", question, re.I):
            names += ["§ 43", "§ 44"]
    if single_lot_note(question, sectors):
        names.append("§ 213" if sectors else "§ 46")
    if adds_to_earlier(question) and re.search(TOPIC, question, re.I):
        names += ["§ 186", "§ 213"] if sectors else ["§ 13", "§ 46"]
    if extra_note(question, sectors):
        names += ["§ 186", "§ 213", "§ 365"] if sectors else ["§ 13", "§ 46", "§ 365"]
    if again_note(question, sectors):
        by_kind = {"supplies": "§ 188", "services": "§ 189"} if sectors else {"supplies": "§ 15", "services": "§ 16"}
        names += ["§ 186" if sectors else "§ 13", *(by_kind[k] for k in kinds or by_kind if k in by_kind), "§ 213" if sectors else "§ 46"]
    if found := area_for_deadline(question, sectors):
        offers = not re.search(r"teilnahme|bewerbung", question, re.I)  # names of the sections: test_rules.py
        above, below = ("§ 243" if offers else "§ 242", "§ 247") if sectors else (("§ 71", "§ 76") if offers else ("§ 70", "§ 75"))
        names += [found[0]["threshold_source"].split(" Abs.")[0], *dict.fromkeys(above if r["above_threshold"] else below for r in found)]
    if running_note(question, sectors):
        names += ["§ 186", "§ 189", "§ 213"] if sectors else ["§ 13", "§ 16", "§ 46"]
    if conflict_of_interest(question) or re.search(r"\bbefangen|\binteressens?konflikt", question, re.I):
        names.append("§ 199" if sectors else "§ 26")
    if (single_lot(question) or re.search(r"\b(?:teil)?lose?[sn]?\b(?! (?:werden|geht))", question, re.I)) and re.search(TOPIC, question, re.I):
        by_kind = {"works": "§ 187", "supplies": "§ 188", "services": "§ 189"} if sectors else {"works": "§ 14", "supplies": "§ 15", "services": "§ 16"}
        names += [by_kind[k] for k in kinds or by_kind]
    if re.search(r"sektorentätigkeit|\b(?:gilt|gelten|ist|sind|als)\b.*sektorenauftraggeber", question, re.I) and not re.search(r"\bwert|schwell|auftragswert|\d\s*(?:euro|€)", question, re.I):
        names += ["§ 168", *(f"§ {n}" for n in range(170, 176))]
    if review or re.search(r"nachprüf|anfecht|bekämpf|einstweilig|feststellungsantr|pauschalgebühr|vergabekontroll|verwaltungsgericht", question, re.I):
        names += ["§ 327", "§ 343"]  # who is covered, and the deadlines (ask.py drops § 343 where state law applies)
    if re.search("feststell", question, re.I) and re.search(r"zuschlag|vergeben|widerruf", question, re.I):
        names.append("§ 354")  # the deadline after the award
    return list(dict.fromkeys(names))


def as_text(results: list[dict]) -> str:
    lines = []
    for r in results:
        up_to = "bis" if "Anhang XVI" in r["contract"] else "unter"
        compare = lambda a, b: "kleiner als" if a < b else "gleich" if a == b else "größer als"  # noqa: E731
        lines.append(
            f"- {r['contract']}{', ' + r['condition'] if r['condition'] else ''}{', Sektorenauftraggeber' if r['sectors'] else ''}: "
            f"{euro(r['value'])} ist {compare(r['value'], r['threshold'])} der Schwellenwert {euro(r['threshold'])} ({r['threshold_source']}), "
            f"also {'Oberschwellenbereich' if r['above_threshold'] else 'Unterschwellenbereich'}. "
            f"Direktvergabe {'zulässig' if r['direct_award'] else 'nicht zulässig'} ({up_to} {euro(r['direct_limit'])}, {r['direct_source']}). "
            f"Direktvergabe mit vorheriger Bekanntmachung {'zulässig' if r['announced_award'] else 'nicht zulässig'} "
            f"({up_to} {euro(r['announced_limit'])}, {r['announced_source']})."
            + (f" Nicht offenes Verfahren ohne vorherige Bekanntmachung {'zulässig' if r['closed_award'] else 'nicht zulässig'} "
               f"(unter {euro(r['closed_limit'])}, § 43)." if "closed_award" in r else
               " Nicht offenes Verfahren ohne vorherige Bekanntmachung nicht zulässig (nur für Bauaufträge, § 43)." if "closed_works_only" in r else "")
            + (f" Um drei Angebote oder Preisauskünfte muss sich der Auftraggeber bei der Direktvergabe {'bemühen' if r.get('lot', r['value']) > r['offers_above'] else 'nicht bemühen'} "
               f"({euro(r.get('lot', r['value']))} ist {compare(r.get('lot', r['value']), r['offers_above'])} {euro(r['offers_above'])}, nötig nur über diesem Betrag, {r['offers_source']})." if "offers_above" in r else ""))
    derived = dict.fromkeys(f"Geschätzter Auftragswert: {euro(r['value'])}, nämlich {r['derivation']}." for r in results if r["derivation"])
    lines = [*derived, *lines]
    return "\n".join(lines)


DEADLINE = r"\b(?:mindest)?(?:angebots|teilnahme(?:antrags)?|bewerbungs)frist\w*|\bfrist\w* für (?:die |den )?(?:angebote?|teilnahmeantr[aä]ge?)\b"


def area_for_deadline(question: str, sectors: bool | None = None) -> list[dict]:
    """Above or below the threshold, for a question about the time for offers. `decide` does not see it as a question about an award."""
    if not re.search(DEADLINE, question, re.I) or decide(question, sectors):
        return []
    return decide(f"{question} Welcher Schwellenbereich?", sectors)


def area_note(question: str, sectors: bool | None = None) -> str:
    """The minimum times differ above and below the threshold, and the model compared the amount wrongly."""
    lines = []
    for r in area_for_deadline(question, sectors):
        lines.append(f"- {r['contract']}{', ' + r['condition'] if r['condition'] else ''}: {euro(r['value'])}, Schwellenwert {euro(r['threshold'])} ({r['threshold_source']}), "
                     + ("der Schwellenwert ist erreicht, also Oberschwellenbereich. Die Fristen für den Unterschwellenbereich gelten nicht." if r["above_threshold"]
                        else "der Schwellenwert ist nicht erreicht, also Unterschwellenbereich. Es gelten nur dessen Fristen, nicht die längeren des Oberschwellenbereichs."))
    return "\n".join(lines)


def other_procedures_note(question: str, sectors: bool | None = None) -> str:
    """Which procedures without a notice are left if a direct award is not or may not be allowed. Without it, answers recommend the one of § 43 for supplies too."""
    sectors = bool(re.search("sektor", question, re.I)) if sectors is None else sectors
    asked, decided = period(question), decide(question, sectors)
    if sectors or not asked or problem() or not re.search(TOPIC, question, re.I) or not amounts_in(question):
        return ""
    if decided and all(r["direct_award"] or "Anhang XVI" in r["contract"] for r in decided):
        return ""
    periods = in_period(*asked, False)
    lines = []
    for start, end, limit in periods:
        closed = limit["closed"]
        named = " und ".join(f"bei {'Bauaufträgen' if kind == 'works' else 'Liefer- und Dienstleistungsaufträgen'} unter {euro(value)}" for kind, value in closed.items())
        lines.append(("" if len(periods) == 1 else f"Verfahren eingeleitet {period_name(start, end)}: ") + f"Das nicht offene Verfahren ohne vorherige Bekanntmachung ist nur {named} zulässig (§ 43)"
                     + ("." if "goods" in closed else ", bei Liefer- und Dienstleistungsaufträgen nie."))
    return ("Falls die Direktvergabe nicht zulässig ist und du andere Verfahren nennst: " + " ".join(lines)
            + " Das Verhandlungsverfahren ohne vorherige Bekanntmachung ist nur in den Sonderfällen der §§ 35 bis 37 und des § 44 Abs. 2 zulässig. "
            "Sonst bleiben Verfahren mit vorheriger Bekanntmachung: das offene Verfahren, das nicht offene Verfahren mit vorheriger Bekanntmachung oder das Verhandlungsverfahren mit vorheriger Bekanntmachung (im Unterschwellenbereich immer, § 44 Abs. 1), "
            "bis zu ihrer eigenen Grenze auch die Direktvergabe mit vorheriger Bekanntmachung (§ 47). "
            "Für besondere Dienstleistungen nach Anhang XVI gilt § 151.")


def earlier_note(question: str, sectors: bool | None = None) -> str:
    """What is certain if only the value of an earlier purchase is known: how much is left below the limit if both count together."""
    earlier = adds_to_earlier(question)
    if not earlier or not re.search(TOPIC, question, re.I):
        return ""
    sectors = bool(re.search("sektor", question, re.I)) if sectors is None else sectors
    lines = []
    for r in decide(f"{earlier}. Direktvergabe?", sectors):
        up_to, left = "höchstens" if "Anhang XVI" in r["contract"] else "weniger als", r["direct_limit"] - r["value"]
        together = f"Direktvergabe nur, wenn der neue Kauf {up_to} {euro(left)} kostet ({euro(r['direct_limit'])} minus {euro(r['value'])}{'' if up_to == 'höchstens' else f'; genau {euro(left)} sind schon zu viel'})" if left > 0 else "Direktvergabe nicht zulässig, die Grenze ist schon ohne den neuen Kauf erreicht"
        lines.append(f"- {r['contract']}{', ' + r['condition'] if r['condition'] else ''}: Gehören beide Käufe zum selben Vorhaben, zählen sie zusammen: {together}. "
                     f"Ist der neue Kauf ein eigenes Vorhaben, zählt nur sein Wert: Direktvergabe, wenn er {up_to} {euro(r['direct_limit'])} beträgt ({r['direct_source']}).")
    if not lines:
        return ""
    return ("Der Betrag in der Frage gehört zum früheren Kauf. Der Wert des neuen Kaufs ist nicht genannt: Nimm keinen an und sage, dass er fehlt. "
            f"Das Ergebnis ist weder ein klares Ja noch ein klares Nein, es hängt vom Gesamtwert ab ({'§ 186' if sectors else '§ 13'} Abs. 1, keine Umgehung durch Aufteilung: Abs. 5).\n" + "\n".join(lines))


def bought_again(question: str) -> tuple[float, float, str] | None:
    """(value of the earlier purchase, value of the new one, question about the new one): "haben heuer Möbel um 90 000 Euro gekauft und wollen noch einmal welche um 90 000 Euro"."""
    text = normalised(question)
    if cost_more(question):
        return None
    if found := by_role(question, "frueher", "preis"):
        today = datetime.date.today()
        return (*found, without(question, found[0])) if details.known(question)["similar"] and period(question) == (today, today) else None
    done = re.search(EARLIER, text, re.S | re.I)
    if not done or re.search(r"\boption|verlänger|erweiter|\blose?s?\b|tausch|in zahlung|insgesamt|zusammen|\b(?:je|pro|jeweils)\b|jährlich|monatlich", text, re.I):
        return None
    before, rest = text[:done.start("rest")], done["rest"]
    old, new = amounts_in(before), amounts_in(rest)
    if len(old) != 1 or len(new) != 1 or not old[0] or not new[0] or not re.search(r"\b(?:noch|noch ?mals?|wieder|erneut|jetzt|nun|weitere\w*|dazu|dieselb\w*|zusätzlich\w*|nach(?:kauf|bestell)\w*)\b", rest, re.I):
        return None
    before = re.sub(r"\d+(?:,\d+)? euro\b|\b(?:heuer|dieses jahr|in diesem jahr)\b", "", before, flags=re.I)
    if period(before + rest) != period(rest):
        return None  # the date belongs to the earlier purchase, the new one follows the law of today
    return old[0], new[0], before + rest


def again_note(question: str, sectors: bool | None = None) -> str:
    """The limit for a second purchase: once if both count together, once if the new one stands alone."""
    found = bought_again(question)
    if not found or not re.search(TOPIC, question, re.I):
        return ""
    old, new, alone = found
    sectors = bool(re.search("sektor", question, re.I)) if sectors is None else sectors
    general, goods, service = ("§ 186", "§ 188", "§ 189") if sectors else ("§ 13", "§ 15", "§ 16")
    kinds = [k for k, pattern in KINDS.items() if re.search(pattern, question, re.I)]
    again = f"{service} Abs. 3" if kinds == ["services"] else f"{goods} Abs. 2" if kinds == ["supplies"] else f"{goods} Abs. 2 bzw. {service} Abs. 3"
    lines, differs = [], False
    for one, both in zip(decide(alone, sectors), decide(alone.replace(written(new), written(old + new), 1), sectors)):
        works = one["contract"] == LABELS["works"]
        differs |= one["direct_award"] != both["direct_award"]
        lines.append(f"- {one['contract']}{', ' + one['condition'] if one['condition'] else ''}, Grenze {'bis' if 'Anhang XVI' in one['contract'] else 'unter'} {euro(one['direct_limit'])} ({one['direct_source']}): "
                     f"Gehören beide Käufe zum selben Vorhaben ({general} Abs. 1){'' if works else f' oder kehren solche Aufträge regelmäßig wieder ({again}: alle entsprechenden Aufträge von zwölf Monaten oder eines Haushaltsjahres)'}, "
                     f"zählen sie zusammen: {euro(old)} + {euro(new)} = {euro(old + new)}, Direktvergabe {'zulässig' if both['direct_award'] else 'nicht zulässig'}. "
                     f"Ist der neue Kauf ein eigenes Vorhaben{'' if works else ' und nicht regelmäßig wiederkehrend'}, zählt nur sein Wert: {euro(new)}, Direktvergabe {'zulässig' if one['direct_award'] else 'nicht zulässig'}.")
    if not lines:
        return ""
    return (f"Die Frage nennt einen früheren Kauf um {euro(old)} und einen neuen um {euro(new)}. "
            + ("Ob sie zusammengehören, sagt die Frage nicht: Nimm weder das eine noch das andere an, auch nicht wegen derselben Ware im selben Jahr. Nenne im Ergebnis beide Fälle: „Nein, wenn …; ja, wenn …“. " if differs else "")
            + f"Der frühere Kauf ist abgeschlossen: "
            f"Behandle die Käufe nicht als Lose einer gemeinsamen Vergabe. Eine Aufteilung, um unter der Grenze zu bleiben, wäre eine verbotene Umgehung ({general} Abs. 5).\n" + "\n".join(lines))


AWARDED = r"\bdirekt\w*\b[^.?!]{0,40}\b(?:vergeben|beauftragt)\b|\bdirektvergabe\b[^.?!]{0,25}\d euro|(?:vertrag|auftrag)\w*\b[^.?!]{0,60}\d euro\b[^.?!]{0,20}\b(?:vergeben|abgeschlossen|geschlossen|beauftragt)\b"
EXTRA = r"\bmehr(?:arbeit|leistung|aufwand)\w*|\b(?:zusatz|nachtrags?)(?:arbeit|leistung|auftr[aä]g|kosten)\w*|\bnachtr[aä]g(?:e[ns]?|s)?\b|\bzusätzliche\w* (?:arbeit|leistung)\w*"
FINAL = (r"\bmehrkosten|\b(?:schluss|end)(?:ab)?rechnung|\bam (?:ende|schluss)\b|\bwurden (?:daraus|es)\b|\bteurer\b|\bgestiegen\b"
         r"|\b(?:kostet|kosten|macht|beträgt|betragen)\b[^.?!]{0,30}\b(?:jetzt|nun|inzwischen|mittlerweile|doch)\b|\b(?:jetzt|nun|inzwischen|mittlerweile)\b[^.?!]{0,15}\b(?:kostet|kosten|macht|beträgt|betragen)\b")


def cost_more(question: str) -> tuple[float, float, str] | None:
    """(price at the award, price now, question without the later amount): "um 180 000 Euro direkt vergeben, jetzt kostet sie wegen Mehrarbeiten 260 000 Euro". An estimate or an offer before the award is another case."""
    text = normalised(question)
    lower, values = text.lower(), amounts_in(text)
    if len(values) != 2 or not all(values) or re.search(r"\boption|verlänger|\blose?s?\b|tausch|in zahlung|\b(?:je|pro|jeweils)\b|jährlich|monatlich|\bangebot\w*|\bgeschätzt|\bschätzung", lower):
        return None
    second = lower.rfind(written(values[1]).lower())
    before, rest = lower[:second], lower[lower.find(" euro") + 5:]
    if second < 0 or not re.search(AWARDED, lower[:second]):
        return None
    alone = text[:second] + text[second + len(written(values[1])):]
    widened = re.search(r"\bum\s*$", before) and re.search(rf"{EXTRA}|\berweiter\w*|\baufstock\w*", rest) and not re.search(r"\bauf\s*$", before)
    if widened:
        return values[0], values[0] + values[1], alone
    return (values[0], values[1], alone) if values[1] > values[0] and re.search(f"{EXTRA}|{FINAL}", rest) else None


def small_change(day: datetime.date) -> dict | None:
    """The shares below which a change of price is never essential (§ 365 Abs. 3 Z 1 lit. b), read from the law."""
    found = re.search(r"(\d+) ?% der ursprünglichen Auftragssumme bei Liefer- und Dienstleistungsaufträgen bzw\. (\d+) ?% der ursprünglichen Auftragssumme bei Bauaufträgen", re.sub(r"\s+", " ", current(section("§ 365", day), day)))
    return {"goods": int(found[1]), "works": int(found[2])} if found else None


def extra_note(question: str, sectors: bool | None = None) -> str:
    """A directly awarded contract that became dearer: the estimate before the award decides on the award, § 365 on the change."""
    found = cost_more(question)
    if not found or problem() or not re.search(r"\bdirekt", question, re.I) or not (shares := small_change(datetime.date.today())):
        return ""
    old, new, alone = found
    sectors = bool(re.search("sektor", question, re.I)) if sectors is None else sectors
    general, award = ("§ 186", "§ 213") if sectors else ("§ 13", "§ 46")
    lines = []
    for r in decide_value(f"{alone} Direktvergabe?", sectors):
        share = shares["works" if r["contract"] == LABELS["works"] else "goods"]
        most = min(old * share / 100, r["threshold"])
        up_to = "höchstens" if "Anhang XVI" in r["contract"] else "unter"
        lines.append(f"- {r['contract']}{', ' + r['condition'] if r['condition'] else ''}: Vergeben um {euro(old)}, Grenze {up_to} {euro(r['direct_limit'])} ({r['direct_source']}). "
                     + ("Die Direktvergabe war zulässig, wenn der Auftragswert vorher sachkundig so geschätzt war" if r["direct_award"] else
                        "Schon der vergebene Preis liegt nicht darunter: Die Direktvergabe war nur zulässig, wenn der Auftragswert vorher sachkundig niedriger geschätzt war")
                     + f". Mehrpreis {euro(new - old)}, das sind {(new - old) / old * 100:.0f} %; ohne neues Verfahren jedenfalls zulässig sind {share} %, hier {euro(most)} (§ 365 Abs. 3 Z 1): "
                     + ("eingehalten" if new - old <= most else "überschritten")
                     + f". Der Schwellenwert von {euro(r['threshold'])} ist {'nicht ' if new - old <= r['threshold'] else ''}überschritten, denn auch mit ihm wird nur der Mehrpreis von {euro(new - old)} verglichen, nicht die neue Summe von {euro(new)}.")
    if not lines:
        return ""
    return (f"Der Auftrag wurde um {euro(old)} vergeben und kostet mit den Änderungen {euro(new)}. Das sind zwei Fragen, beantworte beide getrennt:\n"
            f"1. Die Direktvergabe selbst: Es zählt der vor der Vergabe sachkundig geschätzte Auftragswert ({general} Abs. 3), nicht der spätere Preis. Die {euro(new)} machen sie nicht nachträglich unzulässig. "
            f"Vergleiche sie nicht mit der Grenze der Direktvergabe. War der Mehrbedarf schon vorher absehbar, gehörte er in die Schätzung ({general} Abs. 1).\n"
            "2. Die Änderung des Vertrags: Eine wesentliche Änderung braucht ein neues Vergabeverfahren (§ 365 Abs. 1). Über der genannten Grenze ist sie nur zulässig, wenn ein anderer Fall des § 365 Abs. 3 zutrifft, "
            "etwa eine klare Änderungsklausel, notwendige Zusatzleistungen oder unvorhersehbare Umstände. Behaupte nicht, dass einer zutrifft, wenn die Frage dazu nichts sagt. "
            f"Sage in einem Satz, dass {award} Abs. 1 den § 365 für die Direktvergabe nicht ausdrücklich nennt und seine Anwendung juristisch nicht geklärt ist.\n" + "\n".join(lines))


def running_cost(question: str) -> tuple[float, float, bool, str] | None:
    """(price paid once, cost, is the cost per year?, question without the cost): "Software um 130 000 Euro, danach 20 000 Euro Wartung pro Jahr"."""
    text = normalised(question)
    for role in ("pro_jahr", "pro_monat"):
        if (found := by_role(question, "preis", role)) and re.search(r"(?:pro|je|im|jedes|per|/)\s*jahr|jährlich|\bp\. ?a\b" if role == "pro_jahr" else r"(?:pro|je|im|jeden|per|/)\s*monat|monatlich", text, re.I):
            rest = re.sub(r"\b(?:pro|je|im|jedes|jeden)\s+(?:jahr|monat)\b|\bjährlich\w*|\bmonatlich\w*", "", without(question, found[1]), flags=re.I)
            return found[0], found[1], role == "pro_jahr", rest
    if len(amounts_in(text)) != 2 or not re.search(r"\b\w*(?:wartung|support|pflege|service|betreuung|updates?|hosting|instandhaltung|lizenz)\w*", text, re.I):
        return None
    if re.search(r"\bseither|\bseitdem|\bbisher|\b(?:hat|habe|haben|hatten?)\b[^.?!]*\b(?:gekauft|vergeben|beauftragt|beschafft|bestellt|angeschafft|besorgt)\b", text, re.I):
        return None  # the yearly cost may belong to an earlier purchase
    word = r"(?:\s+(?!(?:und|plus|sowie|mit|bei|zuzüglich|samt)\b)[a-zäöüß-]+){0,4}?\s+"
    amount, span = r"(?<![\d,])(\d+(?:,\d+)?) euro\b", r"(?:(?:pro|je|im)\s+(?:jahr|monat)\b(?!\s+\d)|jährlich\w*|monatlich\w*)"
    found = [m for pattern in (rf"{amount}{word}{span}", rf"\b{span}{word}{amount}") for m in re.finditer(pattern, text, re.I)]
    if len({m[1] for m in found}) != 1:
        return None  # none, or both amounts are paid again and again
    m = found[0]
    rest = f"{text[:m.start()]} {text[m.end():]}"
    once = amounts_in(rest)
    return (once[0], amounts_in(m[0])[0], bool(re.search("jahr|jähr", m[0], re.I)), rest) if len(once) == 1 and once[0] else None


def running_note(question: str, sectors: bool | None = None) -> str:
    """The limit for a purchase with yearly or monthly costs afterwards but no duration: once if they are part of the contract, once if not."""
    found = running_cost(question)
    if not found or not re.search(TOPIC, question, re.I):
        return ""
    once, cost, yearly, rest = found
    sectors = bool(re.search("sektor", question, re.I)) if sectors is None else sectors
    general = "§ 186" if sectors else "§ 13"
    lower = re.sub(r"\bim jahre? (?:19|20)\d\d", "", question.lower())
    if months_in(lower) or re.search(OPEN_END, lower):
        return ""  # contract_value adds everything up
    unit = "Jahr" if yearly else "Monat"
    lines = []
    with_total = rest.replace(written(once), written(once + cost), 1)
    for alone, both in zip(decide(rest, sectors), decide(with_total, sectors)):
        limit, up_to = both["direct_limit"], "höchstens" if "Anhang XVI" in both["contract"] else "weniger als"
        verdict = f"{euro(once)} + {euro(cost)} (laufende Kosten für nur ein{'' if yearly else 'en'} {unit}) = {euro(once + cost)}: Direktvergabe " + (
            f"zulässig, aber nur, wenn die laufenden Kosten über die ganze Vertragsdauer {up_to} {euro(limit - once)} ausmachen. Die Dauer ist nicht genannt" if both["direct_award"]
            else f"nicht zulässig, ganz gleich wie viele {unit}e es sind")
        lines.append(f"- {both['contract']}{', ' + both['condition'] if both['condition'] else ''}, Grenze {'bis' if up_to == 'höchstens' else 'unter'} {euro(limit)} ({both['direct_source']}): "
                     f"Werden die laufenden Leistungen mit beauftragt oder als Option vorgesehen, zählen sie zum Auftragswert: {verdict}. "
                     f"Werden sie nicht mit beauftragt, zählen nur {euro(once)}: Direktvergabe {'zulässig' if alone['direct_award'] else 'nicht zulässig'}.")
    if not lines:
        return ""
    return (f"Ob die laufenden Leistungen mit beauftragt werden, ist offen. Nenne beide Fälle ({general} Abs. 1). "
            f"Sie nur wegzulassen, um unter der Grenze zu bleiben, wäre eine verbotene Umgehung ({general} Abs. 5).\n" + "\n".join(lines))


OFFICIAL = r"(?:(?:vize)?bürgermeister|gemeinder[aä]t|gemeindevorst[aä]nd|stadtr[aä]t|amtsleiter|landesr[aä]t|abteilungsleiter)\w*"
RELATIVE = r"(?:ehe)?(?:frau|mann)|gatt(?:e|in)|bruders?|schwester|sohn(?:e?s)?|tochter|vaters?|mutter|schwagers?|schwägerin|cousine?|neffen?|nichte|lebensgefährt\w*|verwandte\w*|angehörige\w*|familie"
OF = r"(?:des|der|dem|unser\w*|eine[sr]|einem|vom|von|zuständige\w*)"


def denied_relation(question: str) -> bool:
    """ "heißt zufällig wie unser Bürgermeister, verwandt sind sie nicht", and nothing else connects them."""
    return bool(re.search(r"\bnicht\s+(?:[\wäöüß]+\s+){0,5}(?:verwandt|verschwägert)|\b(?:verwandt|verschwägert)\s+(?:sind|ist)\s+(?:[\wäöüß]+\s+){0,3}nicht\b", question, re.I)
                and not re.search(r"\bbeteilig|\banteil|\bgehör|\bführt|\bleitet|\bverheiratet|\bbefreundet|\bmitglied|\bsitzt\b", question, re.I))


def conflict_of_interest(question: str) -> bool:
    """Would the contract go to a company of someone who decides on it, or of a relative? "die Firma des Bürgermeisters"."""
    if denied_relation(question):
        return False
    if details.known(question).get("close"):
        return True
    company = r"\b(?:[\w-]*(?:firma|unternehmen|betrieb)s?|gmbh)"
    person = rf"(?:{OF}\s+){{1,2}}(?:(?:{RELATIVE})\s+(?:{OF}\s+){{1,2}})?{OFFICIAL}"
    return bool(re.search(rf"{company}\s+{person}|\b(?:{RELATIVE})\s+(?:{OF}\s+){{1,2}}{OFFICIAL}|\bgehört\s+{person}|{OFFICIAL}\s+(?:\w+\s+)?(?:beteiligt|verwandt)\b|\bverwandt\w*\s+(?:mit\s+)?{person}"
                          rf"|\bmit\s+(?:{OF}\s+){{1,2}}{OFFICIAL}\s+(?:\w+\s+)?(?:verwandt|verheiratet)\b", question, re.I))


def conflict_note(question: str, sectors: bool | None = None) -> str:
    if not conflict_of_interest(question):
        return ""
    sectors = bool(re.search("sektor", question, re.I)) if sectors is None else sectors
    name = "§ 199" if sectors else "§ 26"
    return (f"Der Auftrag könnte an jemanden gehen, der dem Auftraggeber persönlich nahesteht. Behandle dazu {name}: Der Auftraggeber muss Interessenkonflikte wirksam verhindern, aufdecken und beheben (Abs. 1). "
            "Ein Konflikt liegt jedenfalls vor, wenn jemand am Verfahren mitwirkt oder dessen Ausgang beeinflussen kann und daran ein persönliches oder wirtschaftliches Interesse hat (Abs. 2). "
            f"{name} verbietet den Auftrag an diese Firma nicht von vornherein. Ist die Direktvergabe nach dem Betrag zulässig, sage das im Ergebnis und nenne diese Pflicht als Bedingung.")


def single_lot(question: str) -> tuple[float, float] | None:
    """(value of everything, value of the one lot asked about): "Das Projekt kostet 1 Million Euro, das Los Möbel 70 000 Euro"."""
    text = normalised(question).lower()
    values = amounts_in(text)
    if (found := by_role(question, "gesamtvorhaben", "teil")) and found[0] > found[1] and not lots_in(question) and not re.search(r"\boption|verlänger", text):
        return found[0], found[1]
    if len(values) != 2 or min(values) == max(values) or lots_in(question) or not re.search(r"\blos\b", text) or re.search(r"\boption|verlänger|\bje\b", text):
        return None
    if not re.search(r"\bprojekt|vorhaben|\bgesamt|insgesamt|\bdavon\b|alle lose|\bneubau|\bumbau", text):
        return None
    return max(values), min(values)


def single_lot_note(question: str, sectors: bool | None = None) -> str:
    """May one small lot of a larger project be awarded directly? §§ 14 to 16, for sectors §§ 187 to 189."""
    found, asked = single_lot(question), period(question)
    if not found or not asked or problem() or not re.search(TOPIC, question, re.I) or re.search(MAYBE_ANNEX16, question, re.I):
        return ""
    (total, lot), day = found, asked[1]
    sectors = bool(re.search("sektor", question, re.I)) if sectors is None else sectors
    if len(in_period(*asked, sectors)) > 1:
        return ""  # the amounts changed within this time
    limit, source = limits(sectors, day), sources(sectors, day)
    kinds = [k for k, pattern in KINDS.items() if re.search(pattern, question, re.I)]
    works, supplies, services = (("§ 187", "3", "4"), ("§ 188", "4", "5"), ("§ 189", "5", "6")) if sectors else (("§ 14", "3", "4"), ("§ 15", "4", "5"), ("§ 16", "5", "6"))
    rules = {"works": works} if "works" in kinds else {"goods": services if kinds == ["services"] else supplies} if kinds else {"works": works, "goods": supplies}
    lines = []
    for group, (name, above, under) in rules.items():
        case = "central" if group == "goods" and not sectors and re.search(CENTRAL, question, re.I) else group
        threshold, direct = limit["threshold"][case], limit["direct"][group]
        verdict = f"Direktvergabe {'zulässig' if lot < direct else 'nicht zulässig'}: {euro(lot)}, die Grenze ist unter {euro(direct)} ({source['direct'][group]})"
        head = f"- {LABELS[group]}: Alle Lose zusammen {euro(total)}, Schwellenwert {euro(threshold)} ({source['threshold'][case]})"
        if total < threshold:
            lines.append(f"{head}, also Unterschwellenbereich. Für die Wahl des Verfahrens zählt nur das einzelne Los ({name} Abs. {under}). {verdict}.")
            continue
        text = paragraph(name, above, day)
        small = next((v for v in amounts_in(text) if v), 0)
        share = re.search(r"(\d+) ?% des kumulierten", text)
        if not small or not share:
            return ""
        most = total * int(share[1]) / 100
        if lot >= small or lot > most:
            why = f"das Los ist nicht kleiner als {euro(small)}" if lot >= small else f"das Los allein ist mehr als {share[1]} % von {euro(total)}"
            lines.append(f"{head}, also Oberschwellenbereich für alle Lose. Die Ausnahme für kleine Lose gilt nicht, {why} ({name} Abs. {above}). Direktvergabe nicht zulässig.")
        else:
            lines.append(f"{head}, also grundsätzlich Oberschwellenbereich. Ausnahme für kleine Lose ({name} Abs. {above}): Das Los liegt unter {euro(small)}. Machen alle Lose, für die der Auftraggeber diese Ausnahme "
                         f"nutzt, zusammen höchstens {euro(most)} aus ({share[1]} % von {euro(total)}), gelten für sie die Regeln des Unterschwellenbereichs, und es zählt nur das einzelne Los. "
                         f"Unter dieser Bedingung {verdict}. Ist die Bedingung nicht erfüllt, ist die Direktvergabe nicht zulässig.")
        if group == "goods":
            lines[-1] += f" Liegen die Lose, die zusammenzurechnen sind, unter dem Schwellenwert, zählt ohnehin nur das einzelne Los ({name} Abs. {under})."
    return "\n".join(lines)


UNITS = {"tag": 1, "woche": 7, "monat": 30}


def days_in(number: str, unit: str) -> int | None:
    count = int(number) if number.isdigit() else SMALL.get(number.lower()) or SMALL.get(re.sub(r"e[nrsm]?$", "", number.lower()))
    return count * next(v for k, v in UNITS.items() if unit.lower().startswith(k)) if count else None


def deadline_check(question: str, hits: list[dict]) -> dict | None:
    """Compare a time span in the question with the review deadlines in the retrieved sections: {"late": bool, "text": str}.

    Language models get "5 days before the end" against "at least 7 days before" wrong. None if the case is not clear-cut.
    """
    texts = [h.get("body") or "" for h in hits if re.search(r"\bFrist\w* (?:für|bei) \w*(?:Nachprüfung|Nichtigerklärung)", h["file"])]
    if not texts:
        return None
    span = r"(\d+|[a-zäöüß]+)\s+(tage?n?|wochen?|monate?n?)"
    if m := re.search(span + r"\s+vor\s+(?:dem\s+|der\s+)?(?:ende|ablauf|schluss|fristende|angebotsschluss)", question, re.I):
        needed = {days_in(n, "tag") for t in texts for n in re.findall(r"spätestens (\w+) Tage vor Ablauf der (?:Angebots|Teilnahme)", t)} - {None}
        asked = days_in(m[1], m[2])
        if len(needed) != 1 or not asked:
            return None
        limit = needed.pop()
        late = asked < limit
        return {"late": late, "text": f"{asked} Tage vor Ablauf der Angebotsfrist ist {'zu spät' if late else 'rechtzeitig'}, denn die verlängerte Frist für die Anfechtung "
                f"der Ausschreibung endet {limit} Tage vor deren Ablauf. (Sie gilt nur, wenn die Angebotsfrist mehr als 17 Tage beträgt.)"}
    knows = r"erfahren|mitgekriegt|mitbekommen|gehört|erhalten|bekommen|mitgeteilt|weiß|wissen|wusste|informiert|verständigt"
    m = re.search(rf"\b(?:vor|seit)\s+{span}\b", question, re.I) if re.search(knows, question, re.I) else re.search(span + r"\s+nach\s+(?:der\s+)?(?:kenntnis|mitteilung|übermittlung)", question, re.I)
    # tender documents can be challenged longer; where a law sets no fixed number of days, stay silent
    if not m or re.search(r"ausschreibung|unterlage|feststell", question, re.I) or any("bis zur Zuschlagserteilung" in t for t in texts):
        return None
    allowed = {days_in(n, "tag") for t in texts for n in re.findall(r"(?:binnen|beträgt die Frist) (\w+) Tagen?\b", t)} - {None}
    passed = days_in(m[1], m[2])
    if not allowed or not passed or min(allowed) < passed <= max(allowed):
        return None
    late, days = passed > max(allowed), " oder ".join(str(d) for d in sorted(allowed))
    return {"late": late, "text": f"Seit der Kenntnis sind {passed} Tage vergangen. Die Frist für einen Nachprüfungsantrag beträgt je nach Fall {days} Tage und ist damit "
            f"{'abgelaufen' if late else 'noch offen'}, sofern sie mit der Kenntnis begonnen hat. (Nicht gemeint ist der Feststellungsantrag nach dem Zuschlag.)"}


def one_kind(decided: list[dict]) -> str | None:
    """The kind of contract if the question leaves no doubt about it."""
    kinds = {r["contract"] for r in decided}
    return kinds.pop() if len(kinds) == 1 else None


def direct_award_note(text: str, decided: list[dict]) -> str:
    """Closing sentence on the direct award if the answer names no limit for it although the contract value settles it, "" otherwise."""
    result = re.split(r"Ergebnis:?", text.replace("*", ""))[-1]
    works, other = (bool(re.search(p, result)) for p in (r"(?<!kein )(?<!nicht )\bBauauftrag", r"(?<!kein )\b(?:Dienstleistung|Lieferauftrag|Lieferung)"))
    if works != other:  # the answer settles the kind of contract, which the words of the question may leave open or suggest wrongly
        decided = [r for r in decided if (r["contract"] == LABELS["works"]) == works]
    if not decided or len({r["direct_award"] for r in decided}) > 1:
        return ""
    if re.search(r"Anhang XVI|besondere\w* Dienstleistung|§ (?:151|312)\b", result) and not any("Anhang XVI" in r["contract"] for r in decided):
        return ""  # the answer relies on other limits, which the words of the question did not suggest
    written = {round(a) for a in amounts_in(text.replace("*", ""))}
    limits = {(r["contract"], r["direct_limit"], r["direct_source"]): "bis" if "Anhang XVI" in r["contract"] else "unter" for r in decided}
    if any(round(limit) in written for _, limit, _ in limits) and re.search(r"direkt", text, re.I):
        return ""
    named = "; ".join(f"{contract}: {up_to} {euro(limit)}, {source}" for (contract, limit, source), up_to in limits.items())
    values = " oder ".join(dict.fromkeys(euro(r["value"]) for r in decided))
    return (f"\n\n**Direktvergabe:** Fällt der Auftrag unter das BVergG 2018, ist sie bei einem Auftragswert von {values} vom Betrag her "
            f"{'zulässig' if decided[0]['direct_award'] else 'nicht zulässig'} ({named}).")


MAY = r"\b(?:darf|dürfen|durften?|kann|können|zulässig|möglich|erlaubt|geht (?:das|es)|direkt\w*)\b"
MUST = r"\b(?:muss|müssen|musste|brauch\w*|benötig\w*|nötig|notwendig|erforderlich|verpflichtet|\w*pflicht\w*|gilt|gelten)\b"


def verdict_beside_question(question: str, text: str) -> str | None:
    """ "Darf sie ohne Ausschreibung kaufen?" - "Nein, sie muss kein Vergabeverfahren durchführen": right in substance, but the No answers another question."""
    asked = re.findall(r"[^.?!]+\?", question)
    if not asked or not re.search(MAY, asked[-1], re.I) or re.search(MUST, asked[-1], re.I):
        return None
    for verdict in re.findall(r"(?:\bErgebnis:?|\A|\n)\W*(Nein\b[^\n]{0,160})", text.replace("*", "")):
        first = re.split(r"(?<=[a-zß)])\.\s", verdict)[0]
        if (re.search(r"\b(?:kein\w*|nicht)\b.*\b(?:vergabeverfahren|ausschreib\w*|ausgeschrieben|verfahren)\b", first, re.I) and re.search(r"\b(?:muss|müssen|brauch\w*|benötig\w*|nötig|notwendig|erforderlich|durchzuführen)\b", first)
                and not re.search(r"unzulässig|\bnicht (?:zulässig|erlaubt|möglich|direkt)|\b(?:darf|dürfen|kann|können)\b[^,]*\bnicht\b", first)):
            return (f"Gefragt ist: „{asked[-1].strip()}“ Dein „Nein“ beantwortet eine andere Frage, nämlich ob ein Vergabeverfahren nötig ist. Ist keines nötig, darf der Auftraggeber "
                    "den Auftrag ohne Ausschreibung vergeben: Das Ergebnis lautet dann „Ja“, mit derselben Begründung und denselben Voraussetzungen.")
    return None


def contradiction(text: str, decided: list[dict], deadline: dict | None) -> str | None:
    """The rule result that a finished answer ignores, None if it fits."""
    plain = text.replace("*", "")
    exempt = re.search(r"ausgenommen|(?:gilt|findet)[^.]{0,60} nicht|nicht anwendbar|kein (?:Vergabeverfahren|öffentlicher Auftraggeber)", re.split(r"Ergebnis:?", plain)[-1])
    if decided and not exempt and decided[0]["derivation"] and not any(abs(a - r["value"]) < 1.5 for a in amounts_in(plain) for r in decided):
        return as_text(decided)
    if decided and not any(r["direct_award"] or r["announced_award"] for r in decided):
        result = re.split(r"Ergebnis:?", plain)[-1][:400]
        first = re.split(r"(?<=[a-zß)])\.\s|\n", result.strip())[0]  # the sentence with the verdict
        allowed = re.search(r"direkt vergeben|Direktvergabe", first) and re.match(r"\W*Ja\b|.*\b(?:darf|dürfen|kann|können|zulässig|möglich)\b", first)
        if allowed and not re.search(r"\b(?:nicht|kein\w*|unzulässig|nein|nur)\b", first, re.I):
            return as_text(decided)
    if deadline:
        verdicts = re.findall(r"Ergebnis:?\s*(Ja|Nein)\b", plain) or re.findall(r"\A\s*(Ja|Nein)\b", plain)
        in_time = re.search(r"(?<!nicht )(?:noch|daher|damit|also) (?:fristgerecht|rechtzeitig)", plain)
        silent = not re.search(r"abgelaufen|zu spät|verspätet|versäumt|verstrichen|nicht mehr|verfristet|überschritten", plain)
        if deadline["late"] and (silent or verdicts[-1:] == ["Ja"] or in_time) or not deadline["late"] and re.search(r"Frist ist (?:bereits )?abgelaufen", plain):
            return deadline["text"]
    return None


if __name__ == "__main__":  # lean_import.py runs this after every import
    if found := problem():
        raise SystemExit(f"Beträge nicht lesbar: {found}. Die Regeln in QMD/ passen nicht mehr zum Gesetzestext.")
    print("Alle Schwellenwerte und Grenzen der Direktvergabe lesbar: " + ", ".join(period_name(a, b) for a, b, _ in history(False)))
