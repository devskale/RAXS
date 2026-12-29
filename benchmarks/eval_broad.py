#!/usr/bin/env python3
"""Find questions we answer badly: one question per section of the law, checked against the text of that section.

  python3 benchmarks/eval_broad.py bvergg_sections [--part 1/4]

The judge model sees the expected sections and names the mistake. It errs too, so its findings are candidates to read, not a score.
Results: benchmarks/results/broad_<set>.json (private sets stay in benchmarks/private/).
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "QMD"), str(ROOT / "benchmarks"), str(ROOT / "web")]

import core  # noqa: E402
from ask import answer, retrieve_case  # noqa: E402
from generate_questions import chat  # noqa: E402

JUDGE = """Prüfe eine Antwort zum BVergG 2018 streng gegen den Gesetzestext. Verwende nur diesen Text, nicht dein eigenes Wissen.

Gesetzestext:
{law}

Frage: {question}

Antwort:
{answer}

Bewerte mit genau einem Wort:
- richtig: Die Kernaussage beantwortet die Frage und steht im Einklang mit dem Text.
- unvollstaendig: Richtig, aber eine Bedingung oder Ausnahme fehlt, ohne die man falsch handeln würde.
- falsch: Eine Aussage zur Frage widerspricht dem Text.
- keine_antwort: Die Antwort sagt, es sei nicht geregelt, obwohl der Text die Frage beantwortet.
- frage_unklar: Die Frage ist mit diesem Text gar nicht zu beantworten.
Aussagen, die auf andere Bestimmungen gestützt sind, kannst du nicht prüfen; werte sie nicht als falsch.
Antworte als JSON: {{"evidence": "maßgebliche Stelle wörtlich, höchstens 40 Wörter", "problem": "ein Satz, leer wenn richtig", "verdict": "..."}}"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("suite")
    ap.add_argument("--part", default="1/1")
    args = ap.parse_args()
    data = json.loads((ROOT / f"benchmarks/{args.suite}.json").read_text(encoding="utf-8"))
    part, parts = map(int, args.part.split("/"))
    sections = core.law()["sections"]
    questions = [q for q in data["questions"] if any(s in sections for s in q["expected_sections"])][part - 1::parts]

    def one(q: dict) -> dict:
        expected = [s for s in q["expected_sections"] if s in sections]
        hits, assumed, steps = retrieve_case(q["question"])
        text = answer(q["question"], hits, assumed, think=False, proven=steps.get("lean"))
        law = "\n\n".join(f"{s} {sections[s]['title']}\n{core.text_in_force(s)[:20000]}" for s in expected)
        try:
            verdict = chat(JUDGE.format(law=law, question=q["question"], answer=text))
        except ValueError:
            verdict = {"verdict": "pruefung_fehlgeschlagen", "problem": "", "evidence": ""}
        found = [s for s in expected if any(core.section_of(h) == s for h in hits)]
        return {"id": q["id"], "question": q["question"], "expected": expected, "found": found, "text": text,
                **{k: verdict.get(k, "") for k in ("verdict", "problem", "evidence")}}

    with ThreadPoolExecutor(8) as pool:
        rows = list(pool.map(one, questions))
    folder = ROOT / ("benchmarks/private" if args.suite.startswith("private") else "benchmarks/results")
    out = folder / f"broad_{args.suite.rsplit('/', 1)[-1]}_{part}-{parts}.json"
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(args.suite, args.part, dict(collections.Counter(r["verdict"] for r in rows)),
          f"| § gefunden {sum(bool(r['found']) for r in rows)}/{len(rows)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
