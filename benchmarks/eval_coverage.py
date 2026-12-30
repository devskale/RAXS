#!/usr/bin/env python3
"""Does QMD/coverage.py turn away the right questions? One line per mistake: a good question turned away is worse than a foreign one that is searched.

  .venv/bin/python benchmarks/eval_coverage.py
"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "QMD"))
import coverage  # noqa: E402
from ask import retrieve  # noqa: E402

questions = json.loads((ROOT / "benchmarks/coverage.json").read_text(encoding="utf-8"))["questions"]
with ThreadPoolExecutor(3) as pool:
    said = list(pool.map(lambda q: coverage.check(q["question"], lambda: retrieve(q["question"], "vec", 5, None, False)[0]), questions))
for covered, name in ((True, "gute Fragen durchgelassen"), (False, "fremde Fragen erkannt")):
    group = [(q, s) for q, s in zip(questions, said) if q["covered"] == covered]
    print(f"{name}: {sum((s[0] != 'nein') == covered for _, s in group)}/{len(group)}")
    for q, (result, missing) in group:
        if (result != "nein") != covered or missing and covered:
            print(f"  {result} {missing} {q['question']}")
if "-v" in sys.argv:
    print(*(f"{s[1]} {q['question']}" for q, s in zip(questions, said) if s[0] == "nein"), sep="\n")
