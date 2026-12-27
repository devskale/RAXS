#!/usr/bin/env python3
"""Import the interpretations ("Lesarten") of lean4austrianlaw -> corpus/readings, one file each.

  python3 corpus_builder/readings_import.py [--source FILE_OR_URL]

They say how open wording can be read, with the decisions and other laws behind it. No lawyer has reviewed them, QMD/readings.py marks them as such.
Source: https://github.com/devskale/lean4austrianlaw, docs/review-bogen.md, Apache License 2.0; shortened here.
"""
from __future__ import annotations

import argparse
import json
import re
import urllib.request
from pathlib import Path

PAGE = "https://github.com/devskale/lean4austrianlaw/blob/main/docs/review-bogen.md"
SOURCE = "https://raw.githubusercontent.com/devskale/lean4austrianlaw/main/docs/review-bogen.md"
OUT = Path(__file__).resolve().parents[1] / "corpus" / "readings"
# L1-L13 thresholds: QMD/rules.py computes them. L14-L16: tenancy law.
SKIP = {f"L{n}" for n in range(1, 17)}
NO_SECTION = ["§ 79", "§ 80"]  # readings that name no section are about proofs of suitability
ROMAN = {"X": 10, "XI": 11}
MONTHS = ["Jänner", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember"]


def anchor(heading: str) -> str:
    """The anchor GitHub gives a heading."""
    return re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")


def clean(section: str) -> str:
    """Drops what only concerns the Lean code, the review form and the quoted statute, which is supplied anyway."""
    lines = []
    for line in section.split("\n"):
        if re.match(r"- \*\*(?:In Lean|Frage an die Durchsicht)|Ergebnis: ☐|Wortlaut \[|(?:§|Anhang) .*RIS-Dokument", line):
            continue
        if line.startswith("- **Auswirkung:**"):  # keep the sentences that state a rule, drop the lists of test cases
            rest = [s for s in re.split(r"(?<=\.) (?=[A-ZÄÖÜ])", line.removeprefix("- **Auswirkung:** ")) if "`" not in s]
            if not rest:
                continue
            line = "- **Folge:** " + " ".join(rest)
        line = re.sub(r" \((?:`[^`]*`(?:, )?)+\)", "", line).replace("`", "")
        lines.append(line.replace("**Unsere Lesart:**", "**Lesart:**").replace("**Nicht modelliert:**", "**Hier nicht behandelt:**"))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def parse(text: str) -> tuple[str, list[dict]]:
    """(date of the source, readings)"""
    m = re.search(r"Stand: (\d{1,2})\. (\w+) (\d{4})", text)
    if not m or m[2] not in MONTHS:
        raise SystemExit("No date found, has the layout of the source changed?")
    found = []
    for part in re.split(r"(?m)^## ", text)[1:]:
        heading, _, body = part.partition("\n")
        number = re.match(r"(L\d+)\. (.+)", heading)
        if number and number[1] not in SKIP:
            quoted = re.findall(r"(?m)^(§ \d+[a-z]?) BVergG 2018", body) + [f"Anl. {ROMAN[n]}" for n in re.findall(r"(?m)^Anhang (XI?)\b", body)]
            found.append({"id": number[1], "title": number[2].strip(), "url": f"{PAGE}#{anchor(heading.strip())}", "text": clean(body),
                          "sections": list(dict.fromkeys(quoted or re.findall(r"§ \d+[a-z]?(?=[^;|§]{0,30} BVergG 2018)", body))) or NO_SECTION})
    if not found or any(len(r["text"]) < 100 for r in found):
        raise SystemExit("No usable readings found, has the layout of the source changed?")
    return f"{m[3]}-{MONTHS.index(m[2]) + 1:02}-{int(m[1]):02}", found


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default=SOURCE)
    source = ap.parse_args().source
    if source.startswith("https://"):
        with urllib.request.urlopen(source, timeout=60) as resp:
            text = resp.read().decode("utf-8")
    else:
        text = Path(source).read_text(encoding="utf-8")
    as_of, found = parse(text)
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("L*.md"):
        old.unlink()
    for r in found:
        r["file"] = f"{r['id']}.md"
        (OUT / r["file"]).write_text(f"# {r['title']}\n\n{r.pop('text')}\n", encoding="utf-8")
    (OUT / "manifest.json").write_text(json.dumps({"source": PAGE, "license": "Apache-2.0, shortened", "as_of": as_of, "documents": found}, ensure_ascii=False, indent=1) + "\n",
                                       encoding="utf-8")
    print(f"{len(found)} readings, as of {as_of} -> {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
