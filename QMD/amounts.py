"""Thresholds in force: RIS keeps the 2018 amounts in the text and the current ones in notes ("Anm. 1: ... ab 1.1.2026: ...").

`current(text, day)` writes the amount in force next to the old one, `facts(day)` lists the thresholds of §§ 12 and 185.
Both are plain rules, no language model. On 2026-12-23 § 12 matched all 185 amounts of the lean4austrianlaw calculator.
"""
from __future__ import annotations

import datetime
import json
import re
from pathlib import Path

CORPUS = Path(__file__).resolve().parents[1] / "corpus/bvergg_2018"
NOTES = re.compile(r"\(_+\s*(Anm\. 1:.*)\)", re.S)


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
    absatz = re.search(r"^\(1\) .*$", current(section("§ 12"), day), re.M)[0]
    return dict(re.findall(r"(?:^| )([1-4])\. bei .*?mindestens ([\d ]*\d) Euro", absatz))


def current(text: str, day: datetime.date | None = None) -> str:
    match = NOTES.search(text)
    if not match:
        return text
    amounts = in_force(match[1], day or datetime.date.today())
    body = NOTES.sub("", text)
    return re.sub(r"[\d ]*\d Euro \(Anm\. (\d+)\)",
                  lambda m: f" {amounts[m[1]][0]} Euro [geltender Betrag seit {amounts[m[1]][1]}]" if m[1] in amounts else m[0], body)


def section(name: str) -> str:
    documents = json.loads((CORPUS / "manifest.json").read_text(encoding="utf-8"))["documents"]
    file = next(d["file"] for d in documents if d["section"] == name)
    return (CORPUS / file).read_text(encoding="utf-8").split("\n---\n", 1)[1]


def facts(day: datetime.date | None = None) -> str:
    """Abs. 1 of §§ 12 and 185 with the amounts in force, and the authorities in Anhang III that § 12 refers to."""
    parts = []
    for name, who in (("§ 12", "öffentliche Auftraggeber"), ("§ 185", "Sektorenauftraggeber")):
        absatz = re.search(r"^\(1\) .*$", current(section(name), day), re.M)[0]
        parts.append(f"{name} Abs. 1 ({who}): {absatz[4:]}")
    limit = thresholds_12(day)["1"]
    parts.append(f"Davon zu unterscheiden ist die Grenze der Direktvergabe (§ 46 Abs. 2 Z 2, § 47 Abs. 2 Z 1) bei Liefer- und Dienstleistungen: "
                 f"unter {limit} Euro für jeden öffentlichen Auftraggeber, ob in Anhang III genannt oder nicht. "
                 "Für besondere Dienstleistungen nach Anhang XVI gelten stattdessen die höheren Grenzen in § 151 Abs. 6.")
    listed = re.sub(r"\A.*?(?=1\. )", "", section("Anl. 3").split("> Anl. 3")[-1], flags=re.S).strip()
    parts.append(f"In Anhang III genannt sind nur diese zentralen öffentlichen Auftraggeber, also keine Länder, Städte oder Gemeinden: {listed}")
    return "\n".join(parts)
