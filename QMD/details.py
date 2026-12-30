"""What do the amounts of a question stand for? A small model reads it, rules.py calculates.

People say "Tablets besorgt" or "auf jede entfallen 30 000 Euro", more ways than any list of words holds. The model only sorts the amounts that are already in the
question and names a few circumstances. It is asked twice, and only a reading that comes out the same both times counts, otherwise the words decide as before.
"""
from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor

log = logging.getLogger(__name__)
KNOWN: dict[str, dict] = {}  # question: reading, in memory only
MOST = 500

ROLES = {
    "preis": "Preis der Anschaffung oder Leistung, um die es jetzt geht, einmalig oder als Gesamtbetrag",
    "je_auftraggeber": "Anteil oder Preis, den jeder von mehreren Auftraggebern für sich zahlt",
    "je_stueck": "Preis für ein Stück, eine Stunde, einen Teil oder ein Los von mehreren gleichen",
    "pro_jahr": "Betrag, der jedes Jahr wieder anfällt und zur jetzigen Anschaffung oder Leistung gehört",
    "pro_monat": "Betrag, der jeden Monat wieder anfällt und zur jetzigen Anschaffung oder Leistung gehört",
    "frueher": "Preis eines früheren, schon abgeschlossenen Kaufs oder Auftrags neben der jetzigen Anschaffung",
    "frueher_laufend": "laufende Kosten aus einem früheren Kauf, nicht aus der jetzigen Anschaffung",
    "altes_stueck": "Wert einer alten Sache, die der Verkäufer der neuen zurücknimmt",
    "aufzahlung": "Geld, das der Auftraggeber zahlt und zu dem er noch eine alte Sache hergibt (nicht der volle Preis oder Listenpreis der neuen Sache)",
    "gesamtvorhaben": "Kosten eines ganzen Vorhabens, von dem hier nur ein Teil vergeben wird",
    "teil": "Wert dieses einen Teils, Loses oder Gewerks",
    "anderes": "alles andere, zum Beispiel Grenze, Bußgeld, Gebühr, Umsatz, Erlös aus einem Verkauf, Option, Betrag mit Umsatzsteuer neben dem ohne"}
PROMPT = """Lies die Angaben aus dieser Frage zum Vergaberecht heraus. Beantworte die Frage nicht und rechne nichts aus.

<frage>
{question}
</frage>

Beträge in der Reihenfolge, in der sie in der Frage stehen:
{amounts}

rollen: Ordne jeder Nummer genau eine Rolle zu:
{roles}
auftraggeber: Wie viele Auftraggeber (Gemeinden, Städte, Schulen …) kaufen zusammen in einem gemeinsamen Auftrag? Zähle den Fragesteller mit, wenn er zusammen mit anderen kauft („wir und zwei Nachbarorte“ = 3). 1, wenn nur einer kauft oder wenn mehrere getrennt voneinander kaufen. 0, wenn die Zahl fehlt.
gleichartig: Nur wenn es einen früheren Kauf gibt: "ja", wenn jetzt wieder das Gleiche oder etwas Ähnliches oder Zubehör dazu gekauft wird, "nein", wenn es etwas ganz anderes ist (früher Bauarbeiten, jetzt Computer). Sonst "nein".
nahestehend: Gehört die Firma, die den Auftrag bekommen soll, einem Menschen, der beim Auftraggeber mitentscheidet (zum Beispiel Bürgermeister, Gemeinderat, Amtsleiter), oder einem Angehörigen davon, wird sie von so jemandem geführt oder ist er daran beteiligt? Dann das Wort aus der Frage für diesen Menschen, sonst "". Eine Gemeinde, ein Land oder eine Firma ist kein Mensch. Ein gleicher Name allein genügt nicht, und sagt die Frage, dass sie nicht verwandt sind, gilt das.

Antworte als JSON: {{"rollen": {{{example}}}, "auftraggeber": 1, "gleichartig": "nein", "nahestehend": ""}}"""


def known(question: str) -> dict:
    """The reading of this question, {} if there is none. Never calls a model."""
    return KNOWN.get(question) or {}


def learn(question: str, amounts: list[float]) -> None:
    """Reads the question once; `known` returns the result from then on."""
    if not amounts or question in KNOWN:
        return
    with ThreadPoolExecutor(2) as pool:
        first, second = pool.map(lambda _: ask(question, amounts), range(2))
    if not first or first != second:
        return
    while len(KNOWN) >= MOST:
        KNOWN.pop(next(iter(KNOWN)), None)
    KNOWN[question] = first


def is_person(word: str, question: str) -> bool:
    """The word must be in the question and must not name an authority or a company."""
    return bool(word.strip()) and word.strip().lower() in question.lower() and not re.fullmatch(r"(?:\w+ )?(?:gemeinde|stadt|land|landes|bund|bundes|republik|verband|verein|\S*gmbh|\S*firma|\S*unternehmen|\S*betrieb)", word.strip(), re.I)


def ask(question: str, amounts: list[float]) -> dict | None:
    """{"roles": [(role, amount), ...] in the order of the question, "buyers": int or None, "similar": bool, "close": bool}, None if the answer does not fit the question."""
    from gateway import chat_json  # here, because rules.py also has to run where no model access is installed (lean_import.py)

    numbers = [str(i) for i in range(1, len(amounts) + 1)]
    try:
        found = chat_json(PROMPT.format(
            question=question, amounts="\n".join(f"{i}: {a:.2f} Euro".replace(".00 ", " ") for i, a in zip(numbers, amounts)),
            roles="\n".join(f'- "{k}": {v}' for k, v in ROLES.items()), example=", ".join(f'"{i}": "…"' for i in numbers)), task="small")
        roles, buyers = found["rollen"], found["auftraggeber"]
        if set(roles) != set(numbers) or not all(v in ROLES for v in roles.values()) or type(buyers) is not int:
            raise ValueError("does not fit the question")
        named = set(roles.values())
        return {"roles": [(roles[i], a) for i, a in zip(numbers, amounts)], "buyers": buyers if "je_auftraggeber" in named else None,
                "similar": "frueher" in named and found["gleichartig"] == "ja", "close": is_person(found["nahestehend"], question)}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        log.warning("details: %s", e)
        return None
