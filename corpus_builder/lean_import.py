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


def write_corpus(law: dict, out: Path) -> dict:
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
    for unit in law["einheiten"]:
        section, text = unit["bezeichnung"], unit["text"].strip()
        if not unit["amStichtag"] or section == "§ 0":  # old versions, table of contents
            continue
        if not text:
            empty.append(section)
            continue
        paragraphs = unit.get("absaetze") or []
        body = "\n\n".join(f"({a['nr']}) {a['text']}" for a in paragraphs)
        if len(body) < 0.9 * len(text):  # text outside of numbered Absätze: keep the full text
            body = text
        refs = extract_paragraph_references(text, section)
        name = f"{len(docs) + 1:04d}_{_slugify(section, 25)}_{_slugify(unit['titel'], 35)}.md"
        meta = {
            "doc_id": f"{_slugify(law['titel'], 30)}:{section}", "law": law["titel"], "section": section,
            "title": unit["titel"], "breadcrumb": f"{law['titel']} > {section}",
            "effective_from": unit["ab"], "effective_to": unit["bis"], "as_of": law["stand"],
            "doknr": unit["dokument"],
            "ris_url": f"https://ogd.ris.bka.gv.at/Dokumente/Bundesnormen/{unit['dokument']}/{unit['dokument']}.html",
            "sha256": hashlib.sha256(body.encode()).hexdigest()[:16],
            "references": refs, "compound_hints": extract_german_compound_hints(f"{unit['titel']}\n{text}"),
        }
        (out / name).write_text(_render_markdown(meta, body), encoding="utf-8")
        forward[section] = refs
        for ref in refs:
            backlinks.setdefault(ref, []).append(section)
        docs.append({"file": name, "doc_id": meta["doc_id"], "section": section, "title": unit["titel"],
                     "sha256": meta["sha256"], "references_count": len(refs)})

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
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()
    if args.list:
        for g in load("index")["gesetze"]:
            print(f"{g['kennung']:18s} {g['stand']}  {g['einheitenAmStichtag']:>4}  {g['titel'][:80]}")
        return 0
    if args.kennung != "bvergg2018" and args.out == Path("corpus/bvergg_2018"):
        ap.error("--out is required for other laws")
    m = write_corpus(load(args.kennung), args.out)
    print(f"{m['document_count']} documents ({m['law']}, Stand {m['as_of']}) -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
