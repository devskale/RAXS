#!/usr/bin/env python3
"""Is every document there, indexed and findable? No language model involved.

  python3 benchmarks/check_findable.py                      # corpus vs. search index, then every section by its own title
  python3 benchmarks/check_findable.py answers_hard ...     # per question: is the expected section there, and on which rank?
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "QMD"), str(ROOT / "web")]

import core  # noqa: E402
from ask import retrieve  # noqa: E402


def rank(question: str, expected: list[str]) -> int | None:
    names = [core.section_of(h) for h in retrieve(question, "vec", 40, library=False)[0]]
    return next((i for i, n in enumerate(names, 1) if n in expected), None)


def summary(label: str, ranks: list[int | None]) -> None:
    n = len(ranks)
    print(f"{label}: Platz 1 {sum(r == 1 for r in ranks)}/{n}, unter den ersten 5 {sum(bool(r) and r <= 5 for r in ranks)}/{n}, "
          f"Platz 6 bis 40 {sum(bool(r) and r > 5 for r in ranks)}, nicht gefunden {sum(r is None for r in ranks)}")


def index_check() -> None:
    with sqlite3.connect(f"file:{ROOT / 'QMD/index.sqlite'}?mode=ro", uri=True) as db:
        for collection in ("bvergg_2018", "bvergg_2018_abs"):
            files = {re.sub(r"[^a-z0-9]", "", p.stem.lower()) for p in (ROOT / "corpus" / collection).glob("*.md")}
            rows = db.execute("select path, hash from documents where collection = ? and active = 1", (collection,)).fetchall()
            indexed = {re.sub(r"[^a-z0-9]", "", Path(p).stem.lower()) for p, _ in rows}
            embedded = {h for h, in db.execute("select distinct hash from content_vectors")}
            print(f"{collection}: {len(files)} Dateien, im Index {len(files & indexed)}, mit Embedding {sum(h in embedded for _, h in rows)}/{len(rows)}, "
                  f"veraltet im Index {len(indexed - files)}")


def main() -> int:
    sections = core.law()["sections"]
    if not sys.argv[1:]:
        index_check()
        jobs = [(f"{e['title']}{' Sektorenauftraggeber' if core.audience_of(e['breadcrumb']) == 'sectors' else ''}", [s], s) for s, e in sections.items()]
        with ThreadPoolExecutor(6) as pool:
            ranks = list(pool.map(lambda j: rank(j[0], j[1]), jobs))
        summary("Jede Bestimmung über ihre eigene Überschrift", ranks)
        for (title, _, s), r in zip(jobs, ranks):
            if not r or r > 5:
                print(f"  {s} Platz {r}: {title}")
    for suite in sys.argv[1:]:
        questions = json.loads((ROOT / f"benchmarks/{suite}.json").read_text(encoding="utf-8"))["questions"]
        jobs = [(q["question"], q.get("expected_sections") or [q.get("section")]) for q in questions]
        jobs = [(q, [s for s in e if s]) for q, e in jobs]
        for q, e in jobs:
            for s in e:
                if s not in sections and re.match(r"§|Anl", s):
                    print(f"  FEHLT IM KORPUS {s}: {q}")
        jobs = [(q, e) for q, e in jobs if any(s in sections for s in e)]
        with ThreadPoolExecutor(6) as pool:
            ranks = list(pool.map(lambda j: rank(*j), jobs))
        summary(suite, ranks)
        for (q, e), r in zip(jobs, ranks):
            if not r or r > 5:
                print(f"  {'/'.join(e)} Platz {r}: {q[:140]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
