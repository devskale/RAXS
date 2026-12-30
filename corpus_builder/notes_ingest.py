#!/usr/bin/env python3
"""Fetch the explanatory notes ("Erläuterungen") to the government bills behind the BVergG 2018 from the RIS -> corpus/notes.

They say what the government meant by a provision. They are not law, and Parliament may have changed the bill afterwards.
One Markdown file per passage, plus manifest.json with the sections every passage explains. The files stay local: they are gitignored.

  uv run python corpus_builder/notes_ingest.py     # seconds
"""
from __future__ import annotations

import json
import re
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

from ris_ingest import DEFAULT_DELAY_S, RIS_API_BASE, _extract_doc_records, _http_get

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "corpus" / "notes"
BILLS = {2018: "Vergaberechtsreformgesetz 2018", 2026: "Vergaberechtsgesetz 2026"}
LONGEST = 1500  # characters of a passage: one thought, so that the search can tell them apart
SHORTEST = 80  # "Siehe die Ausführungen zu § 46." helps nobody
LAST_SECTION = 382


def as_list(value) -> list:
    return value if isinstance(value, list) else [value] if value else []


def sections_of(heading: str) -> list[str]:
    """"Zu den Z 31 und 107 (§§ 46 Abs. 4 und 5 sowie 213 Abs. 4)" -> ["§ 46", "§ 213"]."""
    found: list[int] = []
    for sign, part in re.findall(r"(§§?)([^§(:]*)", heading):
        last, below, span = 0, False, False  # below: the number belongs to an Absatz or a Ziffer
        for word in re.findall(r"\d+[a-z]*|[A-Za-z]+", part):
            if word[0].isdigit():
                n = int(re.match(r"\d+", word)[0])
                if not below and last < n <= LAST_SECTION and (sign == "§§" or not last):
                    found += range(last + 1, n + 1) if span and last else [n]
                    last = n
                below, span = False, False
            elif word in ("Abs", "Z", "lit", "sublit"):
                below = True
            elif word == "bis":
                span = True
    return [f"§ {n}" for n in dict.fromkeys(found)]


def blocks(xml: bytes) -> list[tuple[str, str]]:
    """[("heading" or "article" or "text", text), ...] in the order of the document."""
    def walk(node):
        tag = node.tag.rsplit("}", 1)[-1]
        if tag in ("ueberschrift", "absatz", "listelem"):
            for x in node.iter():
                if x.tag.rsplit("}", 1)[-1] == "gdash":
                    x.text = "–"
            text = " ".join("".join(node.itertext()).split())
            kind = {"erll": "heading", "erlz": "article"}.get(node.get("typ"), "text") if tag == "ueberschrift" else "text"
            if text and node.get("typ") != "kz":
                yield kind, text
            return
        for child in node:
            yield from walk(child)
    return list(walk(ET.fromstring(xml)))


def passages(found: list[tuple[str, str]]) -> list[dict]:
    """The special part on the BVergG 2018, cut into passages: {"sections", "heading", "text"}."""
    result, inside, heading, sections = [], False, "", []
    for kind, text in found:
        if article := re.match(r"Zu Art\. \d+ \((.*)", text):
            inside, sections = bool(re.match(r"(?:Änderung des )?Bundesvergabegesetz(?:es)? 2018\b", article[1])), []
            continue
        if not inside:
            continue
        own = re.match(r"Zu (?:den )?(?:Z |§)[^:]{0,250}:", text)
        if own and (named := sections_of(own[0])):
            heading, sections = own[0].rstrip(":"), named
            text = text[own.end():].strip()
            result.append({"sections": sections, "heading": heading, "text": ""})
        elif kind == "heading" and not own:
            continue  # "Zum 2. Teil", nothing about one section
        if not sections or not text:
            continue
        if result[-1]["text"] and len(result[-1]["text"]) + len(text) > LONGEST:
            result.append({"sections": sections, "heading": heading, "text": ""})
        result[-1]["text"] = f"{result[-1]['text']}\n\n{text}".strip()
    return [p for p in result if len(p["text"]) >= SHORTEST]


def main() -> int:
    cache, last, documents = ROOT / "corpus/.ris_cache", [0.0], []
    cache.mkdir(parents=True, exist_ok=True)
    texts = {}
    for year, title in BILLS.items():
        url = f"{RIS_API_BASE}?" + urllib.parse.urlencode({"Applikation": "RegV", "Titel": title})
        records, _ = _extract_doc_records(json.loads(_http_get(url, DEFAULT_DELAY_S, last)))
        bill = next((r["Data"] for r in records if r["Data"]["Metadaten"]["Bundesrecht"].get("Kurztitel") == title), None)
        notes = next((c for c in as_list(bill and bill["Dokumentliste"]["ContentReference"]) if c["Name"] == "Erläuterungen"), None)
        address = next((u["Url"] for u in as_list(notes and notes["Urls"]["ContentUrl"]) if u["DataType"] == "Xml"), None)
        if not address:
            raise SystemExit(f"No explanatory notes found for {title}")
        file = cache / f"notes_{year}.xml"
        if not file.exists():
            file.write_bytes(_http_get(address, DEFAULT_DELAY_S, last))
        parts, count = passages(blocks(file.read_bytes())), {}
        if len(parts) < 100:
            raise SystemExit(f"Only {len(parts)} passages in the notes of {year}, has their layout changed?")
        meta = bill["Metadaten"]
        for p in parts:
            first = p["sections"][0].removeprefix("§ ")
            count[first] = count.get(first, 0) + 1
            ident = f"EB{year}-{first}-{count[first]}"
            texts[f"{ident}.md"] = f"# Erläuterungen {year}: {p['heading']}\n\n{p['text']}\n"
            documents.append({"file": f"{ident}.md", "id": ident, "year": year, "bill": title, "date": meta["Bundesrecht"]["RegV"]["Beschlussdatum"],
                              "sections": p["sections"], "heading": p["heading"], "ris_url": meta["Allgemein"]["DokumentUrl"]})
        print(f"{year}: {len(parts)} passages on {len({s for p in parts for s in p['sections']})} sections")
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("EB*.md"):
        if old.name not in texts:
            old.unlink()
    for name, text in texts.items():
        (OUT / name).write_text(text, encoding="utf-8")
    (OUT / "manifest.json").write_text(json.dumps({"as_of": date.today().isoformat(), "documents": documents}, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
