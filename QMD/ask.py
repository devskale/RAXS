#!/usr/bin/env python3
"""QMD retrieval + answer from an OpenAI-compatible LLM.

  python3 QMD/ask.py "Was gilt als Bauauftrag?" [-c bvergg_2018] [--mode vec|keywords|search|vsearch|query]

Env: QMD_OPENAI_BASE_URL, QMD_OPENAI_CHAT (both required), QMD_OPENAI_KEY (optional).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from amounts import current, facts, resolve_references, thresholds_12
import land
from glossary import matches
from plan import plan
from qmd_client import search
from rules import as_text, contradiction, day_of, deadline_check, decide, required_sections

PROMPT = """Beantworte die Frage nur anhand der Dokumente. Nenne die Quelle als [Nummer] mit § und Absatz.
Setze Anführungszeichen nur bei wörtlich übernommenem Text. Steht die Antwort nicht darin, sage das ausdrücklich. Regelt das erkennbar ein anderes Gesetz, eine Norm oder die Rechtsprechung, nenne sie,
aber keine Inhalte daraus.
Aufbau des BVergG 2018: 2. Teil öffentliche Auftraggeber, 3. Teil Sektorenauftraggeber, 4. Teil Rechtsschutz. Nicht darin geregelt sind
Konzessionen (eigenes Gesetz: BVergGKonz 2018) und Aufträge im Verteidigungs- und Sicherheitsbereich (eigenes Gesetz: BVergGVS 2012).
Fehlt in den Dokumenten eine Bestimmung, folgt daraus nicht, dass etwas erlaubt, verboten oder sofort möglich ist. Sage dann, dass sie fehlt.
Beantworte jeden Teil der Frage für genau den geschilderten Fall. Trifft eine Ausnahme auf ihn zu, gilt im Ergebnis die Ausnahme.
Lass Zusätze weg, nach denen nicht gefragt ist, besonders Regeln für andere Auftragsarten.
Rechtsschutz: Der 4. Teil gilt nur für Auftraggeber im Vollziehungsbereich des Bundes (§ 327). Geht es um eine Nachprüfung bei einem Land, einer Stadt
oder Gemeinde oder deren Unternehmen, entscheidet das Landesverwaltungsgericht nach einem Landesgesetz. {land}Die Stillhaltefrist steht im 2. und 3. Teil und gilt für alle.
Das BVergG 2018 gilt seit August 2018 und regelt nur, wie Auftraggeber Leistungen einkaufen, nicht den Verkauf eigener Sachen.
„Nicht erreicht“ heißt: Ein gleich hoher Wert ist schon zu hoch. „Übersteigt“ heißt: Ein gleich hoher Wert zählt noch nicht.
„Bis spätestens 7 Tage vor Ablauf“ heißt: 8 Tage vorher ist rechtzeitig, 6 Tage vorher ist zu spät.
Fragt jemand nach einer Frist oder einem Betrag und das Gesetz nennt mehrere, stelle zuerst fest, welcher Fall vorliegt, zum Beispiel Post oder elektronisch,
und nenne dann nur den Wert für diesen Fall als Ergebnis.
Lässt sich nicht erkennen, was gemeint ist, zum Beispiel bei einem einzelnen Wort, sage zuerst, dass die Frage zu ungenau ist. Nenne dann höchstens drei
mögliche Bedeutungen mit je einem Satz und Fundstelle und frage, welche gemeint ist.
Bei Fragen, die Ja oder Nein verlangen: Beginne nicht mit Ja oder Nein. Schreibe zuerst die Regel mit ihrer Grenze, vergleiche dann
den Wert aus der Frage damit (kleiner, gleich oder größer) und schreibe erst danach das Ergebnis als „Ergebnis: Ja, …“ oder „Ergebnis: Nein, …“.
{scope}
{context}
{terms}
Frage: {question}
Antwort:"""


CORPUS = Path(__file__).resolve().parents[1] / "corpus"
LAW, LAW_PARTS, LIBRARY = "bvergg_2018", "bvergg_2018_abs", "abt_einkauf_muster"
SECTORS, CLASSIC = "Vergabeverfahren für Sektorenauftraggeber", "Vergabeverfahren für öffentliche Auftraggeber"
FEDERAL_REVIEW = "Rechtsschutz vor dem Bundesverwaltungsgericht"
SCOPE_NOTES = {
    "public": """
Die Frage nennt keine Art von Auftraggeber. Antworte für klassische öffentliche Auftraggeber (2. Teil BVergG 2018)
und weise in einem Satz darauf hin, dass für Sektorenauftraggeber eigene Bestimmungen gelten.
""",
    "sectors": """
Die beschriebene Tätigkeit ist nach den §§ 170 bis 175 BVergG 2018 voraussichtlich eine Sektorentätigkeit. Antworte für Sektorenauftraggeber
(3. Teil BVergG 2018) und weise in einem Satz darauf hin, dass sonst die Bestimmungen für öffentliche Auftraggeber gelten.
"""}


def retrieve(question: str, mode: str, n: int = 5, sectors: bool | None = None,
             library: bool = True) -> tuple[list[dict], bool]:
    """Search single Absätze, return whole §§ (parent documents).

    `sectors` says whose rules are wanted: True ranks the rules for classic contracting authorities last, False those for
    Sektorenauftraggeber. None decides by the question: without the word "Sektor" the rules for Sektoren are ranked last.
    `library` also searches the sample documents. Returns (documents, scope_assumed).
    """
    hits = search(question, [LAW_PARTS, LIBRARY] if library else [LAW_PARTS], mode, n=40)
    manifest = json.loads((CORPUS / LAW / "manifest.json").read_text(encoding="utf-8"))["documents"]
    parents = {d["file"].split("_", 1)[0]: d for d in manifest}
    docs: dict[str, dict] = {}
    for h in hits:
        name = h["file"].rsplit("/", 1)[-1]
        if f"//{LAW_PARTS}/" in h["file"]:
            parent = parents[name.split("_", 1)[0]]
            path, label = CORPUS / LAW / parent["file"], f"{parent['section']} {parent['title']}".strip()
        else:
            path, label = CORPUS.parent / "sample_libraries" / LIBRARY / name, name
        if label not in docs:
            text = path.read_text(encoding="utf-8")
            docs[label] = {"file": label, "sectors": SECTORS in text.split("\n---\n", 1)[0],
                           "classic": CLASSIC in text.split("\n---\n", 1)[0],
                           "body": re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S)}
    ranked = list(docs.values())
    if sectors is not None:
        ranked.sort(key=lambda d: d["classic" if sectors else "sectors"])
        return ranked[:n], False
    assume = not re.search(r"sektor", question, re.I) and any(d["sectors"] for d in ranked[:n])
    if assume:
        ranked.sort(key=lambda d: d["sectors"])
    return ranked[:n], assume


def law_document(section: str) -> dict:
    manifest = json.loads((CORPUS / LAW / "manifest.json").read_text(encoding="utf-8"))["documents"]
    entry = next(d for d in manifest if d["section"] == section)
    text = (CORPUS / LAW / entry["file"]).read_text(encoding="utf-8")
    return {"file": f"{section} {entry['title']}".strip(), "sectors": SECTORS in text.split("\n---\n", 1)[0],
            "classic": CLASSIC in text.split("\n---\n", 1)[0], "body": re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S)}


def retrieve_case(question: str, n: int = 5, sectors: bool | None = None, extra: int = 4) -> tuple[list[dict], str, dict]:
    """`retrieve` plus the provisions behind the legal questions a concrete case raises (plan.py), law only.

    Returns (documents, assumed scope: "", "public" or "sectors", plan). The plain search always comes first and stays complete.
    """
    steps = plan(question)
    by_activity = sectors is None and steps["sector"] and not re.search("sektor", question, re.I)
    wanted = True if by_activity else sectors
    with ThreadPoolExecutor(4) as pool:
        first = pool.submit(retrieve, question, "vec", n, wanted, False)
        more = [pool.submit(retrieve, q, "vec", 2, wanted, False) for q in steps["queries"]]
        docs, assumed = first.result()
        lists = [f.result()[0] for f in more]
    known = {d["file"] for d in docs}
    for d in [x[i] for i in range(2) for x in lists if len(x) > i]:  # best hit of every query first
        if d["file"] not in known and len(known) < n + extra:
            known.add(d["file"])
            docs.append(d)
    docs += [law_document(s) for s in required_sections(question, wanted, steps["review"]) if not any(f.startswith(f"{s} ") for f in known)]
    if states := land.wanted(question, steps["review"]):
        # the review rules for the federation would contradict those of the state; § 327 explains the split
        docs = [d for d in docs if d["file"].startswith("§ 327 ") or FEDERAL_REVIEW not in d["body"][:600]] + land.documents(question, states)
    return docs, "sectors" if by_activity else "public" if assumed else "", steps


def scope_of(label: str) -> str:
    note = ONLY_FOR.get(" ".join(label.split()[:2]))
    return f" [{note}]" if note else ""


# Titles such as "§ 312 Verfahren" hide that the section covers a few kinds of contract only
ONLY_FOR = {s: "gilt nur für besondere Dienstleistungsaufträge nach Anhang XVI und für Personenverkehrsdienste auf der Schiene oder per U-Bahn, "
               "nicht für andere Aufträge" for s in ("§ 151", "§ 312")}


def build_prompt(question: str, hits: list[dict], assumed: str | bool, *, amounts: bool = True, sectors: bool | None = None) -> str:
    """Question and retrieved documents. `amounts` adds the thresholds in force and, for a contract value, the result by rule."""
    texts = [(h.get("body") or h.get("snippet") or "")[:30000] for h in hits]
    if amounts:
        needed = any(re.search(r"§ 12\b|§ 185\b|Anm\. 1:", f"{h['file']} {t}") for h, t in zip(hits, texts))
        day = day_of(question)
        decided = decide(question, True if assumed == "sectors" else sectors)
        texts = [resolve_references(current(t, day), thresholds_12(day)) for t in texts]
    context = "\n\n".join(f"[{i}] {h['file']}{scope_of(h['file'])}\n{t}" for i, (h, t) in enumerate(zip(hits, texts), 1))
    if amounts and needed:
        context += (f"\n\nGeltende Schwellenwerte im Jahr {day.year}, auch dort maßgeblich, wo andere Paragrafen darauf verweisen:\n"
                    + facts(day))
    if amounts and decided:
        context += ("\n\nErgebnis der Betragsprüfung, per Regel aus dem Gesetz berechnet und verbindlich. Übernimm es, soweit die Frage es "
                    "betrifft, und widersprich ihm nicht. Berechne den Auftragswert nicht selbst anders:\n" + as_text(decided))
    if amounts and (deadline := deadline_check(question, hits)):
        context += f"\n\nErgebnis der Fristprüfung, per Regel berechnet und verbindlich:\n{deadline['text']}"
    terms = "".join(f"\nBegriff: {t} = im Gesetz: {s}" for t, s in matches(question)) + "\n"
    states = list(dict.fromkeys(h["state"] for h in hits if h.get("state")))
    note = land.prompt_note(states) if states else "Fragt jemand danach, sage, dass dieses hier fehlt, und nenne Fristen und Gebühren des 4. Teils nur als Regel für den Bund. "
    return PROMPT.format(scope=SCOPE_NOTES.get("public" if assumed is True else assumed or "", ""), land=note, context=context, terms=terms, question=question)


def correction(question: str, hits: list[dict], assumed: str | bool, text: str, sectors: bool | None = None) -> str | None:
    """Follow-up message if a finished answer contradicts a result computed by rule, None if it fits."""
    ignored = contradiction(text, decide(question, True if assumed == "sectors" else sectors), deadline_check(question, hits))
    return ignored and (f"Deine Antwort widerspricht diesem per Regel berechneten, verbindlichen Ergebnis:\n{ignored}\n\n"
                        "Schreibe die ganze Antwort neu, sodass Begründung und Ergebnis dazu passen. Erwähne weder diese Korrektur noch die erste Fassung.")


def open_chat(messages: list[dict], *, think: bool | None = None, **options):
    """POST to the chat endpoint, returns the open HTTP response (pass stream=True to read it line by line)."""
    payload = {"model": os.environ["QMD_OPENAI_CHAT"], "temperature": 0.1, "messages": messages, **options}
    if think is not None:
        payload["chat_template_kwargs"] = {"enable_thinking": think}
    headers = {"Content-Type": "application/json"}
    if key := os.environ.get("QMD_OPENAI_KEY"):
        headers["Authorization"] = f"Bearer {key}"
    url = f"{os.environ['QMD_OPENAI_BASE_URL'].rstrip('/')}/chat/completions"
    return urllib.request.urlopen(urllib.request.Request(url, json.dumps(payload).encode(), headers), timeout=300)


def answer(question: str, hits: list[dict], assumed: str | bool, *, amounts: bool = True, think: bool | None = None) -> str:
    messages = [{"role": "user", "content": build_prompt(question, hits, assumed, amounts=amounts)}]
    for _ in range(2):
        with open_chat(messages, think=think) as resp:
            text = json.load(resp)["choices"][0]["message"]["content"] or ""
        follow_up = correction(question, hits, assumed, text) if amounts else None
        if not follow_up:
            break
        messages += [{"role": "assistant", "content": text}, {"role": "user", "content": follow_up}]
    return text


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("question")
    ap.add_argument("-c", "--collection", action="append")
    ap.add_argument("--mode", default="vec", choices=["vec", "keywords", "search", "vsearch", "query"])
    ap.add_argument("--simple", action="store_true", help="search the question as it is, without planning")
    args = ap.parse_args()

    if args.collection:
        hits, assumed = search(args.question, args.collection, args.mode, n=5, full=True), False
    else:
        hits, assumed = retrieve_case(args.question)[:2] if args.mode == "vec" and not args.simple else retrieve(args.question, args.mode)
    if not hits:
        print("Keine relevanten Dokumente gefunden.")
        return 1
    print("Quellen:", *(f"  [{i}] {h['file']}" for i, h in enumerate(hits, 1)), sep="\n")

    if not os.environ.get("QMD_OPENAI_BASE_URL") or not os.environ.get("QMD_OPENAI_CHAT"):
        print("Keine Antwortsynthese: QMD_OPENAI_BASE_URL und QMD_OPENAI_CHAT setzen.", file=sys.stderr)
        return 0
    print("\n" + answer(args.question, hits, assumed))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
