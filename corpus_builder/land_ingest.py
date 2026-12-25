#!/usr/bin/env python3
"""Fetch the nine state laws on procurement review (Vergaberechtsschutz) and their fee regulations from the RIS.

The 4th part of the BVergG 2018 covers contracting authorities of the federation only (§ 327). For states, cities and
municipalities the state laws apply. One Markdown file per § in corpus/land/<state>/, plus one manifest.json for all.

  python3 corpus_builder/land_ingest.py                 # about 12 minutes: the RIS allows one request every two seconds
  python3 corpus_builder/land_ingest.py --per-law 2     # quick look at the format
  python3 corpus_builder/land_ingest.py --check         # is the corpus still what the RIS has in force today? (20 seconds)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import urllib.parse
from datetime import date
from pathlib import Path

from ris_ingest import DEFAULT_DELAY_S, _extract_doc_records, _first_content_url, _http_get, _slugify, parse_ris_html

API = "https://data.bka.gv.at/ris/api/v2.6/Landesrecht"
ROOT = Path(__file__).resolve().parents[1]
STATES = json.loads((ROOT / "config/bundeslaender.json").read_text(encoding="utf-8"))["states"]
SHORT = {law["ris_number"]: law["short"] for entry in STATES.values() for law in entry["laws"]}


def table_rows(html: str) -> str:
    """Write every table row as one paragraph "procedure: amount".

    A row may hold several procedures and as many amounts; they are paired line by line, never guessed.
    """
    html = re.sub(r"<span[^>]*sr-only[^>]*>.*?</span>", "", html, flags=re.S)  # spoken twin of every number

    def row(m: re.Match[str]) -> str:
        cells = []
        for cell in re.findall(r"<t[dh]\b.*?</t[dh]>", m[0], re.S):
            lines = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>|&nbsp;", " ", part)).strip() for part in re.split(r"</p>|</div>|<br\s*/?>", cell)]
            if lines := [t for t in (re.sub(r"[ .…]{4,}$", "", line) for line in lines) if t]:
                cells.append(lines)
        if len(cells) > 1 and cells[-2] == ["€"]:
            cells[-2:] = [["€ " + cells[-1][0]]]
        if len(cells) > 1 and len({len(c) for c in cells}) == 1 and len(cells[0]) > 1:
            rows = list(zip(*cells))
        else:
            rows = [tuple(" ".join(c) for c in cells)]
        amount = r"(?:€|EUR|Euro)?\s*[\d.,\u00a0 –-]+\s*(?:€|EUR|Euro)?(?:,--)?"
        return "".join("<p>" + (" ".join(r[:-1]) + ": " + r[-1] if len(r) > 1 and re.fullmatch(amount, r[-1]) else " ".join(r)) + "</p>" for r in rows if r)
    return re.sub(r"<tr\b.*?</tr>", row, html, flags=re.S)


def tidy(title: str, body: str, section: str) -> tuple[str, str]:
    """The states format their texts differently: join table rows, number Absätze alike, drop repeated headings."""
    body = re.sub(r"\.{4,}|(?:\. ){4,}", " … ", body)
    body = re.sub(r"(?m)^(?:- )?\((\d+[a-z]?)\)\s*", r"(\1) ", body)
    body = re.sub(r"(?m)^\s*- (?=(?:\d+\.|[a-z]\)))", "", body)
    headings = [h.strip() for h in re.findall(r"(?m)^## (.+)$", body)]
    title = re.sub(r"^§\s*\d+[a-z]?\.?\s*", "", title).strip()
    if not title:
        title = next((h for h in headings if not re.match(r"§|\d+\.|[IVX]+\.", h)), "")
    body = re.sub(r"(?m)^## .+$", "", body).strip()
    body = re.sub(rf"\A{re.escape(section)}\.\s*", "", body)
    title = title.lstrip("*) ")
    first = body.split("\n", 1)[0].strip()
    if not title and len(first) < 120 and not re.search(r"^\(|[.:;,]$", first):  # Vorarlberg: title as a plain first line
        title = first
    if title:
        body = re.sub(rf"(?m)^\s*{re.escape(title)}\s*$", "", body, count=1)
    return title, re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]{2,}", " ", body)).strip()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--per-law", type=int, help="only the first N documents of every law")
    ap.add_argument("--out", type=Path, default=ROOT / "corpus/land")
    ap.add_argument("--check", action="store_true", help="only compare the corpus with the RIS; last line AKTUELL or NICHT AKTUELL")
    args = ap.parse_args()
    today, last, documents, problems = date.today().isoformat(), [0.0], [], []
    cache = ROOT / "corpus/.ris_cache"
    cache.mkdir(parents=True, exist_ok=True)

    listed: dict[tuple[str, int], list[dict]] = {}

    def listing(query: str) -> list[dict]:
        found, page = [], 1
        while True:
            if (query, page) not in listed:
                url = f"{API}?" + urllib.parse.urlencode({"Applikation": "LrKons", "Titel": query, "FassungVom": today, "DokumenteProSeite": "OneHundred", "Seitennummer": page})
                listed[query, page] = _extract_doc_records(json.loads(_http_get(url, DEFAULT_DELAY_S, last)))
            refs, total = listed[query, page]
            found += refs
            if not refs or page * 100 >= total:
                return found
            page += 1

    def in_force(query: str, number: str) -> list[dict]:
        return [r for r in listing(query) if str(r["Data"]["Metadaten"]["Landesrecht"]["LrKons"].get("Gesetzesnummer")) == number]

    def ids(refs: list[dict]) -> list[str]:
        return sorted(r["Data"]["Metadaten"]["Technisch"]["ID"] for r in refs)

    if args.check:
        local, changed = json.loads((args.out / "manifest.json").read_text(encoding="utf-8"))["ris_ids"], False
        for entry in STATES.values():
            for law in entry["laws"]:
                now = ids(in_force(law["ris_title"], law["ris_number"]))
                if not now:
                    raise SystemExit(f"RIS returned nothing for {law['short']}")
                have = local.get(law["ris_number"], [])  # none if the law was added to the list after the last import
                if now != have:
                    changed = True
                    print(f"{law['short']}: neu {sorted(set(now) - set(have))}, weg {sorted(set(have) - set(now))}")
        print("NICHT AKTUELL" if changed else "AKTUELL")
        return int(changed)

    ris_ids: dict[str, list[str]] = {}
    for state, entry in STATES.items():
        for law_entry in entry["laws"]:
            query, number = law_entry["ris_title"], law_entry["ris_number"]
            refs = in_force(query, number)
            ris_ids[number] = ids(refs)
            if not refs:
                problems.append(f"{state} {query} {number}: nothing found")
            for ref in refs[:args.per_law]:
                data = ref["Data"]
                land, tech = data["Metadaten"]["Landesrecht"], data["Metadaten"]["Technisch"]
                kons, law = land["LrKons"], " ".join(str(land["Kurztitel"]).split())
                section = str(kons.get("ArtikelParagraphAnlage") or "").strip() or "Text"
                url = _first_content_url(data.get("Dokumentliste", {}).get("ContentReference"))
                if section == "§ 0" or not url:
                    continue
                file = cache / f"{tech['ID']}.html"
                if not file.exists():
                    file.write_bytes(_http_get(url, DEFAULT_DELAY_S, last))
                title, body = parse_ris_html(table_rows(file.read_text(encoding="utf-8", errors="replace")))
                title, body = tidy(title, body, section)
                if re.fullmatch(r"\W*(?:§ \d+\w?\W*)?\W*(?:entfällt|entfallen)[^\n]*", body):  # repealed
                    continue
                if len(body) < 20:
                    problems.append(f"{state} {law} {section}: no text ({tech['ID']})")
                    continue
                name = f"{_slugify(state, 20)}/{number}_{_slugify(section, 25)}_{tech['ID']}.md"
                target = args.out / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(f"# {SHORT[number]}, {law} ({state}) — {section}{': ' + title if title else ''}\n\n{body}\n", encoding="utf-8")
                documents.append({"file": name, "state": state, "law": law, "short": SHORT[number], "kind": law_entry["kind"], "section": section,
                                  "title": title, "effective_from": str(kons.get("Inkrafttretensdatum") or ""), "as_of": today,
                                  "ris_url": str(data["Metadaten"].get("Allgemein", {}).get("DokumentUrl") or url),
                                  "sha256": hashlib.sha256(body.encode()).hexdigest()[:16]})
            print(f"{state}: {law if refs else query}, {len(refs)} documents", flush=True)
    (args.out / "manifest.json").write_text(json.dumps({"as_of": today, "ris_ids": ris_ids, "documents": documents}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(documents)} documents written", *problems, sep="\n  ")
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main())
