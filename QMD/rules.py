"""Thresholds and direct award limits decided by rules: the model explains the result, it does not calculate it.

All amounts are read from the law (amounts.py). What the question leaves open is answered for every case.
"""
from __future__ import annotations

import datetime
import functools
import itertools
import re

from amounts import current, former, regulation, regulations, resolve_references, section, thresholds_12, versions
from period import IN_FORCE, period
from words import WORDS, either

KINDS = {kind: "|".join(patterns) for kind, patterns in WORDS["contract_kinds"].items()}
LABELS = {"works": "Bauauftrag", "goods": "Liefer- oder Dienstleistungsauftrag", "annex16": "besondere Dienstleistung nach Anhang XVI"}
CENTRAL, OTHER = either("central_authorities"), either("other_authorities", whole=True)
MAYBE_ANNEX16, TOPIC, SMALL = either("maybe_annex16"), either("award_topic"), WORDS["numbers"]
AMOUNT = re.compile(r"(\d{1,3}(?:[ .\u00a0]\d{3})+|\d+(?:,\d+)?)\s*(Mio\.?|Millionen|Million)?\s*(?:Euro|EUR|€)", re.I)


def euro(number: float) -> str:
    return f"{number:,.0f}".replace(",", " ") + " Euro"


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
    """Write "150k", "150 Tsd." and number words in front of Euro as digits."""
    text = re.sub(r"(\d+)\s*(?:k\b|Tsd\.?|tausend\b)(?:\s*(?:Euro|EUR|€))?", lambda m: f"{int(m[1]) * 1000} Euro", text, flags=re.I)
    return re.sub(r"\b([a-zäöüß]+)(?=\s+(?:Euro|EUR|€))", lambda m: str(n) if (n := number_word(m[1].lower())) else m[0], text, flags=re.I)


def amounts_in(text: str) -> list[float]:
    found = []
    text = spelled_out(text)
    for number, million in AMOUNT.findall(text):
        value = float(re.sub(r"[ .\u00a0]", "", number).replace(",", "."))
        found.append(value * 1_000_000 if million else value)
    return found


def contract_value(question: str, services: bool | None, sectors: bool = False) -> tuple[float, str] | None:
    """Estimated contract value and how it was derived (§§ 13, 15, 16, for sectors §§ 186, 188, 189), or None if the question leaves it open."""
    values = amounts_in(question)
    if not values:
        return None
    general, goods, service = ("§ 186", "§ 188", "§ 189") if sectors else ("§ 13", "§ 15", "§ 16")

    def source(for_goods: str, for_services: str) -> str:
        return f"{service} {for_services}" if services else f"{goods} {for_goods}" if services is False else f"{goods} {for_goods} bzw. {service} {for_services}"

    lower = re.sub(r"\bim jahre? (?:19|20)\d\d", "", question.lower())
    months = None
    for number, unit in re.findall(r"\b(\d+|[a-zäöüß]+)[\s-]*(monate?n?|jahre?n?)\b", lower):
        count = int(number) if number.isdigit() else SMALL.get(number) or SMALL.get(re.sub(r"e[nrsm]?$", "", number))
        if count and count < 100:  # not "2026 Jahr"
            months = count * (12 if unit.startswith("jahr") else 1)
            break
    if period := re.search(r"monatlich|(?:im|pro|je)\s+monat|/\s*monat|jährlich|(?:im|pro|je)\s+jahr|/\s*jahr", lower):
        yearly = "jahr" in period[0] or "jähr" in period[0]
        monthly = values[0] / (12 if yearly else 1)
        open_end = re.search(r"unbefristet|unbestimmte\w* (?:zeit|dauer)|ohne (?:feste\w* |bestimmte\w* )?(?:vertragsdauer|laufzeit|befristung|enddatum|ablaufdatum|ende\b)|bis auf weiteres", lower)
        if len(values) != 1 or not (months or open_end):
            return None
        if services is None and not open_end and months > 48:
            return None  # services are capped at 48 months, supplies are not
        if open_end or services and months > 48:
            return monthly * 48, f"48 × {euro(monthly)} Monatsentgelt ({source('Abs. 1 Z 3', 'Abs. 2 Z 2')})"
        rest = " ohne Restwert, der bei Miete oder Leasing über zwölf Monate dazukommt" if not services and months > 12 else ""
        return monthly * months, f"{months} × {euro(monthly)} Monatsentgelt{rest} ({source('Abs. 1', 'Abs. 2 Z 1')})"
    if re.search(r"\blose?s?\b|teillos", lower):
        return None  # §§ 14 to 16 need all lots
    if re.search(r"\boption|verlänger", lower):
        return (sum(values), " + ".join(map(euro, values)) + f", Optionen und Verlängerungen zählen mit ({general} Abs. 1)") if len(values) == 2 else None
    if m := re.search(r"\b(\d+|zwei|drei|vier|fünf)\s+(?:gleich\w*\s+)?(?:aufträge|teile|tranchen|bestellungen|pakete)\w*\s+(?:zu|von|à|um)?\s*(?:je|jeweils)?", lower):
        parts = int(m[1]) if m[1].isdigit() else SMALL[m[1]]
        total = max(values)
        if len(values) == 1 or len(values) == 2 and abs(min(values) * parts - total) < 1:
            return (values[0] * parts if len(values) == 1 else total), f"Gesamtwert aller Teile, wenn sie zu einem Vorhaben gehören ({general} Abs. 1 und 5)"
        return None
    if len(values) == 1 and (m := re.search(r"\b(\d+|[a-zäöüß]+)\s+[\w-]+\s+(?:(?:zu|um|für|von)\s+)?(?:je|jeweils|à)\s+[\d ]", lower)):
        count = int(m[1]) if m[1].isdigit() else SMALL.get(m[1])
        return (values[0] * count, f"{count} × {euro(values[0])} ({general} Abs. 1)") if count else None
    if re.search(r"\b(?:je|pro|per)\s+(?!jahr|monat)[a-zäöüß]+|\b(?:je|jeweils|à)\s+\d|stückpreis|einzelpreis|stundensatz|tagsatz", lower):
        return None  # a unit price without a quantity
    if len(values) == 2 and (net := re.search(r"\d\s*(?:euro|eur|€)\s+(?:netto|exkl\w*|ohne (?:ust|umsatzsteuer|mwst))", lower)):
        before = amounts_in(lower[:net.end()])
        return (before[-1], f"ohne Umsatzsteuer ({general} Abs. 1)") if before else None
    if len(values) != 1:
        return None
    if re.search(r"(?:inkl\w*|einschließlich|mit)\.?\s+(?:\d+\s*(?:%|prozent)\s+)?(?:umsatzsteuer|ust|mwst|mehrwertsteuer)|\bbrutto\b", lower):
        rate = re.search(r"(\d+)\s*(?:%|prozent)", lower)
        return (values[0] / (1 + int(rate[1]) / 100), f"ohne {rate[1]} % Umsatzsteuer ({general} Abs. 1)") if rate else None
    return values[0], ""


def paragraph(name: str, absatz: str, day: datetime.date) -> str:
    text = resolve_references(current(section(name, day), day), thresholds_12(day))
    return re.search(rf"^\({absatz}\) .*$", text, re.M)[0] if absatz else text  # some sections have no numbered Absätze


@functools.lru_cache(maxsize=32)
def limits(sectors: bool, day: datetime.date) -> dict:
    """{"threshold": {kind: amount}, "direct": ..., "announced": ...}. Direct award limits must stay below, Anhang XVI: up to."""
    def item(name: str, absatz: str, marker: str) -> float:
        text = paragraph(name, absatz, day)
        found = re.search(marker, text)  # until 28.2.2026 one amount applied to every kind of contract
        return amounts_in(text[found.start() if found else 0:])[0]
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


def in_period(first: datetime.date, last: datetime.date, sectors: bool) -> list[tuple[datetime.date, datetime.date | None, dict]]:
    return [h for h in history(sectors) if h[0] <= last and (h[1] is None or h[1] >= first)]


def period_name(first: datetime.date, last: datetime.date | None) -> str:
    show = lambda d: f"{d.day}.{d.month}.{d.year}"  # noqa: E731
    return f"ab {show(first)}" if last is None else f"bis {show(last)}" if first == IN_FORCE else f"vom {show(first)} bis {show(last)}"


def limits_text(question: str, sectors: bool | None = None) -> str:
    """Thresholds and direct award limits of every wording the question can mean, "" if it is only about today."""
    first, last = period(question) or (None, None)
    if not first or first == last == datetime.date.today():
        return ""
    sectors = bool(re.search(r"sektor", question, re.I)) if sectors is None else sectors
    lines = []
    for start, end, limit in in_period(first, last, sectors):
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
    """One result per case that fits the question, or [] if it is not about one contract value."""
    if not re.search(TOPIC, question, re.I) or re.search(r"gebühr|umsatz(?!steuer)|strafe|\bverk(?:auf|äuf)\w*", question, re.I):
        return []
    sectors = bool(re.search(r"sektor", question, re.I)) if sectors is None else sectors
    kinds = [k for k, pattern in KINDS.items() if re.search(pattern, question, re.I)]
    estimate = contract_value(question, services=True if "services" in kinds else False if kinds else None, sectors=sectors)
    if not estimate:
        return []
    (value, derivation), asked = estimate, period(question)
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
    if groups == ["goods"] and re.search(MAYBE_ANNEX16, question, re.I):
        groups.append("annex16")
    results, dated = [], asked != (datetime.date.today(),) * 2
    for (start, end, limit), group in itertools.product(in_period(*asked, sectors), groups):
        source = sources(sectors, start)
        cases = [(group, "falls die Leistung in Anhang XVI genannt ist" if group == "annex16" and "goods" in groups else "")]
        if group == "goods" and not sectors:
            central = ("central", "Auftraggeber in Anhang III genannt")
            other = ("goods", "Auftraggeber nicht in Anhang III genannt")
            defence = re.search(r"landesverteidigung|bundesheer", question, re.I)  # Anhang IV decides there
            is_central, is_other = re.search(CENTRAL, question, re.I), re.search(OTHER, question, re.I)
            cases = [central, other] if defence or bool(is_central) == bool(is_other) else [central] if is_central else [other]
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
            if not sectors and group in limit["closed"] and re.search(r"nicht[ -]offen", question, re.I):
                results[-1] |= {"closed_award": value < limit["closed"][group], "closed_limit": limit["closed"][group]}
    return results


def required_sections(question: str, sectors: bool | None = None, review: bool = False) -> list[str]:
    """Sections an answer to this question cannot do without, whatever the search finds. `review`: see plan.py."""
    sectors = bool(re.search(r"sektor", question, re.I)) if sectors is None else sectors
    kinds = [k for k, pattern in KINDS.items() if re.search(pattern, question, re.I)]
    names = []
    if decided := decide(question, sectors):  # where the contract value comes from
        names += re.findall(r"§ \d+", decided[0]["derivation"])
    if re.search(r"\b(?:teil)?lose?[sn]?\b(?! (?:werden|geht))", question, re.I) and re.search(TOPIC, question, re.I):
        by_kind = {"works": "§ 187", "supplies": "§ 188", "services": "§ 189"} if sectors else {"works": "§ 14", "supplies": "§ 15", "services": "§ 16"}
        names += [by_kind[k] for k in kinds or by_kind]
    if re.search(r"sektorentätigkeit|\b(?:gilt|gelten|ist|sind|als)\b.*sektorenauftraggeber", question, re.I) and not re.search(r"\bwert|schwell|auftragswert|\d\s*(?:euro|€)", question, re.I):
        names += ["§ 168", *(f"§ {n}" for n in range(170, 176))]
    if review or re.search(r"nachprüf|anfecht|bekämpf|einstweilig|feststellungsantr|pauschalgebühr|vergabekontroll|verwaltungsgericht", question, re.I):
        names += ["§ 327", "§ 343"]  # who is covered, and the deadlines (ask.py drops § 343 where state law applies)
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
               f"(unter {euro(r['closed_limit'])}, § 43)." if "closed_award" in r else ""))
    if results and results[0]["derivation"]:
        lines.insert(0, f"Geschätzter Auftragswert: {euro(results[0]['value'])}, nämlich {results[0]['derivation']}.")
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


def contradiction(text: str, decided: list[dict], deadline: dict | None) -> str | None:
    """The rule result that a finished answer ignores, None if it fits."""
    plain = text.replace("*", "")
    if decided and decided[0]["derivation"] and not any(abs(a - decided[0]["value"]) < 1.5 for a in amounts_in(plain)):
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
