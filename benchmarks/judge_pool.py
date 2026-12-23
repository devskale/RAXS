#!/usr/bin/env python3
"""Add expected §§ to questions without a known answer: an LLM judges every § that any system ranked in its top 5.

  python3 benchmarks/judge_pool.py private/kontext       # after run_systems.py; the judge does not see which system found it
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from generate_questions import chat, documents, run

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    path = ROOT / f"benchmarks/{sys.argv[1]}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    runs = json.loads((path.parent / ("results" if path.parent.name == "benchmarks" else ".") / f"systems_{path.stem}.json").read_text(encoding="utf-8"))["runs"]
    docs = documents()

    def judge(item):
        qid, question, section = item
        d = docs[section]
        scope = "nur für Sektorenauftraggeber" if d["sectors"] else "für öffentliche Auftraggeber oder allgemein"
        answer = chat(f"""Hilft dieser Paragraf einem Prüfer, die Frage rechtlich zu beantworten?
2 = er enthält die Regel, die die Frage beantwortet. 1 = er berührt das Thema nur. 0 = er hilft nicht.
Gilt der Paragraf nur für Sektorenauftraggeber und die Frage nennt sie nicht, höchstens 1.

Frage: {question}

{section} {d['title']} (gilt {scope})
{d['body'][:9000]}

Antworte als JSON: {{"grade": 0, 1 oder 2}}""", 60)
        return qid, section, answer["grade"]

    items = [(q["id"], q["question"], s) for q in data["questions"]
             for s in sorted({s for r in runs.values() for s in r[str(q["id"])][:5]})]
    grades = run(items, judge)
    for q in data["questions"]:
        q["expected_sections"] = sorted(s for qid, s, g in grades if qid == q["id"] and g == 2)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(grades)} of {len(items)} judged; {sum(bool(q['expected_sections']) for q in data['questions'])} of "
          f"{len(data['questions'])} questions have an answering §")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
