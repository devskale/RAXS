#!/usr/bin/env python3
"""Fetch the holdings (Rechtssätze) of the Austrian courts on the BVergG 2018 from the RIS.

A Rechtssatz is the court's own short statement of a legal point, with case number, date and the sections it applies.
One Markdown file per holding in corpus/cases/<court>/, plus one manifest.json. The files stay local: they are gitignored.

  python3 corpus_builder/case_ingest.py                  # about 20 minutes: the RIS allows one request every two seconds
  python3 corpus_builder/case_ingest.py --per-court 5    # quick look at the format, goes to corpus/cases_sample
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import urllib.parse
from datetime import date
from pathlib import Path

import eu_cases
from ris_ingest import DEFAULT_DELAY_S, _extract_doc_records, _first_content_url, _http_get, _slugify, parse_ris_html

API = "https://data.bka.gv.at/ris/api/v2.6/Judikatur"
ROOT = Path(__file__).resolve().parents[1]
COURTS = {"Vwgh": "VwGH", "Vfgh": "VfGH", "Justiz": "OGH", "Lvwg": "LVwG"}  # the BVwG publishes full texts only
QUERIES = ({"Norm": "BVergG 2018"}, {"Suchworte": '"BVergG 2018"'})
BLOCKS = ("Leitsatz", "Rechtssatz", "Stammrechtssatz")  # the last one: the court repeats an earlier holding


def as_list(value) -> list[str]:
    """RIS gives one value, a list, or {"item": one or many}."""
    if isinstance(value, dict):
        value = value.get("item")
    if value is None:
        return []
    return [" ".join(str(v).split()) for v in (value if isinstance(value, list) else re.split(r";\s*", str(value))) if str(v).strip()]


def blocks(html: str) -> dict[str, str]:
    """{"Rechtssatz": text, ...}: every heading of the page with its text, without the spoken twins."""
    found = {}
    for part in re.split(r'(?=<div class="contentBlock">)', html)[1:]:
        heading = re.search(r"<h1[^>]*>(.*?)</h1>", part, re.S)
        if heading:
            name = re.sub(r"<[^>]+>", "", heading[1]).strip()
            text = parse_ris_html(f'<div class="contentBlock"><h1 class="Titel">Text</h1>{part[heading.end():]}')[1]
            found[name] = f"{found[name]}\n\n{text}" if name in found else text
    return found


def sections_of(norms: list[str]) -> list[str]:
    """["BVergG 2018 §151 Abs6", "BundesvergabeG 2018 §1, §2"] -> ["§ 151", "§ 1", "§ 2"]; other laws are left out."""
    numbers = [x for n in norms if re.match(r"(?:BVergG|BundesvergabeG) 2018\b", n) for x in re.findall(r"§+\s*(\d+[a-z]?)", n)]
    return [f"§ {n}" for n in dict.fromkeys(numbers)]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--per-court", type=int, help="only the first N holdings of every court")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    out = args.out or ROOT / ("corpus/cases_sample" if args.per_court else "corpus/cases")
    cache = ROOT / "corpus/.ris_cache"
    cache.mkdir(parents=True, exist_ok=True)
    last, documents, problems, seen = [0.0], [], [], {}

    for app, court in COURTS.items():
        refs: dict[str, dict] = {}
        for query in QUERIES:
            page = 1
            while True:
                url = f"{API}?" + urllib.parse.urlencode({"Applikation": app, **query, "Dokumenttyp.SucheInRechtssaetzen": "true",
                                                          "DokumenteProSeite": "OneHundred", "Seitennummer": page})
                found, total = _extract_doc_records(json.loads(_http_get(url, DEFAULT_DELAY_S, last)))
                refs |= {r["Data"]["Metadaten"]["Technisch"]["ID"]: r for r in found}
                if not found or page * 100 >= total or args.per_court:
                    break
                page += 1
        written = 0
        for ident, ref in list(refs.items())[:args.per_court]:
            data = ref["Data"]
            meta = data["Metadaten"]["Judikatur"]
            url = _first_content_url(data.get("Dokumentliste", {}).get("ContentReference"))
            if not url:
                problems.append(f"{court} {ident}: no document")
                continue
            file = cache / f"{ident}.html"
            if not file.exists():
                file.write_bytes(_http_get(url, DEFAULT_DELAY_S, last))
            parts = blocks(file.read_text(encoding="utf-8", errors="replace"))
            body = "\n\n".join(parts[b] for b in BLOCKS if parts.get(b)).strip()
            if len(body) < 40:
                problems.append(f"{court} {ident}: no text")
                continue
            norms, numbers = as_list(meta.get("Normen")), as_list(meta.get("Geschaeftszahl"))
            decided = str(meta.get("Entscheidungsdatum") or "")
            key = hashlib.sha256(re.sub(r"\W+", "", body).lower().encode()).hexdigest()[:16]
            if key in seen:  # courts repeat a holding word for word in later cases: keep one, note the others
                seen[key]["also"].append({"number": numbers[0] if numbers else ident, "date": decided})
                continue
            number = numbers[0] if numbers else ident
            organ = " ".join(str(data["Metadaten"]["Technisch"].get("Organ") or court).split())
            name = f"{court.lower()}/{_slugify(ident, 90)}.md"
            target = out / name
            target.parent.mkdir(parents=True, exist_ok=True)
            day = ".".join(reversed(decided.split("-")))
            target.write_text(f"# {court} {day}, {number}\n\nNormen: {'; '.join(norms)}\n\n{body}\n", encoding="utf-8")
            entry = {"file": name, "id": ident, "court": court, "organ": organ, "number": number, "date": decided, "norms": norms,
                     "sections": sections_of(norms), "also": [], "ecli": str(meta.get("EuropeanCaseLawIdentifier") or ""),
                     "ris_url": str(data["Metadaten"].get("Allgemein", {}).get("DokumentUrl") or url)}
            seen[key] = entry
            documents.append(entry)
            written += 1
        print(f"{court}: {len(refs)} found, {written} written", flush=True)
    european, failed = eu_cases.write(out, cache)  # not in the RIS
    documents += european
    problems += failed
    print(f"EuGH: {len(european)} written", flush=True)
    current = {d["file"] for d in documents}
    for old in out.glob("*/*.md"):  # holdings from an earlier run that the RIS no longer lists
        if old.relative_to(out).as_posix() not in current:
            old.unlink()
    out.mkdir(parents=True, exist_ok=True)
    (out / "manifest.json").write_text(json.dumps({"as_of": date.today().isoformat(), "documents": documents}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(documents)} holdings", *problems, sep="\n  ")
    return 0 if documents and len(problems) <= len(documents) // 50 else 1


if __name__ == "__main__":
    raise SystemExit(main())
