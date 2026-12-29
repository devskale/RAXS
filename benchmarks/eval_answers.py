#!/usr/bin/env python3
"""Are the answers of QMD/ask.py correct? Questions with exact solutions from answers_gold.json.

  python3 benchmarks/eval_answers.py [--no-amounts] [--think on|off]

An answer passes if every expected value appears in it AND the judge model, given the correct solution, accepts it.
Env as for QMD/ask.py. Answers are stored in benchmarks/results/answers_*_amounts-*.json for reading.
"""
from __future__ import annotations

import argparse
import collections
import datetime
import json
import re
import statistics
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "QMD"), str(ROOT / "benchmarks"), str(ROOT / "web")]

import core  # noqa: E402
from amounts import facts  # noqa: E402
from rules import LABELS, SOURCES, euro, limits, limits_text  # noqa: E402
from ask import answer, retrieve, retrieve_case  # noqa: E402
from generate_questions import chat  # noqa: E402
import quick as quick_rules  # noqa: E402
from quick import choose_both, quick_answer  # noqa: E402

quick_rules.SLOTS = threading.BoundedSemaphore(2)  # with the 7 threads below at most 8 requests at a time

JUDGE_CASE = """Prüfe eine Antwort gegen die richtige Lösung.

Frage: {question}
Richtige Lösung: {gold}

Geltende Beträge und Fristen (dein eigenes Wissen darüber ist veraltet):
{facts}

Antwort:
{answer}

correct = true nur, wenn die Antwort der Lösung in der Sache entspricht und zu dieser Frage keinen falschen Betrag,
keine falsche Frist und keine falsche Zuordnung nennt. Richtige Zusatzangaben und Ausnahmen schaden nicht.
Was du weder an der Lösung noch an den geltenden Beträgen prüfen kannst, ist kein Fehler.
Sagt die Lösung, dass etwas nicht im Gesetz steht, genügt es, wenn die Antwort sagt, dass die Dokumente es nicht regeln. Widerspricht sich die Antwort beim Ergebnis, ist sie falsch."""
JUDGE = JUDGE_CASE + """
Antworte als JSON: {{"reason": "ein kurzer Satz", "correct": true oder false}}"""
VERDICTS = ["correct = true", "correct = false"]
SURELY_RIGHT = 0.9  # a quick verdict counts only from here on; everything else gets three written votes


FACTS = facts() + "\n" + "\n".join(
    f"Direktvergabe {'mit vorheriger Bekanntmachung ' if k == 'announced' else ''}{'durch Sektorenauftraggeber' if s else 'durch öffentliche Auftraggeber'}: "
    + ", ".join(f"{LABELS[c]} {'bis' if c == 'annex16' else 'unter'} {euro(v)} ({SOURCES[s][k][c]})" for c, v in limits(s, datetime.date.today())[k].items())
    for s in (False, True) for k in ("direct", "announced"))
SIDE = """Prüfe jede Aussage der Antwort gegen den Gesetzestext. Melde nur Aussagen, denen der Text klar widerspricht oder die eine Regel auf einen Fall
anwenden, für den sie laut Text nicht gilt. Fehlende Belege, Kürzungen und andere Formulierungen sind kein Fehler.

Frage: {question}

Gesetzestext:
{context}

Geltende Beträge (im Text stehen teils ältere):
{facts}

Antwort:
{answer}

Antworte als JSON: {{"errors": ["Aussage – was der Text dazu sagt"]}}, bei keinem Fehler {{"errors": []}}"""


def ask_json(prompt: str, field: str, max_tokens: int, temperature: float = 0) -> dict:
    """The judge sometimes rambles until it is cut off; ask again rather than lose the whole run."""
    for t in (temperature, 0.4, 0.8, 1.0):
        try:
            result = chat(prompt, max_tokens, t)
            if field in result:
                return {"reason": "", **result}
        except ValueError:
            continue
    return {"correct": None, "errors": ["Prüfung nicht auswertbar"], "reason": "Prüfer ohne auswertbares Urteil"}


def facts_for(question: str) -> str:
    """Today's amounts would mislead the judge about procedures started under a former wording."""
    former = limits_text(question)
    return f"Maßgeblich ist der Tag, an dem das Verfahren eingeleitet wurde:\n{former}\nNur zum Vergleich, heute:\n{FACTS}" if former else FACTS


def judge(fields: dict, quick: bool = True) -> dict:
    """{"correct", "votes", "reason"}. A clearly right answer is recognised by one token in both option orders, votes is None then."""
    if quick:
        try:
            choice, sure = choose_both(JUDGE_CASE.format(**fields), VERDICTS)
        except (ValueError, KeyError, IndexError):
            choice, sure = 1, 0.0
        if choice == 0 and sure >= SURELY_RIGHT:
            return {"correct": True, "votes": None, "reason": f"Kurzurteil, {sure:.0%} sicher"}
    votes = [ask_json(JUDGE.format(**fields), "correct", 800, t) for t in (0, 0.6, 0.6)]  # one vote alone was wrong in about one of 25 verdicts
    verdict = sorted(votes, key=lambda v: v["correct"] is True)[1]  # right needs two clear votes, an unreadable one (None) does not count as one
    return {"correct": verdict["correct"], "votes": sum(v["correct"] is True for v in votes), "reason": verdict["reason"]}


def has_value(text: str, alternatives: str) -> bool:
    text = re.sub(r"(?<=\d)[ .\u00a0\u202f](?=\d{3}\b)", "", text.lower().replace("**", ""))
    return any(re.search(rf"(?<![\d,]){re.escape(v)}(?![\d])" if v.isdigit() else rf"\b{re.escape(v)}\b", text)
               for v in alternatives.split("|"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--suite", default="answers_gold")
    ap.add_argument("--no-amounts", action="store_true")
    ap.add_argument("--simple", action="store_true", help="without planning (QMD/plan.py)")
    ap.add_argument("--agent", action="store_true", help="let the model search in several steps first, as web/core.py does")
    ap.add_argument("--side", action="store_true", help="also list statements that contradict the retrieved law")
    ap.add_argument("--first", type=int, help="only the first N questions, for a quick trial; results are not saved")
    ap.add_argument("--repeat", type=int, default=1, help="ask every question N times")
    ap.add_argument("--quick", action="store_true", help="answer pure amount questions with the fixed text of QMD/quick.py, as the website does")
    ap.add_argument("--full-judge", action="store_true", help="three written votes for every answer, also for clearly right ones")
    ap.add_argument("--think", choices=["on", "off"])
    args = ap.parse_args()
    think = None if args.think is None else args.think == "on"

    def one(q: dict) -> dict:
        t0 = time.perf_counter()
        if args.quick and (fast := quick_answer(q["question"])):
            hits, assumed, planned, steps, text = fast["hits"], fast["assumed"], {}, 0, fast["text"]
        else:
            fast = None
            hits, assumed, planned = (*retrieve(q["question"], "vec", library=False), {}) if args.simple else retrieve_case(q["question"])
            steps = len(list(core.collect(q["question"], hits, None))) if args.agent else 0
            text = answer(q["question"], hits, assumed, amounts=not args.no_amounts, think=think)
        seconds = time.perf_counter() - t0
        verdict = judge({"question": q["question"], "gold": q["answer"], "facts": facts_for(q["question"]), "answer": text}, quick=not args.full_judge)
        side = ask_json(SIDE.format(question=q["question"], facts=FACTS, answer=text, context="\n\n".join(f"{h['file']}\n{h.get('body') or ''}"[:9000] for h in hits)), "errors", 1500)["errors"] if args.side else []
        values = all(has_value(text, v) for v in q["values"])
        return {**{k: q[k] for k in ("id", "category", "question")}, "gold": q["answer"], "text": text, "seconds": round(seconds, 1), "steps": steps, "plan": planned, **({"quick": True} if fast else {}),
                "found": not q["section"] or any(h["file"].startswith(q["section"] + " ") or h["file"] == q["section"] or h.get("number") == q["section"] for h in hits),
                "values": values, "judge": verdict["correct"], "votes": verdict["votes"], "side": side, "reason": verdict["reason"], "ok": values and verdict["correct"] is True}

    name = f"{args.suite}_amounts-{'off' if args.no_amounts else 'on'}_think-{args.think or 'default'}{'_agent' if args.agent else ''}{'_simple' if args.simple else ''}{'_quick' if args.quick else ''}"
    questions = json.loads((ROOT / f"benchmarks/{args.suite}.json").read_text(encoding="utf-8"))["questions"][:args.first] * args.repeat
    lock = threading.Lock()
    partial = ROOT / f"benchmarks/.cache/{name}.jsonl"  # finished answers survive an aborted run
    partial.parent.mkdir(exist_ok=True)
    partial.write_text("", encoding="utf-8")

    def saved(q: dict) -> dict:
        try:
            row = one(q)
        except OSError:  # one request that timed out must not cost the whole run
            row = one(q)
        with lock, partial.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return row

    with ThreadPoolExecutor(7) as pool:
        rows = list(pool.map(saved, questions))
    if not args.first:
        (ROOT / f"benchmarks/results/{name}.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    groups = collections.defaultdict(list)
    for r in rows:
        groups[r["category"]].append(r["ok"])
    print(f"{name}: {sum(r['ok'] for r in rows)}/{len(rows)} richtig | " + ", ".join(f"{c} {sum(v)}/{len(v)}" for c, v in groups.items())
          + f" | § gefunden {sum(r['found'] for r in rows)}/{len(rows)} | Median {statistics.median(r['seconds'] for r in rows)} s"
          + (f" | Zerlegung ausgefallen: {n}" if (n := sum(bool(r["plan"].get("failed")) for r in rows)) else ""))
    if args.quick:
        fast = [r["ok"] for r in rows if r.get("quick")]
        print(f"  Sofortantworten: {len(fast)}, davon richtig {sum(fast)}")
    for r in rows:
        if not r["ok"]:
            print(f"  ✗ {r['id']} {r['question'][:80]} | gefunden={r['found']} Wert={r['values']} Urteil={r['judge']} | {r['reason'][:150]}")
    if args.repeat > 1:
        runs = collections.defaultdict(list)
        for r in rows:
            runs[r["id"]].append(r["ok"])
        print(f"  immer richtig {sum(all(v) for v in runs.values())}/{len(runs)}, schwankend {[i for i, v in runs.items() if len(set(v)) > 1]}, nie richtig {[i for i, v in runs.items() if not any(v)]}")
    pairs = collections.defaultdict(list)
    for r, q in zip(rows, questions):
        if q.get("case"):
            pairs[q["case"]].append(r["ok"])
    if pairs:
        print(f"  Fälle in mehreren Formulierungen: immer richtig {sum(all(v) for v in pairs.values())}/{len(pairs)}, nicht: {[c for c, v in pairs.items() if not all(v)]}")
    for r in rows:
        for s in r["side"]:
            print(f"  ? {r['id']} {str(s)[:260]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
