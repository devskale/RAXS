#!/usr/bin/env python3
"""Are the answers of QMD/ask.py correct? Questions with exact solutions from answers_gold.json.

  uv run python benchmarks/eval_answers.py [--no-amounts] [--think on|off]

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
import acts  # noqa: E402
from amounts import facts  # noqa: E402
from rules import LABELS, SOURCES, as_text, decide, euro, limits, limits_text  # noqa: E402
from ask import answer, retrieve, retrieve_case  # noqa: E402
import gateway  # noqa: E402
from gateway import chat_json  # noqa: E402
from quick import quick_answer  # noqa: E402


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
Sagt die Lösung, dass etwas nicht im Gesetz steht, genügt es, wenn die Antwort sagt, dass die Dokumente es nicht regeln.

Lies das Ergebnis der Antwort wörtlich, so wie jemand, der nur diesen Satz liest. correct = false auch dann, wenn
- „Ja“ oder „Nein“ im Ergebnis nicht zur Frage oder zum Rest des Satzes passt, zum Beispiel „Nein, sie darf direkt vergeben“ auf die Frage, ob sie das darf,
- die Lösung das Ergebnis von einer Bedingung oder Einordnung abhängig macht und die Antwort diese nirgends nennt oder nur einen der Fälle behandelt. Es genügt, wenn sie irgendwo in der Antwort steht,
- die Lösung die Frage klar beantwortet und die Antwort sie offenlässt oder für zu ungenau erklärt."""
JUDGE = JUDGE_CASE + """
Halte zuerst beide Ergebnisse getrennt fest und vergleiche sie erst danach. Antworte als JSON in dieser Reihenfolge:
{{"solution": "Ja", "Nein", "bedingt" oder "ohne Ja oder Nein", "answer": der erste Satz des Ergebnisses der Antwort, wörtlich abgeschrieben,
"answer_word": "Ja", "Nein", "offen" oder "ohne Ja oder Nein", nur nach dem Wort, das dort steht, nicht nach dem Sinn,
"missing": Bedingung oder Fall der Lösung, der das Ergebnis ändert und in der ganzen Antwort nirgends steht, sonst "",
"reason": "ein kurzer Satz", "correct": true oder false}}"""
WORKERS = 4  # questions at a time; gateway.py limits the requests themselves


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


gateway.SUBSTITUTES = False


def ask_json(prompt: str, field: str) -> dict:
    """Asks again if the verdict cannot be read, rather than lose the whole run."""
    for _ in range(3):
        try:
            result = chat_json(prompt, "judge")
            if field in result:
                return {"reason": "", **result}
        except ValueError:
            continue
    return {"correct": None, "errors": ["Prüfung nicht auswertbar"], "reason": "Prüfer ohne auswertbares Urteil"}


def facts_for(question: str, section: str = "") -> str:
    """Today's amounts would mislead the judge about procedures started under a former wording, those of the BVergG 2018 about the two laws of acts.py."""
    if act := next((k for k, a in acts.ACTS.items() if section.startswith(a["short"])), None):
        return f"Es gilt das {acts.ACTS[act]['short']}, die Beträge des BVergG 2018 gelten nicht:\n{acts.facts(act, question)}"
    former = limits_text(question)
    if not former and (decided := decide(question)):  # the judge took amounts from memory or misread "below"
        return f"{FACTS}\nFür den Betrag der Frage per Regel aus dem Gesetz berechnet und richtig, soweit das Gesetz auf den Auftrag anwendbar ist:\n{as_text(decided)}"
    return f"Maßgeblich ist der Tag, an dem das Verfahren eingeleitet wurde:\n{former}\nNur zum Vergleich, heute:\n{FACTS}" if former else FACTS


def opposite(gold: str, text: str) -> str:
    """The judge overlooks "Ergebnis: Nein, sie darf direkt vergeben", so a plain Ja or Nein is compared by rule. "" if it fits or a condition leaves room."""
    right, said = re.match(r"(Ja|Nein)\b", gold), re.findall(r"Ergebnis:?[\s*]*(Ja|Nein)\b", text)
    if not right or not said or right[1] == said[-1] or re.search(r"\b(?:wenn|aber|außer|sofern|nur)\b", re.split(r"\.\s", gold)[0]):
        return ""
    return f"Lösung {right[1]}, Ergebnis der Antwort {said[-1]}"


def judge(fields: dict, quick: bool = True) -> dict:
    """{"correct", "votes", "reason"}. One clear approval or a contradiction found by rule is enough, votes is None then; everything else gets three votes."""
    if reason := opposite(fields["gold"], fields["answer"]):
        return {"correct": False, "votes": None, "reason": reason}
    votes = [ask_json(JUDGE.format(**fields), "correct")]
    if quick and votes[0]["correct"] is True and not votes[0].get("missing"):
        return {"correct": True, "votes": None, "reason": votes[0]["reason"]}
    votes += [ask_json(JUDGE.format(**fields), "correct") for _ in range(2)]  # one vote alone was wrong in about one of 25 verdicts
    verdict = sorted(votes, key=lambda v: v["correct"] is True)[1]  # right needs two clear votes, an unreadable one (None) does not count as one
    return {"correct": verdict["correct"], "votes": sum(v["correct"] is True for v in votes), "reason": verdict["reason"]}


def check_judge(quick: bool) -> None:
    """How often is the judge itself right? judge_control.json holds answers whose verdict is known."""
    known = json.loads((ROOT / "benchmarks/judge_control.json").read_text(encoding="utf-8"))["answers"]
    with ThreadPoolExecutor(WORKERS) as pool:
        said = list(pool.map(lambda a: judge({"question": a["question"], "gold": a["gold"], "facts": facts_for(a["question"]), "answer": a["answer"]}, quick), known))
    groups = collections.defaultdict(list)
    for a, v in zip(known, said):
        groups[a["kind"]].append((v["correct"] is True) == a["correct"])
    print("Richter: " + ", ".join(f"{k} {sum(v)}/{len(v)}" for k, v in groups.items()))
    for a, v in zip(known, said):
        if (v["correct"] is True) != a["correct"]:
            print(f"  ✗ {a['kind']}: {a['suite']} {a['id']} {a['question'][:70]} | {v['reason'][:200]}")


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
    ap.add_argument("--judge-only", metavar="FILE", help="judge the stored answers of this results file again, to compare runs under the same judge; saves nothing")
    ap.add_argument("--check-judge", action="store_true", help="test the judge on answers with a known verdict; saves nothing")
    ap.add_argument("--think", choices=["on", "off"])
    args = ap.parse_args()
    if args.check_judge:
        check_judge(quick=not args.full_judge)
        return 0
    if args.judge_only:
        rows = json.loads(Path(args.judge_only).read_text(encoding="utf-8"))
        with ThreadPoolExecutor(WORKERS) as pool:
            again = list(pool.map(lambda r: judge({"question": r["question"], "gold": r["gold"], "facts": facts_for(r["question"]), "answer": r["text"]}, quick=not args.full_judge), rows))
        right = [r["values"] and v["correct"] is True for r, v in zip(rows, again)]
        print(f"{Path(args.judge_only).name}: {sum(right)}/{len(rows)} richtig, zuvor {sum(r['ok'] for r in rows)}")
        for r, v, ok in zip(rows, again, right):
            if ok != r["ok"] or not ok:
                print(f"  {'✓' if ok else '✗'} (zuvor {'✓' if r['ok'] else '✗'}) {r['id']} {r['question'][:70]} | {v['reason'][:160]}")
        return 0
    think = None if args.think is None else args.think == "on"

    def one(q: dict) -> dict:
        t0 = time.perf_counter()
        if args.quick and (fast := quick_answer(q["question"])):
            hits, assumed, planned, steps, text = fast["hits"], fast["assumed"], {}, 0, fast["text"]
        else:
            fast = None
            hits, assumed, planned = (*retrieve(q["question"], "vec", library=False), {}) if args.simple else retrieve_case(q["question"])
            steps = len(list(core.collect(q["question"], hits, None))) if args.agent else 0
            text = planned.get("fixed") or answer(q["question"], hits, assumed, amounts=not args.no_amounts, think=think, proven=planned.get("lean"))
        seconds = time.perf_counter() - t0
        verdict = judge({"question": q["question"], "gold": q["answer"], "facts": facts_for(q["question"], q["section"]), "answer": text}, quick=not args.full_judge)
        side = ask_json(SIDE.format(question=q["question"], facts=FACTS, answer=text, context="\n\n".join(f"{h['file']}\n{h.get('body') or ''}"[:9000] for h in hits)), "errors")["errors"] if args.side else []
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
        for pause in (30, 60, 120, 240, None):
            try:
                row = one(q)
                break
            except (OSError, RuntimeError) as e:  # a model or the search was away for a moment, that must not cost the whole run
                if pause is None:
                    raise
                print(f"  … {type(e).__name__}, weiter in {pause} s: {str(e)[:120]}", file=sys.stderr, flush=True)
                time.sleep(pause)
        with lock, partial.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return row

    with ThreadPoolExecutor(WORKERS) as pool:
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
