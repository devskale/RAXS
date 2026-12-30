"""Explanatory notes ("Erläuterungen") to the government bills of 2018 and 2026: what the government meant by a provision.

They are not law. They have their own index, only passages on a section already found are used, and the statute goes before them.
"""
from __future__ import annotations

import functools
import json
import re
from pathlib import Path

import cases
from qmd_client import search

NOTES = Path(__file__).resolve().parents[1] / "corpus" / "notes"


AMOUNT = re.compile(r"\b(?:\d[\d .\u00a0]*\d (?:bzw\.|und|oder|bis) )?\d(?:[\d .\u00a0]*\d)?(?:,\d+)?(?:[ \u00a0](?:Millionen|Mio\.?))?[ \u00a0]?(?:Euro\b|EUR\b|€)|(?:\bEuro|\bEUR|€)[ \u00a0]?\d[\d .\u00a0]*\d")


@functools.cache
def manifest() -> dict:
    file = NOTES / "manifest.json"
    return json.loads(file.read_text(encoding="utf-8")) if file.exists() else {"documents": []}


@functools.cache
def by_id() -> dict[str, dict]:
    return {d["id"]: d for d in manifest()["documents"]}


@functools.cache
def by_file() -> dict[str, dict]:
    return {cases.key(d["file"]): d for d in manifest()["documents"]}


def text_of(entry: dict) -> str:
    return (NOTES / entry["file"]).read_text(encoding="utf-8").split("\n\n", 1)[1].strip()


def for_answer(entry: dict) -> str:
    """The text without the amounts of 2018: most limits have changed since, and the model repeats them although it is told not to."""
    return AMOUNT.sub("[Betrag von 2018, der geltende steht im Gesetz]", text_of(entry)) if entry["year"] == 2018 else text_of(entry)


def about(entry: dict) -> str:
    """"§ 46" or "§§ 43 bis 47": the sections of the passage."""
    numbers = [s.removeprefix("§ ") for s in entry["sections"]]
    if len(numbers) == 1:
        return f"§ {numbers[0]}"
    if len(numbers) > 2 and int(numbers[-1]) - int(numbers[0]) == len(numbers) - 1:
        return f"§§ {numbers[0]} bis {numbers[-1]}"
    return f"§§ {', '.join(numbers[:-1])} und {numbers[-1]}"


def label(entry: dict) -> str:
    return f"Erläuterungen {entry['year']} zu {about(entry)}"


def changed_since(entry: dict) -> list[str]:
    """Sections whose present wording is younger than the bill. Some parts of a new law come into force a year later."""
    return [s for s in entry["sections"] if cases.in_force_since().get(s, "") > f"{entry['year'] + 1}-12-31"]


def documents(question: str, sections: list[str], n: int = 3) -> list[dict]:
    """Best passages on the sections already found, in the shape of ask.retrieve plus `note`."""
    if not by_id():
        return []
    chosen, per_section = [], {}
    for hit in search(question, ["notes"], "vec", n=40, index="notes"):
        entry = by_file().get(cases.key(hit["file"].removeprefix("qmd://notes/")))
        own = [s for s in entry["sections"] if s in sections] if entry else []
        if own and per_section.get(own[0], 0) < 2:  # one section must not take every place
            per_section[own[0]] = per_section.get(own[0], 0) + 1
            chosen.append(entry)
        if len(chosen) == n:
            break
    return [{"file": label(d), "sectors": False, "classic": False, "note": d["id"], "title": d["heading"], "date": d["date"], "ris_url": d["ris_url"],
             "changed": changed_since(d), "body": for_answer(d)} for d in chosen]


def heading_note(hit: dict) -> str:
    if not hit.get("note"):
        return ""
    return " (kein Gesetzestext" + (f"; seither geändert: {', '.join(hit['changed'])}" if hit["changed"] else "") + ")"


def prompt_note(hits: list[dict]) -> str:
    """How the answer must treat the notes among the documents."""
    if not any(h.get("note") for h in hits):
        return ""
    return """
Erläuterungen: Dokumente mit der Überschrift „Erläuterungen 2018“ oder „Erläuterungen 2026“ sind die Begründung der Regierung zum Gesetzesentwurf. Sie sind kein Gesetz und kein Urteil:
Gesetz und Rechtssätze gehen ihnen vor. Klären sie, wie eine Bestimmung gemeint ist, stütze die Auslegung darauf und schreibe dazu „laut den Erläuterungen“ mit der Nummer in eckigen
Klammern. Was nur dort steht, gib nie als Gesetzestext aus. Beträge, Fristen und Prozentsätze entnimm immer dem Gesetz. Steht in der Überschrift „seither geändert“, prüfe am Gesetzestext,
ob die Stelle noch zutrifft; wenn nicht, übergehe sie. Helfen sie bei der Frage nicht, erwähne sie nicht.
"""
