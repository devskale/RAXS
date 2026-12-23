#!/usr/bin/env python3
"""Compare all systems on large question sets, with confidence intervals and paired tests.

  RAX/.venv/bin/python benchmarks/run_systems.py bvergg_sections lean_statements private/kontext

Per system it stores the ranked §§ of every question. A 95 % interval comes from bootstrapping questions; "p" is an
exact sign test on "expected § in the top 5" against the first system. Env as in rax_engine.py and QMD/README.md.
"""
from __future__ import annotations

import json
import math
import os
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "benchmarks"), str(ROOT / "QMD")]
LABELS = {d["file"]: d["section"] for c in ("bvergg_2018", "bvergg_2018_abs")
          for d in json.loads((ROOT / f"corpus/{c}/manifest.json").read_text(encoding="utf-8"))["documents"]}


def sections(files) -> list[str]:
    return list(dict.fromkeys(LABELS[f] for f in files if f in LABELS))[:10]


def qmd_ask(mode: str):
    from ask import retrieve
    return lambda q: [" ".join(d["file"].split(" ")[:2]) for d in retrieve(q, mode, 10)[0] if d["file"].startswith(("§", "Anl"))]


def qmd_plain(mode: str, collection: str):
    from qmd_client import search
    return lambda q: sections(h["file"].rsplit("/", 1)[-1] for h in search(q, [collection], mode, n=40))


def rax(mode: str):
    from rax_engine import search
    return lambda q: sections(search(q, ["bvergg_2018"], mode))


# name -> (glossary on?, factory)
SYSTEMS = {
    "QMD Absätze + Regeln (ask.py)": (True, lambda: qmd_ask("vec")),
    "RAX Absätze + Regeln": (True, lambda: rax("abs-hybrid-scope")),
    "QMD Absätze ohne Regeln": (False, lambda: qmd_plain("vec", "bvergg_2018_abs")),
    "RAX Absätze ohne Regeln": (False, lambda: rax("abs-hybrid")),
    "QMD ganze §§": (False, lambda: qmd_plain("vec", "bvergg_2018")),
    "RAX ganze §§": (False, lambda: rax("whole-hybrid")),
    "QMD Stichwörter": (False, lambda: qmd_plain("keywords", "bvergg_2018")),
}


def metrics(ranked: list[str], expected: list[str]) -> tuple[float, float, float]:
    rank = next((i for i, s in enumerate(ranked[:10], 1) if s in expected), None)
    return float(rank == 1), float(rank is not None and rank <= 5), 1 / rank if rank else 0.0


def interval(values: list[float]) -> tuple[float, float]:
    rng = random.Random(1)
    means = sorted(sum(rng.choices(values, k=len(values))) / len(values) for _ in range(2000))
    return means[50], means[1949]


def sign_test(a: list[float], b: list[float]) -> float:
    wins, losses = sum(x > y for x, y in zip(a, b)), sum(x < y for x, y in zip(a, b))
    n = wins + losses
    return min(1.0, 2 * sum(math.comb(n, k) for k in range(min(wins, losses) + 1)) / 2 ** n) if n else 1.0


def report(suite: str, questions: list[dict], runs: dict[str, dict[str, list[str]]]) -> None:
    scored = [q for q in questions if q["expected_sections"]]
    if not scored:
        return
    print(f"\n{suite}: {len(scored)} Fragen\n{'System':32s} Platz 1   Top 5 [95 %]          MRR    p(Top 5)")
    first = None
    for name, run in runs.items():
        top1, top5, rr = zip(*(metrics(run[str(q["id"])], q["expected_sections"]) for q in scored))
        first = first or top5
        lo, hi = interval(top5)
        n = len(scored)
        print(f"{name:32s} {sum(top1)/n:6.1%}   {sum(top5)/n:6.1%} [{lo:.1%}–{hi:.1%}]   {sum(rr)/n:.3f}  {sign_test(first, top5):.3f}")


def main() -> int:
    args = [a for a in sys.argv[1:] if a != "--report"]
    for suite in args:
        path = ROOT / f"benchmarks/{suite}.json"
        questions = json.loads(path.read_text(encoding="utf-8"))["questions"]
        out = path.parent / ("results" if path.parent.name == "benchmarks" else ".") / f"systems_{path.stem}.json"
        runs = json.loads(out.read_text(encoding="utf-8"))["runs"] if out.exists() else {}
        for name, (glossary, factory) in ({} if "--report" in sys.argv else SYSTEMS).items():
            if set(runs.get(name, {})) == {str(q["id"]) for q in questions}:
                continue
            os.environ["SEARCH_GLOSSARY"] = "on" if glossary else "off"
            engine, t0 = factory(), time.time()
            engine("Aufwärmen")
            with ThreadPoolExecutor(6) as pool:
                ranked = list(pool.map(lambda q: engine(q["question"]), questions))
            runs[name] = {str(q["id"]): r for q, r in zip(questions, ranked)}
            out.write_text(json.dumps({"suite": suite, "model": os.environ.get("EMBED_MODEL"), "runs": runs}, ensure_ascii=False, indent=0), encoding="utf-8")
            print(f"{suite} | {name}: {time.time() - t0:.0f} s", file=sys.stderr, flush=True)
        report(suite, questions, runs)
        for category in sorted({q["category"] for q in questions}) if path.parent.name == "benchmarks" else []:
            report(f"  {suite} / {category}", [q for q in questions if q["category"] == category], runs)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
