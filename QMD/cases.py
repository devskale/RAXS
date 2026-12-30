"""Court decisions: holdings (Rechtssätze) of VwGH, VfGH, OGH and the state administrative courts on the BVergG 2018,
and the few decisions of the ECJ in config/eugh_decisions.json.

They have their own index, so they never displace the statute. A holding interprets the law; amounts and deadlines still come from the statute.
"""
from __future__ import annotations

import functools
import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from qmd_client import search

CASES = Path(__file__).resolve().parents[1] / "corpus" / "cases"
NUMBER = re.compile(r"\b(?:R[aso]|Fr|Fe|E|G|V|\d{1,2}\s?(?:ObA|Ob|Os|Nc))\s?\d{1,5}/\d{2,4}(?:/\d{4})?[a-z]?\b"
                    r"|\bW\d{2,3}\s\d{7}-\d+|\b\d{4}/\d{2}/\d{4}\b"  # BVwG; VwGH until 2013
                    r"|\bC-\d{1,4}/\d{2}\b"
                    r"|\b(?:LVwG|VGW|KLVwG|E)\s(?!\d\d\.\d\d\.\d{4})[A-Z]?\s?\d[\w.]*[-/][-\w./]*\d|\b(?:LVwG|VGW|KLVwG)[-/][-\w./]*\d")


@functools.cache
def manifest() -> dict:
    file = CASES / "manifest.json"
    return json.loads(file.read_text(encoding="utf-8")) if file.exists() else {"documents": []}


def key(file: str) -> str:
    """QMD changes the spelling of file names, letters and digits stay."""
    return re.sub(r"[^a-z0-9]", "", file.lower())


@functools.cache
def by_file() -> dict[str, dict]:
    return {key(d["file"]): d for d in manifest()["documents"]}


@functools.cache
def by_id() -> dict[str, dict]:
    return {d["id"]: d for d in manifest()["documents"]}


def text_of(entry: dict) -> str:
    """The holding alone, without the heading and the list of norms."""
    return (CASES / entry["file"]).read_text(encoding="utf-8").split("\n\n", 2)[2].strip()


def label(entry: dict) -> str:
    return f"{entry['court']} {'.'.join(reversed(entry['date'].split('-')))}, {entry['number']}"


@functools.cache
def in_force_since() -> dict[str, str]:
    """{"§ 46": "2026-03-01", ...}: since when the present wording of every section applies."""
    found = {}
    for file in (CASES.parent / "bvergg_2018").glob("*.md"):
        head = file.read_text(encoding="utf-8")[:1500]
        section, since = re.search(r'(?m)^section: "(.+)"', head), re.search(r'(?m)^effective_from: "(\d{4}-\d\d-\d\d)"', head)
        if section and since:
            found[section[1]] = since[1]
    return found


def changed_since(entry: dict) -> list[str]:
    """Sections the holding applies whose present wording is younger than the decision. The ECJ interprets Union law, not the section."""
    if entry.get("court") == "EuGH":
        return []
    return [s for s in entry["sections"] if in_force_since().get(s, "") > entry["date"]]


def asked_year(question: str) -> str | None:
    """The year if the question asks for decisions of one year."""
    years = set(re.findall(r"(?<![/\d.])\b(20[12]\d)\b(?!\s*(?:Euro|EUR|€))", re.sub(r"\b(?:BVerg\w*|\w*gesetz\w*|\w+G)\s*20\d\d", "", question, flags=re.I)))
    about = re.search(r"VwGH|VfGH|OGH|LVwG|\w*gerichtshof|\burteil|erkenntnis|rechtsprechung|\bentschied|\bentscheidung(?:en)? (?:des|der) \w*gericht", question, re.I)
    return years.pop() if about and len(years) == 1 and not NUMBER.search(question) else None


def documents(question: str, queries: list[str] = (), sections: list[str] = (), n: int = 6) -> list[dict]:
    """Best holdings, in the shape of ask.retrieve plus `case`, `date`, `number`, `ris_url`.

    `sections`: the sections already found in the statute; a holding on one of them ranks higher.
    """
    if not by_file():
        return []
    with ThreadPoolExecutor(3) as pool:
        lists = list(pool.map(lambda q: search(q, ["cases"], "vec", n=30, index="cases"), [question, *queries][:4]))
    scores: dict[str, float] = {}
    for i, hits in enumerate(lists):
        for rank, hit in enumerate(hits, 1):
            k = key(hit["file"].removeprefix("qmd://cases/"))
            if k in by_file():
                scores[k] = scores.get(k, 0) + (2 if i == 0 else 1) / (20 + rank)  # the question itself counts twice
    for k in scores:
        if set(by_file()[k]["sections"]) & set(sections):
            scores[k] *= 1.5
        if by_file()[k]["court"] != "LVwG":  # the supreme courts have the last word
            scores[k] *= 1.2
    chosen, per_case, year = [], {}, asked_year(question)
    for k in sorted(scores, key=scores.get, reverse=True):
        entry = by_file()[k]
        if year and not entry["date"].startswith(year):
            continue
        if per_case.get(entry["number"], 0) < 3:  # one decision must not take every place
            per_case[entry["number"]] = per_case.get(entry["number"], 0) + 1
            chosen.append(entry)
        if len(chosen) == n:
            break
    return [{"file": label(d), "sectors": False, "classic": False, "case": d["id"], "date": d["date"], "number": d["number"],
             "norms": d["norms"], "ris_url": d["ris_url"], "changed": changed_since(d), "body": text_of(d)} for d in chosen]


def heading_note(hit: dict) -> str:
    """Warning behind the heading of a decision that is older than the present wording of a section it applies."""
    if not hit.get("case"):
        return ""
    since = "; ".join(f"{s} gilt in der heutigen Fassung erst seit {'.'.join(reversed(in_force_since()[s].split('-')))}" for s in hit["changed"])
    return " (Rechtssatz" + (f"; älter als die geltende Fassung: {since}" if since else "") + ")"


def prompt_note(hits: list[dict], question: str) -> str:
    """How the answer must treat the decisions among the documents."""
    asked = sorted({m[0] for m in NUMBER.finditer(question)})
    missing = [n for n in asked if not any(re.sub(r"\s", "", n) in re.sub(r"\s", "", h["file"] if h.get("case") else h["body"]) for h in hits if h.get("case") or h.get("reading") or h.get("note"))]
    note = f"\nDie Entscheidung {', '.join(missing)} liegt nicht vor. Sage das und schreibe ihr keinen Inhalt zu.\n" if missing else ""
    if any(h.get("case") for h in hits):
        note += """
Gerichtsentscheidungen: Einige Dokumente sind Rechtssätze von Gerichten. Sie legen das Gesetz aus. Beantwortet ein Rechtssatz die Frage, stütze die Antwort darauf und nenne
Gericht, Datum und Geschäftszahl genau wie in der Überschrift. Passt keiner zur Frage, erwähne keinen. Beträge, Fristen und Gebühren entnimm immer dem Gesetz,
nie einem Rechtssatz. Widersprechen sich Gesetz und Rechtssatz, gilt das Gesetz, außer bei einer Entscheidung des EuGH: Sie legt das Unionsrecht aus und geht
Gesetz und österreichischen Gerichten vor. VwGH, VfGH und OGH gehen einem Landesverwaltungsgericht (LVwG) vor.
Steht bei verwendeten Entscheidungen „älter als die geltende Fassung“, schreibe das nicht in den Text, sondern einmal als Schlusssatz in eigenen Worten: Die Entscheidung
(Geschäftszahl) ist älter als die heutige Fassung von § X und kann eine frühere betreffen.
Betreffen mehrere Rechtssätze die Frage, folge dem, der sie am genauesten beantwortet, und bei Unterschieden dem höheren Gericht.
Fragt jemand nach Entscheidungen eines bestimmten Jahres, nenne nur solche, deren Datum in der Überschrift in dieses Jahr fällt. Die Jahreszahl in der Geschäftszahl
ist nicht das Jahr der Entscheidung.
Fragt jemand nach einem Urteil und keiner der Rechtssätze behandelt genau das, sage, dass dazu keiner vorliegt.
"""
    return note


def invented(text: str, hits: list[dict], question: str = "") -> list[str]:
    """Case numbers in the answer that no supplied document contains."""
    supplied = re.sub(r"\s", "", question + " ".join(h["file"] + h["body"] for h in hits))
    return sorted({m[0] for m in NUMBER.finditer(text) if re.sub(r"\s", "", m[0]).rstrip(".") not in supplied})


def wrong_dates(text: str, hits: list[dict]) -> list[str]:
    """Supplied decisions that the answer cites with another date ("VwGH 25.06.2024, Ra 2023/04/0060")."""
    dates: dict[str, list[str]] = {}
    for h in hits:
        if h.get("case"):  # one case number can have several decisions, first a provisional one, then the final one
            dates.setdefault(re.sub(r"\s", "", h["number"]), []).append(h["date"])
    wrong = []
    for m in re.finditer(rf"(\d{{1,2}})\.\s?(\d{{1,2}})\.\s?(\d{{4}}),?\s+(?:Zl\.?\s+|GZ\s+)?({NUMBER.pattern})", text.replace("*", "")):
        right = dates.get(re.sub(r"\s", "", m[4]))
        if right and f"{m[3]}-{int(m[2]):02}-{int(m[1]):02}" not in right:
            wrong.append(f"{m[4]} ist vom {' und '.join('.'.join(reversed(d.split('-'))) for d in dict.fromkeys(right))}")
    return list(dict.fromkeys(wrong))
