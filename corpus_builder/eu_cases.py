"""Decisions of the European Court of Justice for corpus/cases, in the shape case_ingest.py writes.

The RIS has Austrian courts only. config/eugh_decisions.json names the decisions and the paragraphs (Randnummern) that carry the holding,
the wording comes from the Publications Office of the EU.
"""
from __future__ import annotations

import json
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

from ris_ingest import USER_AGENT

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config/eugh_decisions.json"
SOURCE = "https://publications.europa.eu/resource/celex/{celex}"
PAGE = "https://eur-lex.europa.eu/legal-content/DE/TXT/?uri=CELEX:{celex}"
XHTML = "{http://www.w3.org/1999/xhtml}"


def fetch(celex: str) -> bytes:
    headers = {"User-Agent": USER_AGENT, "Accept": "application/xhtml+xml", "Accept-Language": "de"}
    with urllib.request.urlopen(urllib.request.Request(SOURCE.format(celex=celex), headers=headers), timeout=60) as resp:
        return resp.read()


def paragraphs(xhtml: bytes) -> dict[int, str]:
    """{59: "Daraus folgt, dass ...", ...}: every numbered paragraph of the judgment. Each one is a table row: number, text."""
    found = {}
    for row in ET.fromstring(xhtml).iter(f"{XHTML}tr"):
        cells = [" ".join("".join(c.itertext()).split()) for c in row.findall(f"{XHTML}td")]
        number = row.find(f"{XHTML}td/{XHTML}p[@id]")
        if len(cells) == 2 and number is not None and number.get("id") == f"point{cells[0]}":
            found[int(cells[0])] = cells[1].replace("\u2011", "-")  # case numbers are written with a non-breaking hyphen
    return found


def write(out: Path, cache: Path) -> tuple[list[dict], list[str]]:
    """Writes one file per decision, returns (manifest entries, problems)."""
    documents, problems = [], []
    for d in json.loads(CONFIG.read_text(encoding="utf-8"))["decisions"]:
        file = cache / f"{d['celex']}.xhtml"
        if not file.exists():
            file.write_bytes(fetch(d["celex"]))
        text = paragraphs(file.read_bytes())
        if missing := [n for n in d["paragraphs"] if n not in text]:
            problems.append(f"EuGH {d['number']}: paragraphs {missing} not found")
            continue
        name = f"eugh/{d['celex']}.md"
        target = out / name
        target.parent.mkdir(parents=True, exist_ok=True)
        body = "\n\n".join(f"Rn. {n}: {text[n]}" for n in d["paragraphs"])
        day = ".".join(reversed(d["date"].split("-")))
        target.write_text(f"# EuGH {day}, {d['number']}\n\nNormen: {'; '.join(d['norms'])}\n\n{body}\n", encoding="utf-8")
        documents.append({"file": name, "id": d["celex"], "court": "EuGH", "organ": "Gerichtshof der Europäischen Union (EuGH)", "number": d["number"],
                          "date": d["date"], "norms": d["norms"], "sections": d["sections"], "also": [], "ecli": "", "ris_url": PAGE.format(celex=d["celex"])})
    return documents, problems
