#!/usr/bin/env python3
"""Build the corpus from the published lean4austrianlaw dataset (default source, seconds instead of ~15 min).

  python3 corpus_builder/lean_import.py                      # BVergG 2018 -> corpus/bvergg_2018
  python3 corpus_builder/lean_import.py --list
  python3 corpus_builder/lean_import.py --kennung bverggkonz2018 --out corpus/bverggkonz_2018

Same output format as ris_ingest.py. Source: RIS, Bundeskanzleramt, CC BY 4.0 (not legally binding).
Known limitation: the dataset text has no Ziffer/Litera numbers ("1.", "a)").
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import urllib.request
from pathlib import Path

from ris_ingest import _render_markdown, _slugify, extract_german_compound_hints, extract_paragraph_references

BASE = "https://devskale.github.io/lean4austrianlaw/reports/gesetze"


def load(name: str) -> dict:
    with urllib.request.urlopen(f"{BASE}/{name}.json", timeout=60) as resp:
        data = json.load(resp)
    if data.get("schemaVersion") != 1:
        raise SystemExit(f"Unsupported schemaVersion: {data.get('schemaVersion')}")
    return data


LEVELS = ("Teil", "Hauptstück", "Abschnitt", "Unterabschnitt")
MAX_CHARS = 1200  # longer Absätze (lists, definitions) are split at sentence/list boundaries


def structure(toc: str) -> dict[str, list[str]]:
    """Map § -> headings above it (Teil > Hauptstück > Abschnitt > Unterabschnitt) from the table of contents."""
    path: dict[str, str] = {}
    result: dict[str, list[str]] = {}
    for entry in (e.strip() for e in toc.split(" ; ")):
        if m := re.match(r"\d+[a-z]?\. (Teil|Hauptstück|Abschnitt|Unterabschnitt)\s*(.+)", entry):
            level = LEVELS.index(m[1])
            path = {k: v for k, v in path.items() if LEVELS.index(k) < level} | {m[1]: m[2]}
        elif m := re.match(r"(§ \d+[a-z]?)\.", entry):
            result[m[1]] = list(path.values())
    return result


def split_absaetze(text: str) -> list[tuple[str | None, str]]:
    """Split the full § text at its running Absatz numbers.

    The dataset's own "absaetze" omit list items, so they are not used for content.
    """
    text = re.sub(r"^§ \d+[a-z]?\.\s*", "", text)
    cuts, last = [], (0, "")
    for m in re.finditer(r"(?:^|(?<=\s))\((\d+)([a-z]?)\) (?=\S)", text):
        number = (int(m[1]), m[2])
        if number == (last[0] + 1, "") or (number[0] == last[0] and number[1] and number[1] > last[1]):
            cuts.append((m.start(), m.end(), m[1] + m[2]))
            last = number
    if not cuts:
        return [(None, text)]
    parts: list[tuple[str | None, str]] = [(None, text[:cuts[0][0]].strip())] if text[:cuts[0][0]].strip() else []
    ends = [c[0] for c in cuts[1:]] + [len(text)]
    return parts + [(nr, text[start:end].strip()) for (_, start, nr), end in zip(cuts, ends)]


def split_long(text: str) -> list[str]:
    pieces, current = [], ""
    for sentence in re.split(r"(?<=[.;,:]) (?=[A-ZÄÖÜa-zäöü])", text):
        if current and len(current) + len(sentence) > MAX_CHARS:
            pieces.append(current)
            current = ""
        current = f"{current} {sentence}".strip()
    return pieces + [current]


def write_corpus(law: dict, out: Path, split: bool = False) -> dict:
    if out.exists() and any(out.glob("*.md")):
        manifest = out / "manifest.json"
        ours = {d["file"] for d in json.loads(manifest.read_text(encoding="utf-8"))["documents"]} if manifest.exists() else set()
        foreign = [p.name for p in out.glob("*.md") if p.name not in ours]
        if foreign:
            raise SystemExit(f"{out} contains files not listed in its manifest, not overwriting: {foreign[:5]}")
        for name in ours:
            (out / name).unlink(missing_ok=True)
    out.mkdir(parents=True, exist_ok=True)

    docs, forward, backlinks, empty = [], {}, {}, []
    toc = next((u["text"] for u in law["einheiten"] if u["amStichtag"] and u["bezeichnung"] == "§ 0"), "")
    headings = structure(toc)
    sections: list[str] = []
    for unit in law["einheiten"]:
        section, text = unit["bezeichnung"], unit["text"].strip()
        if not unit["amStichtag"] or section == "§ 0":  # old versions, table of contents
            continue
        if not text:
            empty.append(section)
            continue
        absaetze = split_absaetze(text)
        if split:
            units = [(nr, piece) for nr, t in absaetze for piece in split_long(t)]
        else:
            units = [(None, "\n\n".join(f"({nr}) {t}" if nr else t for nr, t in absaetze))]
        refs = extract_paragraph_references(text, section)
        above = headings.get(section, [])
        for i, (nr, body) in enumerate(units, 1):
            label = f"{section} Abs. {nr}" if nr else section
            suffix = f"_{i:02d}" if split else ""
            name = f"{len(sections) + 1:04d}{suffix}_{_slugify(section, 25)}_{_slugify(unit['titel'], 35)}.md"
            meta = {
                "doc_id": f"{_slugify(law['titel'], 30)}:{label}" + (f"#{i}" if split else ""),
                "law": law["titel"], "section": label, "title": unit["titel"],
                "breadcrumb": " > ".join([law["titel"], *above, section]),
                "effective_from": unit["ab"], "effective_to": unit["bis"], "as_of": law["stand"],
                "doknr": unit["dokument"],
                "ris_url": f"https://ogd.ris.bka.gv.at/Dokumente/Bundesnormen/{unit['dokument']}/{unit['dokument']}.html",
                "sha256": hashlib.sha256(body.encode()).hexdigest()[:16],
                "references": extract_paragraph_references(body, section),
                "compound_hints": extract_german_compound_hints(f"{unit['titel']}\n{body}"),
            }
            (out / name).write_text(_render_markdown(meta, body), encoding="utf-8")
            docs.append({"file": name, "doc_id": meta["doc_id"], "section": section, "absatz": nr, "title": unit["titel"],
                         "sha256": meta["sha256"], "references_count": len(meta["references"])})
        sections.append(section)
        forward[section] = refs
        for ref in refs:
            backlinks.setdefault(ref, []).append(section)

    head = {"law": law["titel"], "as_of": law["stand"]}
    manifest = {**head, "source": f"{BASE}/{law['kennung']}.json", "source_hash": law["sammelhash"],
                "attribution": law["quelle"], "document_count": len(docs), "documents": docs}
    graph = {**head, "forward": forward, "backlinks": dict(sorted(backlinks.items()))}
    for name, obj in (("manifest.json", manifest), ("references_graph.json", graph)):
        (out / name).write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")
    if empty:
        print(f"WARNING: no text in dataset for: {', '.join(empty)}", file=sys.stderr)
    return manifest


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--kennung", default="bvergg2018")
    ap.add_argument("--out", type=Path, default=Path("corpus/bvergg_2018"))
    ap.add_argument("--split", action="store_true", help="one file per Absatz (long ones split further) instead of per §")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()
    if args.list:
        for g in load("index")["gesetze"]:
            print(f"{g['kennung']:18s} {g['stand']}  {g['einheitenAmStichtag']:>4}  {g['titel'][:80]}")
        return 0
    if args.kennung != "bvergg2018" and args.out == Path("corpus/bvergg_2018"):
        ap.error("--out is required for other laws")
    m = write_corpus(load(args.kennung), args.out, args.split)
    print(f"{m['document_count']} documents ({m['law']}, Stand {m['as_of']}) -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
