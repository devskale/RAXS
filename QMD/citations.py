"""Reads references to sections of the BVergG 2018 in German legal text (rules only)."""
from __future__ import annotations

import re

# "§ 879 ABGB" or "§ 5 des Strafgesetzbuches" is another law, "§ 144 BVergG 2018" is this one
OTHER_LAW = re.compile(r"\s*(?:BVergG(?:Konz|VS)|(?!BVergG)[A-ZÄÖÜ][\wäöüÄÖÜ]*(?:G|GB|O)\b|(?:des|der)\s+[A-ZÄÖÜ]\w*(?:gesetz|ordnung)\w*)")
NUMBER = re.compile(r"\s*(\d+[a-z]?)\b")
ABSATZ = re.compile(r"\s*(?:Abs\.?|Absatz)\s*(\d+[a-z]?)\b((?:\s*(?:und|oder|bis|sowie)\s+(?:Abs\.\s*)?\d+[a-z]?\b(?!\s*(?:Abs\.|Z\s)))*)")
ABSATZ_LIST = re.compile(r"(?:\s*,\s*\d+[a-z]?\b)+(?:\s*(?:und|oder|bis)\s+\d+[a-z]?\b)?")
DETAIL = re.compile(r"\s*(?:Z|lit\.)\s*(\w+)\b(?:\s*(?:,|und|oder|bis)\s*(?:Z\s*|lit\.\s*)?(?:\d+|[a-z])\b(?!\s*Abs\.))*")
NEXT = re.compile(r"\s*(,|und|oder|bis|sowie)\s*(?:§+\s*)?(?=\d)")
START = re.compile(r"(§§?)(?=\s*\d)|\b(?:Anhang|Anl\.|Anlage)\s+(\d+|[IVX]+)\b")
ROMAN = {"I": 1, "V": 5, "X": 10}


def key(name: str) -> str:
    """ "144", "§144", "Anhang XVI", "Anl. 16" -> the section name used in the corpus."""
    name = re.sub(r"^BVergG(?: 2018)?|BVergG(?: 2018)?$", "", name.strip()).strip()
    if m := re.fullmatch(r"(?:Anhang|Anl\.?|Anlage)\s*(\d+|[IVXivx]+)", name, re.I):
        return f"Anl. {m[1] if m[1].isdigit() else roman(m[1].upper())}"
    if m := re.fullmatch(r"(?:§+|par\.?)?\s*(\d+[a-z]?)", name, re.I):
        return f"§ {m[1].lower()}"
    raise KeyError(name)


def roman(text: str) -> int:
    values = [ROMAN[c] for c in text]
    return sum(-v if v < max(values[i:]) else v for i, v in enumerate(values))


def find_citations(text: str, every_wording: bool = False) -> list[dict]:
    """Sections of this law named in a text, in order, without repeats. Reads lists: "§§ 4 Abs. 1, 5 bis 10 und 13".

    `every_wording` keeps "§ 46 Abs. 2" and "§ 46 Abs. 2 Z 1" apart, which the website needs to link both.
    """
    found: dict[tuple, dict] = {}
    pos = 0
    while start := START.search(text, pos):
        pos = start.end()
        if start[2]:
            name = key(f"Anl. {start[2]}")
            found.setdefault((name, None, every_wording and start[0]), {"text": start[0], "section": name, "absatz": None, "ziffer": None})
            continue
        several, items, joined = start[1] == "§§", [], None
        while number := NUMBER.match(text, pos):
            begin, pos = number.start(1), number.end()
            absatz = ABSATZ.match(text, pos)
            if absatz:
                pos = absatz.end()
                if not several and (more := ABSATZ_LIST.match(text, pos)):
                    pos = more.end()
            if detail := DETAIL.match(text, pos):
                pos = detail.end()
            ziffer = detail[1] if detail and detail[1].isdigit() else None
            if joined == "bis" and number[1].isdigit() and items[-1][0].isdigit():
                items += [(str(n), None, None, f"§ {n}") for n in range(int(items[-1][0]) + 1, int(number[1]))]
            items.append((number[1], absatz and absatz[1], ziffer, "§ " * bool(items) + text[start.start() if not items else begin:pos]))
            following = NEXT.match(text, pos) if several else None
            if not following:
                break
            joined, pos = following[1], following.end()
        if OTHER_LAW.match(text, pos):
            continue
        for number_, absatz_, ziffer_, label in items:
            found.setdefault((f"§ {number_}", absatz_, every_wording and label), {"text": label.strip(), "section": f"§ {number_}", "absatz": absatz_, "ziffer": ziffer_})
    return list(found.values())
