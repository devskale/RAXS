"""Interpretations ("Lesarten") from lean4austrianlaw: how open wording can be read, with the decisions and other laws behind it.

No lawyer has reviewed them. They have their own index, rank behind statute and holdings, and `note` marks every answer that uses one.
"""
from __future__ import annotations

import functools
import json
import re
from pathlib import Path

from cases import NUMBER
from qmd_client import search

READINGS = Path(__file__).resolve().parents[1] / "corpus" / "readings"
SUITABILITY = {f"§ {n}" for n in range(78, 88)} | {"Anl. 10", "Anl. 11"}  # one topic: a reading on one of them fits a question on any
NOTE = "Diese Antwort stützt sich auch auf eine Auslegung, die nicht juristisch geprüft ist"


@functools.cache
def manifest() -> dict:
    file = READINGS / "manifest.json"
    return json.loads(file.read_text(encoding="utf-8")) if file.exists() else {"documents": []}


@functools.cache
def by_id() -> dict[str, dict]:
    return {d["id"]: d for d in manifest()["documents"]}


def text_of(entry: dict) -> str:
    return (READINGS / entry["file"]).read_text(encoding="utf-8").split("\n\n", 1)[1].strip()


def fits(entry: dict, sections: set[str]) -> bool:
    """Is the reading about a section the search found? The search alone always returns something, even for unrelated questions."""
    own = set(entry["sections"])
    return bool(own & sections or own & SUITABILITY and sections & SUITABILITY)


def documents(question: str, sections: list[str], n: int = 2) -> list[dict]:
    """Best readings on the sections already found, in the shape of ask.retrieve plus `reading` and `url`."""
    if not by_id():
        return []
    found = [Path(h["file"]).stem.upper() for h in search(question, ["readings"], "vec", n=4, index="readings")]
    chosen = [by_id()[i] for i in found if i in by_id() and fits(by_id()[i], set(sections))][:n]
    return [{"file": f"Auslegung {d['id']} (lean4austrianlaw, nicht juristisch geprüft): {d['title']}", "sectors": False, "classic": False,
             "reading": d["id"], "title": d["title"], "url": d["url"], "body": text_of(d)} for d in chosen]


def prompt_note(hits: list[dict]) -> str:
    """How the answer must treat the readings among the documents."""
    if not any(h.get("reading") for h in hits):
        return ""
    return """
Auslegungen: Dokumente mit der Überschrift „Auslegung L…“ sind weder Gesetz noch Urteil. Sie fassen zusammen, wie eine offene Stelle gelesen werden kann, und nennen
Entscheidungen und andere Gesetze dazu. Gesetz und Rechtssätze gehen ihnen vor. Behandelt eine Auslegung genau den gefragten Fall und gibt es nichts Genaueres, übernimm ihr
Ergebnis und nenne ihre Nummer in eckigen Klammern, dazu die Entscheidung oder das andere Gesetz, auf das sie sich beruft. Du darfst dafür auch deren Inhalt wiedergeben,
aber nur, soweit er dort steht. Bezeichnet sie den Fall als offen oder strittig, sage das. Passt sie nicht zur Frage, erwähne sie nicht.
"""


def marks(text: str) -> set[str]:
    """Case numbers and names of laws in a text."""
    return {re.sub(r"\s", "", m[0]).rstrip(".") for m in NUMBER.finditer(text)} | set(re.findall(r"\bC-\d+/\d+|\b(?:[A-ZÄÖÜ]\w*(?:StG|VG|SVG)|BAO)\b", text))


def used(text: str, hits: list[dict]) -> list[dict]:
    """The supplied readings an answer rests on: named by source number ("[3]", "[2, 3]") or as "L30", or recognised by a decision
    or law that no other document contains. The model does not always name its source."""
    numbers = {int(n) for group in re.findall(r"\[(\d+(?:\s*(?:,|und)\s*\d+)*)\]", text) for n in re.findall(r"\d+", group)}
    elsewhere = marks(" ".join(h["file"] + " " + h["body"] for h in hits if not h.get("reading")))
    own = marks(text) - elsewhere
    return [h for i, h in enumerate(hits, 1) if h.get("reading") and (i in numbers or re.search(rf"\b{h['reading']}\b", text) or own & marks(h["body"]))]


def note(text: str, hits: list[dict]) -> str:
    """Closing remark for an answer that uses a reading, "" if it uses none. Added by rule, not left to the model."""
    names = [h["reading"] for h in used(text, hits)]
    return f"\n\n**Hinweis:** {NOTE} (lean4austrianlaw, {', '.join(names)})." if names else ""
