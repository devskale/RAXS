"""Thresholds in force: RIS keeps the 2018 amounts in the text and the current ones in notes ("Anm. 1: ... ab 1.1.2026: ...").

`current(text, day)` writes the amount in force next to the old one, `facts(day)` lists the thresholds of §§ 12 and 185.
Both are plain rules, no language model. On 2026-12-23 § 12 matched all 185 amounts of the lean4austrianlaw calculator.
"""
from __future__ import annotations

import datetime
import functools
import json
import re
from pathlib import Path

CORPUS = Path(__file__).resolve().parents[1] / "corpus/bvergg_2018"
REGULATIONS = Path(__file__).resolve().parents[1] / "config/threshold_regulations.json"
NOTES = re.compile(r"\(_+\s*(Anm\. 1:.*)\)", re.S)


class UnreadableLaw(ValueError):
    """The text of the law no longer has the form the rules expect."""


def first(pattern: str, text: str, what: str) -> str:
    if found := re.search(pattern, text, re.M):
        return found[0]
    raise UnreadableLaw(f"{what} nicht gefunden")


@functools.cache
def documents() -> list[dict]:
    return json.loads((CORPUS / "manifest.json").read_text(encoding="utf-8"))["documents"]


def in_force(notes: str, day: datetime.date) -> dict[str, tuple[str, str]]:
    """Note number -> (amount, valid from) for the latest date not after `day`."""
    result = {}
    for number, body in re.findall(r"Anm\. (\d+): (.*?)(?=Anm\. \d+:|$)", notes, re.S):
        dated = [(datetime.date(int(y), int(m), int(d)), f"{int(d)}.{int(m)}.{y}", amount)
                 for d, m, y, amount in re.findall(r"ab (\d+)\.(\d+)\.(\d{4}): ([\d ]+?) Euro", body)]
        dated = [x for x in dated if x[0] <= day]
        if dated:
            _, since, amount = max(dated)
            result[number] = (amount, since)
    return result


def resolve_references(text: str, thresholds: dict[str, str]) -> str:
    """Add the amount where §§ 46, 47, 340 ... only refer to it. The wording of the law stays, additions are in [brackets].

    § 46 takes over the amount of § 12 Abs. 1 Z 1, not its limitation to the authorities in Anhang III.
    """
    def amount(m: re.Match) -> str:
        scope = ", für alle öffentlichen Auftraggeber, nicht nur jene in Anhang III" if m[1] == "1" else ""
        return f"{m[0]} [das sind {thresholds[m[1]]} Euro{scope}]" if m[1] in thresholds else m[0]
    text = re.sub(r"den in § 12 Abs\. 1 Z (\d) genannten Betrag", amount, text)
    return re.sub(r"Betrag gemäß § 12 Abs\. 1 Z (\d)(?:\*\))?",
                  lambda m: f"{m[0]} [{thresholds[m[1]]} Euro]" if m[1] in thresholds else m[0], text)


def thresholds_12(day: datetime.date | None = None) -> dict[str, str]:
    """Ziffer of § 12 Abs. 1 -> amount in force."""
    absatz = first(r"^\(1\) .*$", current(section("§ 12", day), day), "§ 12 Abs. 1")
    return dict(re.findall(r"(?:^| )([1-4])\. bei .*?mindestens ([\d ]*\d) Euro", absatz))


def current(text: str, day: datetime.date | None = None) -> str:
    match = NOTES.search(text)
    if not match:
        return text
    amounts = in_force(match[1], day or datetime.date.today())
    body = NOTES.sub("", text)
    return re.sub(r"[\d ]*\d Euro \(Anm\. (\d+)\)",
                  lambda m: f" {amounts[m[1]][0]} Euro [geltender Betrag seit {amounts[m[1]][1]}]" if m[1] in amounts else m[0], body)


@functools.lru_cache(maxsize=None)
def versions() -> dict[str, list[dict]]:
    """Section -> former wordings (written by lean_import.py)."""
    file = CORPUS / "versions.json"
    if not file.exists():  # without it, today's limits would silently be applied to old procedures
        raise RuntimeError(f"{file} is missing, run: python3 corpus_builder/lean_import.py")
    return json.loads(file.read_text(encoding="utf-8"))


@functools.lru_cache(maxsize=None)
def regulations() -> list[dict]:
    return json.loads(REGULATIONS.read_text(encoding="utf-8"))["regulations"]


def regulation(name: str, day: datetime.date) -> dict | None:
    """The regulation that replaced amounts of this section on this day."""
    return next((r for r in regulations() if r["from"] <= day.isoformat() <= r["to"] and name in r["amounts"]), None)


def former(name: str, day: datetime.date | None) -> dict | None:
    """The former wording of a section that applied on this day, None if today's wording did."""
    return next((v for v in versions().get(name, []) if v["from"] <= day.isoformat() <= v["to"]), None) if day else None


def former_text(name: str, day: datetime.date) -> str | None:
    """Its text with the amounts of the regulation in force that day."""
    if not (version := former(name, day)):
        return None
    text = version["text"]
    if "Schwellenwerteverordnung" not in text and not regulation(name, day):
        return text
    text = re.sub(r"\s*\(_{5,}.*\)\s*\Z", "", text, flags=re.S)  # the note names the amounts of the last regulation only
    if applied := regulation(name, day):
        for old, new in applied["amounts"][name].items():
            text = re.sub(rf"(?<!\d)(?<!\d ){old} Euro(?: \(Anm\. \d\))?", f"{new} Euro [statt {old} nach der {applied['name']}]", text)
    return re.sub(r" \(Anm\. \d\)", "", text)


def section(name: str, day: datetime.date | None = None) -> str:
    if day and (text := former_text(name, day)):
        return "\n" + text
    file = next((d["file"] for d in documents() if d["section"] == name), None)
    if not file:
        raise UnreadableLaw(f"{name} fehlt im Korpus")
    return (CORPUS / file).read_text(encoding="utf-8").split("\n---\n", 1)[1]


def facts(day: datetime.date | None = None) -> str:
    """Abs. 1 of §§ 12 and 185 with the amounts in force, and the authorities in Anhang III that § 12 refers to."""
    parts = []
    for name, who in (("§ 12", "öffentliche Auftraggeber"), ("§ 185", "Sektorenauftraggeber")):
        absatz = first(r"^\(1\) .*$", current(section(name, day), day), f"{name} Abs. 1")
        parts.append(f"{name} Abs. 1 ({who}): {absatz[4:]}")
    limit = thresholds_12(day).get("1")
    if not limit:
        raise UnreadableLaw("§ 12 Abs. 1 Z 1 nicht lesbar")
    if not former("§ 46", day):
        parts.append(f"Davon zu unterscheiden ist die Grenze der Direktvergabe (§ 46 Abs. 2 Z 2, § 47 Abs. 2 Z 1) bei Liefer- und Dienstleistungen: "
                     f"unter {limit} Euro für jeden öffentlichen Auftraggeber, ob in Anhang III genannt oder nicht. "
                     "Für besondere Dienstleistungen nach Anhang XVI gelten stattdessen die höheren Grenzen in § 151 Abs. 6.")
    listed = re.sub(r"\A.*?(?=1\. )", "", section("Anl. 3").split("> Anl. 3")[-1], flags=re.S).strip()
    parts.append(f"In Anhang III genannt sind nur diese zentralen öffentlichen Auftraggeber, also keine Länder, Städte oder Gemeinden: {listed}")
    return "\n".join(parts)
