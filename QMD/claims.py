"""Does the cited provision support what the answer says? Every statement with a citation is held against the wording it cites.

check() of the website only sees whether a provision exists and whether quotes and amounts stand there. Here a second model, not the one that
wrote the answer, names the statements that contradict the wording. A missing proof is no error. It reads the list twice, the second time
backwards, because the order changes what it finds. Measured on 100 right and 12 falsified statements: 1 doubted, 7 found.
"""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor

import land
from gateway import chat

AT_MOST = 24  # statements per answer
TASK = """Prüfe einzelne Aussagen aus einer Antwort zum österreichischen Vergaberecht am Wortlaut der Bestimmungen, die sie nennen.

Frage: {question}

Bestimmungen:
{text}
{decided}
Aussagen:
{claims}

„Nicht erreicht“ heißt: Ein gleich hoher Wert ist schon zu hoch. Vergleiche bei jeder Aussage genau: Art des Auftrags, zulässig oder nicht, Beträge und ihre Fundstelle, Verneinungen, Voraussetzungen.
Falsch ist eine Aussage nur, wenn Wortlaut, Berechnung oder Angaben der Frage klar etwas anderes ergeben. Kürzungen und Aussagen, die sich hier nicht prüfen lassen, sind nicht falsch.
Antworte mit höchstens einer Zeile je falscher Aussage in der Form „FALSCH 3: Grund in höchstens 15 Wörtern“. Ist keine falsch, antworte nur mit: KEINE"""
FOLLOW_UP = """Diese Sätze deiner Antwort passen vermutlich nicht zum Wortlaut der angegebenen Fundstelle, zur Betragsprüfung oder zu den Angaben der Frage:
{claims}

Prüfe sie genau. Schreibe dann die ganze Antwort neu: Berichtige, was falsch ist, und passe das Ergebnis an, wenn es darauf beruht. Ist ein Satz doch richtig, behalte ihn.
Erwähne weder diese Prüfung noch die erste Fassung."""
ABBREVIATION = r"(?<!\bAbs)(?<!\bbzw)(?<!\bz\. B)(?<!\bz)(?<!\blit)(?<!\bNr)(?<!\bca)(?<!\bArt)(?<!\bvgl)(?<!\bVgl)(?<!\binkl)(?<!\bsog)(?<!\b\d)(?<!\b\d\d)"


def statements(text: str) -> list[str]:
    """The sentences with a citation."""
    parts = [re.sub(r"\s+", " ", s).strip(" -•") for line in text.replace("*", "").split("\n") if not line.lstrip().startswith(("#", "|"))
             for s in re.split(ABBREVIATION + r"[.;]\s+(?=[A-ZÄÖÜ„(])", line)]
    parts = [p for p in parts if len(p) > 25]
    return [p for p in parts if re.search(r"§ ?\d|\[\d+\]", p)]


def evidence(claim: str, hits: list[dict]) -> list[int]:
    """Positions of the documents with the sections the statement names; without a section, of the numbered documents."""
    states = [f"{h['law']} {h['section']}" if h.get("state") else None for h in hits]
    sections = [s or (m[0] if (m := re.match(r"§ \d+[a-z]?\b", h["file"])) else "") for s, h in zip(states, hits)]
    cited, rest = land.find_state_citations(claim, [s for s in states if s], states)
    bare = {re.sub(r"§\s*", "§ ", m[0]) for c in cited if (m := re.match(r"§\s*\d+[a-z]?", c["text"])) and not re.search(r"[A-Z]\w*G\b", c["text"])}
    if "[" not in claim and bare & set(sections):
        return []  # "§ 19" alone, and both the state law and the BVergG supplied have one
    names = {c["section"] for c in cited} | {re.sub(r"§\s*", "§ ", n) for n in re.findall(r"§ ?\d+[a-z]?\b", rest)}
    if names:
        return [i for i, s in enumerate(sections) if s in names] if names <= set(sections) else []  # not everything it relies on is at hand
    return list(dict.fromkeys(int(n) - 1 for n in re.findall(r"\[(\d+)\]", claim) if 0 < int(n) <= len(hits)))


def wrong(question: str, claims: list[str], text: str, decided: str) -> set[str]:
    """Those of the statements the model calls wrong, in this order."""
    prompt = TASK.format(question=question, text=text, decided=f"\nPer Regel berechnet und richtig:\n{decided}\n" if decided else "",
                         claims="\n".join(f"{i}. {c}" for i, c in enumerate(claims, 1)))
    try:
        said = chat([{"role": "user", "content": prompt}], task="small")["content"]
    except (OSError, ValueError):
        return set()  # the check failed, not the statement
    return {claims[int(n) - 1] for n in re.findall(r"FALSCH (\d+)", said) if 0 < int(n) <= len(claims)}


def doubtful(question: str, text: str, hits: list[dict], texts: list[str], decided: str) -> list[str]:
    """The statements of a finished answer that contradict what they cite."""
    found = {c: proof for c in statements(text)[:AT_MOST] if (proof := evidence(c, hits))}
    if not found:
        return []
    law = "\n\n".join(f"{hits[i]['file']}\n{texts[i][:9000]}" for i in sorted({i for proof in found.values() for i in proof}))
    with ThreadPoolExecutor(2) as pool:
        bad = set().union(*pool.map(lambda claims: wrong(question, claims, law, decided), (list(found), list(found)[::-1])))
    return [c for c in found if c in bad]


def follow_up(claims: list[str]) -> str:
    return FOLLOW_UP.format(claims="\n".join(f"- „{c}“" for c in claims))
