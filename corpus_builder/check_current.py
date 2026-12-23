#!/usr/bin/env python3
"""Is the local corpus still the law in force today? Compares RIS document numbers, changes nothing.

  python3 corpus_builder/check_current.py [--corpus corpus/bvergg_2018] [--gesetzesnummer 20010295]

Exit code 0 = current, 1 = differences. About 5 requests, 2 s apart (RIS fair use).
"""
from __future__ import annotations

import argparse
import datetime
import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://data.bka.gv.at/ris/api/v2.6/Bundesrecht"


def fetch(**params) -> dict[str, tuple[str, str]]:
    """RIS document number -> (section, in force from)."""
    found: dict[str, tuple[str, str]] = {}
    page = 1
    while True:
        query = {"Applikation": "BrKons", "DokumenteProSeite": "OneHundred", "Seitennummer": page, **params}
        with urllib.request.urlopen(f"{API}?{urllib.parse.urlencode(query)}", timeout=60) as resp:
            result = json.load(resp)["OgdSearchResult"]
        if "Error" in result:
            raise SystemExit(f"RIS: {result['Error']}")
        result = result["OgdDocumentResults"]
        refs = result.get("OgdDocumentReference", [])
        for ref in refs if isinstance(refs, list) else [refs]:
            meta = ref["Data"]["Metadaten"]
            norm = meta["Bundesrecht"]["BrKons"]
            found[meta["Technisch"]["ID"]] = (norm.get("ArtikelParagraphAnlage", "?"), norm.get("Inkrafttretensdatum", "?"))
        if page * 100 >= int(result["Hits"]["#text"]):
            return found
        page += 1
        time.sleep(2)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", type=Path, default=Path("corpus/bvergg_2018"))
    ap.add_argument("--gesetzesnummer", default="20010295")
    args = ap.parse_args()
    manifest = json.loads((args.corpus / "manifest.json").read_text(encoding="utf-8"))
    local = {}
    for d in manifest["documents"]:
        head = (args.corpus / d["file"]).read_text(encoding="utf-8").split("\n---\n", 1)[0]
        local[re.search(r'doknr: "(\w+)"', head)[1]] = d["section"]
    today = datetime.date.today().isoformat()
    ris = {k: v for k, v in fetch(Gesetzesnummer=args.gesetzesnummer, **{"Fassung.FassungVom": today}).items() if v[0] != "§ 0"}
    if not ris:
        raise SystemExit("RIS returned no documents, nothing compared")
    new, gone = sorted(set(ris) - set(local)), sorted(set(local) - set(ris))
    print(f"{manifest['law']}: Korpus Stand {manifest['as_of']} ({len(local)} Dokumente), RIS {today} ({len(ris)} Dokumente)")
    for k in new:
        print(f"  fehlt im Korpus: {ris[k][0]} {k}, in Kraft ab {ris[k][1]}")
    for k in gone:
        print(f"  nicht mehr in Kraft: {local[k]} {k}")
    print("NICHT AKTUELL" if new or gone else "AKTUELL")
    return int(bool(new or gone))


if __name__ == "__main__":
    raise SystemExit(main())
