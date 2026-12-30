#!/usr/bin/env python3
"""QMD retrieval + answer from an OpenAI-compatible LLM.

  python3 QMD/ask.py "Was gilt als Bauauftrag?" [-c bvergg_2018] [--mode vec|keywords|search|vsearch|query]

Run it with `uv run`. Env: as in gateway.py.
"""
from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from amounts import current, documents as law_files, facts, former, former_text, resolve_references, thresholds_12
import acts
import cases
import claims
import coverage
import details
import functools
import land
import lean
import notes
import readings
import special
import timespans
from citations import find_citations
from gateway import chat
from glossary import matches
from plan import plan
from qmd_client import search
from period import period
from rules import TOPIC, again_note, amounts_in, area_note, as_text, contradiction, day_of, deadline_check, decide, direct_award_note, conflict_note, earlier_note, extra_note, limits_text, one_kind, other_procedures_note, problem, required_sections, running_note, single_lot_note, verdict_beside_question

PROMPT = """Beantworte die Frage nur anhand der Dokumente. Nenne die Quelle als [Nummer] mit § und Absatz.
Die Nummer in eckigen Klammern zählt nur die Dokumente. Den Paragrafen nimm aus der Überschrift des Dokuments.
Setze Anführungszeichen nur bei wörtlich übernommenem Text. Steht die Antwort nicht darin, sage das ausdrücklich. Regelt das erkennbar ein anderes Gesetz, eine Norm oder die Rechtsprechung, nenne sie,
aber keine Inhalte daraus.
{structure}
Fehlt in den Dokumenten eine Bestimmung, folgt daraus nicht, dass etwas erlaubt, verboten oder sofort möglich ist. Sage dann, dass sie fehlt.
Vieles entscheidet sich schon am Sachverhalt: Was die Ausschreibung laut Frage verlangt, gilt für Auftraggeber und Bieter, solange nicht gefragt ist, ob sie es
verlangen darf. Folgt die Antwort aus dem Vergleich dieser Vorgabe mit den Angaben der Frage, etwa einem Datum, einer Summe oder einem vorgelegten Nachweis,
lass das Ergebnis am Ende nicht offen und begründe es mit der Vorgabe. Schreibe dann nicht, dass eine Bestimmung fehlt. Braucht die Antwort dagegen eine Rechtsregel,
die in den Dokumenten fehlt, sage das.
Beantworte jeden Teil der Frage für genau den geschilderten Fall. Trifft eine Ausnahme auf ihn zu, gilt im Ergebnis die Ausnahme.
Lass Zusätze weg, nach denen nicht gefragt ist, besonders Regeln für andere Auftragsarten.
{review}
„Nicht erreicht“ heißt: Ein gleich hoher Wert ist schon zu hoch. „Übersteigt“ heißt: Ein gleich hoher Wert zählt noch nicht.
„Höchstens“, „bis zu“, „nicht mehr als“ und „nicht älter als“ heißen: Ein genau gleicher Wert ist noch erlaubt. „Mindestens“ heißt: Ein genau gleicher Wert genügt.
„Bis spätestens 7 Tage vor Ablauf“ heißt: 8 Tage vorher ist rechtzeitig, 6 Tage vorher ist zu spät.
Erlaubt das Gesetz etwas bis zu einer Grenze, ist weniger auch erlaubt. Müssen mehrere Voraussetzungen zugleich erfüllt sein, zum Beispiel a) und b), nenne im Ergebnis alle.
„§§ 5 bis 9“ umfasst auch die §§ 6, 7 und 8.
Fragt jemand nach einer Frist oder einem Betrag und das Gesetz nennt mehrere, stelle zuerst fest, welcher Fall vorliegt, zum Beispiel Post oder elektronisch,
und nenne dann nur den Wert für diesen Fall als Ergebnis.
Lässt sich nicht erkennen, was gemeint ist, zum Beispiel bei einem einzelnen Wort, sage zuerst, dass die Frage zu ungenau ist. Nenne dann höchstens drei
mögliche Bedeutungen mit je einem Satz und Fundstelle und frage, welche gemeint ist.
Bei Fragen, die Ja oder Nein verlangen: Beginne nicht mit Ja oder Nein. Schreibe zuerst die Regel mit ihrer Grenze, vergleiche dann
den Wert aus der Frage damit (kleiner, gleich oder größer) und schreibe erst danach das Ergebnis als „Ergebnis: Ja, …“ oder „Ergebnis: Nein, …“.
Gibt es eine Regel mit Ausnahme und sagt die Frage nichts, was die Ausnahme erfüllt, richtet sich das Ja oder Nein nach der Regel: „Nein, außer …“ oder „Ja, außer …“. Hängt es von einer Voraussetzung ab, schreibe „Ja, wenn …“ und nenne die Voraussetzung ohne Verneinung.
{scope}
{context}
{terms}
Frage: {question}
Antwort:"""
STRUCTURE = """Aufbau des BVergG 2018: 2. Teil öffentliche Auftraggeber, 3. Teil Sektorenauftraggeber, 4. Teil Rechtsschutz. Nicht darin geregelt sind
Konzessionen (eigenes Gesetz: BVergGKonz 2018) und Aufträge im Verteidigungs- und Sicherheitsbereich (eigenes Gesetz: BVergGVS 2012)."""
REVIEW = """Rechtsschutz: Der 4. Teil gilt nur für Auftraggeber im Vollziehungsbereich des Bundes (§ 327). Geht es um eine Nachprüfung bei einem Land, einer Stadt
oder Gemeinde oder deren Unternehmen, entscheidet das Landesverwaltungsgericht nach einem Landesgesetz. {land}Die Stillhaltefrist steht im 2. und 3. Teil und gilt für alle.
Das BVergG 2018 gilt seit August 2018 und regelt nur, wie Auftraggeber Leistungen einkaufen, nicht den Verkauf eigener Sachen."""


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
Die beschriebene Tätigkeit wurde als Sektorentätigkeit nach den §§ 170 bis 175 BVergG 2018 eingeordnet. Ein Auftraggeber der öffentlichen Hand ist dabei
Sektorenauftraggeber. Das Ergebnis muss daher aus dem 3. Teil (§§ 166 bis 326) stammen. Weise nur in einem Schlusssatz darauf hin, dass ohne
Sektorentätigkeit die Bestimmungen für öffentliche Auftraggeber (2. Teil) gelten.
"""}


@functools.cache
def law_parts() -> dict[str, dict]:
    """Which Absatz a file of the search index holds, by its two leading numbers ("0080_06")."""
    manifest = json.loads((CORPUS / LAW_PARTS / "manifest.json").read_text(encoding="utf-8"))
    return {"_".join(d["file"].split("_")[:2]): d for d in manifest["documents"]}


def retrieve(question: str, mode: str, n: int = 5, sectors: bool | None = None,
             library: bool = True) -> tuple[list[dict], bool]:
    """Search single Absätze, return whole §§ (parent documents).

    `sectors` says whose rules are wanted: True ranks the rules for classic contracting authorities last, False those for
    Sektorenauftraggeber. None decides by the question: without the word "Sektor" the rules for Sektoren are ranked last.
    `library` also searches the sample documents. Returns (documents, scope_assumed); `absaetze` of a document are the ones that matched, best first.
    """
    hits = search(question, [LAW_PARTS, LIBRARY] if library else [LAW_PARTS], mode, n=40)
    parents = {d["file"].split("_", 1)[0]: d for d in law_files()}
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
            docs[label] = {"file": label, "absaetze": [], "sectors": SECTORS in text.split("\n---\n", 1)[0],
                           "classic": CLASSIC in text.split("\n---\n", 1)[0],
                           "body": re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S)}
        absatz = law_parts().get("_".join(name.split("_")[:2]), {}).get("absatz") if f"//{LAW_PARTS}/" in h["file"] else None
        if absatz and absatz not in docs[label]["absaetze"]:
            docs[label]["absaetze"].append(absatz)
    ranked = list(docs.values())
    if sectors is not None:
        ranked.sort(key=lambda d: d["classic" if sectors else "sectors"])
        return ranked[:n], False
    assume = not re.search(r"sektor", question, re.I) and any(d["sectors"] for d in ranked[:n])
    if assume:
        ranked.sort(key=lambda d: d["sectors"])
    return ranked[:n], assume


def law_document(section: str) -> dict:
    entry = next(d for d in law_files() if d["section"] == section)
    text = (CORPUS / LAW / entry["file"]).read_text(encoding="utf-8")
    return {"file": f"{section} {entry['title']}".strip(), "sectors": SECTORS in text.split("\n---\n", 1)[0],
            "classic": CLASSIC in text.split("\n---\n", 1)[0], "body": re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S)}


def contestable_decisions() -> dict:
    """§ 2 is too long to supply whole; for reviews only the list of decisions that can be contested matters."""
    entry = law_document("§ 2")
    item = re.search(r"\b15\. Entscheidung .*?(?=\s16\. )", entry["body"], re.S)
    return {**entry, "body": f"Auszug, nur Z 15:\n{item[0]}"} if item else entry  # renumbered: better too long than missing


def read_amounts(question: str) -> None:
    """Lets the small model say what the amounts stand for; rules.py uses it from then on."""
    if re.search(TOPIC, question, re.I):
        details.learn(question, amounts_in(question))


def retrieve_case(question: str, n: int = 5, sectors: bool | None = None, extra: int = 4, always: bool = False) -> tuple[list[dict], str, dict]:
    """`retrieve` plus the provisions behind the legal questions a concrete case raises (plan.py), law only.

    Returns (documents, assumed scope: "", "public" or "sectors", plan). The plain search always comes first and stays complete.
    `covered` of the plan is "nein" if the texts say nothing about the question: then there are no documents and `fixed` is the answer. `always` searches even then.
    `missing` names law that is needed but not held (coverage.py).
    `act` of the plan names the BVergGKonz 2018 or the BVergGVS 2012 if the question belongs to one of them (acts.py); then only its provisions are supplied.
    `lean` of the plan is what the program lean4austrianlaw decided (lean.py), None if it did not; `lean_failed` says it could not be reached.
    """
    with ThreadPoolExecutor(5) as pool:
        held = pool.submit(coverage.check, question, lambda: retrieve(question, "vec", n, sectors, False)[0])
        unusual, proven = pool.submit(special.find, question), pool.submit(lean.find, question)
        read = pool.submit(read_amounts, question)
        steps = plan(question)
        steps["special"], kind = unusual.result()
        read.result()
        try:
            steps["lean"] = proven.result()
        except OSError as e:
            lean.log.warning("Lean: %s", e)
            steps |= {"lean": None, "lean_failed": True}
        steps["covered"], steps["missing"] = held.result()
    if act := acts.which(question, steps["special"]):
        return act_documents(question, act, steps), "", steps | {"act": act, "lean": None, "special": {}, "covered": "ja"}
    if steps["covered"] == "nein" and not always:
        return [], "", steps | {"lean": None, "queries": [], "fixed": coverage.answer(steps["missing"])}
    by_activity = sectors is None and steps["sector"] and not re.search("sektor", question, re.I)
    wanted = True if by_activity else sectors
    if wanted:
        steps["lean"] = None  # its rules are those for classic contracting authorities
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
    docs += [law_document(s) for s in lean.sections(steps["lean"]) if not any(d["file"].startswith(f"{s} ") for d in docs)]
    if steps.get("activity_section") and by_activity and not any(d["file"].startswith(steps["activity_section"] + " ") for d in docs):
        docs.append(law_document(steps["activity_section"]))
    if not problem():
        steps["special"] = special.needed(question, steps["special"], decide(question, wanted))
    unusual_docs = special.documents_for(steps["special"], kind, bool(wanted), day_of(question))
    special.judge(question, unusual_docs)
    docs = special.add(docs, unusual_docs)
    if any(d["file"].startswith("§ 343 ") for d in docs) and not any(d["file"].startswith("§ 2 ") for d in docs):
        docs.append(contestable_decisions())
    if states := land.wanted(question, steps["review"]):
        # the review rules for the federation would contradict those of the state; § 327 explains the split
        docs = [d for d in docs if d["file"].startswith("§ 327 ") or FEDERAL_REVIEW not in d["body"][:600]] + land.documents(question, states)
    sections = [" ".join(d["file"].split(" ")[:2]) for d in docs if d["file"].startswith(("§ ", "Anl. ")) and not d.get("state")]
    with ThreadPoolExecutor(2) as pool:
        interpretations = pool.submit(readings.documents, question, sections)
        explained = pool.submit(notes.documents, question, sections)
        docs += cases.documents(question, steps["queries"], sections)
        docs += interpretations.result() + explained.result()
    return docs, "sectors" if by_activity else "public" if assumed else "", steps


def act_documents(question: str, act: str, steps: dict) -> list[dict]:
    """Provisions of one of the two other federal laws, § 9 BVergG 2018 that leads there, and the law on its review."""
    docs = acts.documents(question, act, steps["queries"])
    docs += [{k: v for k, v in d.items() if k != "special"} for d in special.documents_for({acts.ACTS[act]["special"]: True}, None, False, day_of(question))]
    if states := land.wanted(question, steps["review"]):
        docs += land.documents(question, states)
    elif steps["review"]:
        own = [f"{acts.ACTS[act]['short']} {s}" for s in acts.ACTS[act]["review"]]
        docs += [acts.hit(n, day_of(question)) for n in own if n not in land.names(docs)]
        if act == "verteidigung":  # § 135 BVergGVS 2012: the 4th part of the BVergG 2018 applies
            found = [d for d in retrieve(question, "vec", 40, False, False)[0] if FEDERAL_REVIEW in d["body"][:600]][:4]
            docs += found + [law_document(s) for s in ("§ 327", "§ 343") if not any(d["file"].startswith(f"{s} ") for d in found)]
    return docs


def act_of(hits: list[dict]) -> str | None:
    """Key of the other federal law (acts.py) this answer rests on, None for the BVergG 2018."""
    return next((h["act"] for h in hits if h.get("act")), None)


def scope_of(label: str) -> str:
    note = ONLY_FOR.get(" ".join(label.split()[:2]))
    return f" [{note}]" if note else ""


# Titles such as "§ 312 Verfahren" hide that the section covers a few kinds of contract only
ONLY_FOR = {s: "gilt nur für besondere Dienstleistungsaufträge nach Anhang XVI und für Personenverkehrsdienste auf der Schiene oder per U-Bahn, "
               "nicht für andere Aufträge" for s in ("§ 151", "§ 312")}


def wording_on(hit: dict, day: datetime.date) -> dict | None:
    """The former wording of a supplied section if it applied on this day."""
    name = re.match(r"(§ \d+[a-z]?|Anl\. \d+)\b", hit["file"])
    return None if not name or hit.get("state") or hit.get("case") else former(name[1], day)


def in_wording_of(hit: dict, text: str, day: datetime.date) -> str:
    if not (version := wording_on(hit, day)):
        return text
    if text.startswith("Auszug"):  # § 2 Z 15 only
        return text
    head = re.match(r"\s*# .*\n+(?:> .*\n+)?", text)
    until = ".".join(str(int(x)) for x in reversed(version["to"].split("-")))
    return (head[0] if head else "") + f"[Fassung, die bis {until} galt]\n" + former_text(re.match(r"\S+ \w+", hit["file"])[0], day)


DATED = """

Für ein Vergabeverfahren gilt die Rechtslage am Tag seiner Einleitung, auch wenn das Gesetz später geändert wurde (§ 376). Die Frage nennt eine Zeit.
Die Bestimmungen oben stehen in der Fassung vom {day}. Nenne im Ergebnis, für welchen Zeitraum es gilt, und keine Beträge aus anderen Fassungen.
Sind mehrere Zeiträume möglich, nenne das Ergebnis für jeden.
"""
TOO_OLD = """

Die Frage nennt eine Zeit vor dem 21.8.2018. Damals galt das BVergG 2006, das hier fehlt. Sage das zuerst und beantworte die Frage nicht nach dem BVergG 2018.
"""


UNREADABLE = """

Die Betragsprüfung ist ausgefallen, weil sich der Aufbau des Gesetzestextes geändert hat. Sage das zuerst. Nenne Schwellenwerte und Grenzen nur mit dem
Hinweis, dass sie nicht geprüft sind und im RIS nachgesehen werden müssen.
"""


def wordings(question: str, hits: list[dict]) -> list[str]:
    """The texts of the documents on the day the question is about, with the amounts in force then."""
    texts = [(h.get("body") or h.get("snippet") or "")[:30000] for h in hits]
    if problem():
        return texts
    day = day_of(question)
    return [t if h.get("act") else resolve_references(current(in_wording_of(h, t, day), day), thresholds_12(day)) for h, t in zip(hits, texts)]


def doubts(question: str, hits: list[dict], assumed: str | bool, text: str, sectors: bool | None = None) -> list[str]:
    """Statements of the answer that contradict the provision they cite (claims.py)."""
    decided = acts.context_note(act, question) if (act := act_of(hits)) else as_text(decide(question, True if assumed == "sectors" else sectors))
    return claims.doubtful(question, text, hits, wordings(question, hits), decided)


def remarks(question: str, hits: list[dict], assumed: str | bool, text: str, sectors: bool | None = None) -> str:
    """What is added to a finished answer by rule, not left to the model."""
    if act_of(hits):
        return ""
    exempt = any(s.get("fits") and special.CASES[s["key"]]["effect"] == "exempt" for h in hits for s in h.get("special") or [])
    direct = "" if exempt else direct_award_note(text, decide(question, True if assumed == "sectors" else sectors))
    return direct + readings.note(text, hits)


def build_act_prompt(question: str, hits: list[dict], act: str) -> str:
    """As build_prompt for the BVergGKonz 2018 or the BVergGVS 2012, without any amount or rule of the BVergG 2018."""
    texts = wordings(question, hits)
    context = "\n\n".join(f"[{i}] {'' if h.get('law') else 'BVergG 2018 '}{h['file']}\n{t}" for i, (h, t) in enumerate(zip(hits, texts), 1)) + acts.context_note(act, question)
    states = list(dict.fromkeys(h["state"] for h in hits if h.get("state")))
    terms = "".join(f"\nBegriff: {t} = im Gesetz: {s}" for t, s in matches(question)) + "\n"
    return PROMPT.format(structure=acts.structure(act), review=acts.review(act, bool(states)) + "\n" + land.prompt_note(states) + cases.prompt_note(hits, question),
                         scope="", context=context, terms=terms, question=question)


def build_prompt(question: str, hits: list[dict], assumed: str | bool, *, amounts: bool = True, sectors: bool | None = None, proven: dict | None = None) -> str:
    """Question and retrieved documents. `amounts` adds the thresholds in force and, for a contract value, the result by rule.

    `proven` is the result of lean.py: its text stands above the answer, the model only explains it."""
    if act := act_of(hits):
        return build_act_prompt(question, hits, act)
    texts = [(h.get("body") or h.get("snippet") or "")[:30000] for h in hits]
    broken = amounts and problem()
    amounts = amounts and not broken
    if amounts:
        needed = any(re.search(r"§ 12\b|§ 185\b|Anm\. 1:", f"{h['file']} {t}") for h, t in zip(hits, texts))
        day, asked = day_of(question), period(question)
        if asked and day != datetime.date.today():  # a decision is not outdated for a question about the same former wording
            hits = [h | {"changed": [s for s in h["changed"] if not former(s, day)]} if h.get("case") else h for h in hits]
        decided = decide(question, True if assumed == "sectors" else sectors)
        texts = wordings(question, hits)
    context = "\n\n".join(f"[{i}] {h['file']}{scope_of(h['file'])}{cases.heading_note(h)}{notes.heading_note(h)}\n{t}" for i, (h, t) in enumerate(zip(hits, texts), 1))
    if amounts and needed:
        context += (f"\n\nGeltende Schwellenwerte im Jahr {day.year}, auch dort maßgeblich, wo andere Paragrafen darauf verweisen:\n"
                    + facts(day))
    if broken:
        context += UNREADABLE
    if amounts and not asked:
        context += TOO_OLD
    elif amounts and asked != (datetime.date.today(),) * 2:
        context += DATED.format(day=f"{day.day}.{day.month}.{day.year}")
        if limits_note := limits_text(question, True if assumed == "sectors" else sectors):
            context += f"Beträge je nach Tag der Einleitung, per Regel aus den Fassungen gelesen und verbindlich. Der Schwellenwert und die Grenze der Direktvergabe sind zweierlei:\n{limits_note}"
    context += (note := special.prompt_note(hits))
    if amounts and decided:
        context += ("\n\nErgebnis der Betragsprüfung, per Regel aus dem Gesetz berechnet und verbindlich" + (", falls das Gesetz auf diesen Auftrag anwendbar ist. " if note else ". ")
                    + "Übernimm es, soweit die Frage es betrifft, und widersprich ihm nicht. Berechne den Auftragswert nicht selbst anders:\n" + as_text(decided))
    by_rule = (question, True if assumed == "sectors" else sectors)
    if amounts and (without_value := extra_note(*by_rule) or earlier_note(*by_rule) or again_note(*by_rule) or single_lot_note(*by_rule) or running_note(*by_rule)):
        context += f"\n\nErgebnis der Betragsprüfung, per Regel aus dem Gesetz berechnet und verbindlich:\n{without_value}"
    if amounts and (area := area_note(*by_rule)):
        context += f"\n\nSchwellenbereich, per Regel aus dem Gesetz berechnet und verbindlich:\n{area}"
    if amounts and (others := other_procedures_note(*by_rule)):
        context += f"\n\nAndere Verfahren, per Regel aus dem Gesetz gelesen und verbindlich:\n{others}"
    if conflict := conflict_note(*by_rule):
        context += f"\n\nInteressenkonflikt, per Regel an der Frage erkannt:\n{conflict}"
    if amounts and (deadline := deadline_check(question, hits)):
        context += f"\n\nErgebnis der Fristprüfung, per Regel berechnet und verbindlich:\n{deadline['text']}"
    if amounts and (timed := {"text": proven["sentence"]} if proven else timespans.check(question, hits)):
        context += f"\n\nErgebnis der Zeitprüfung, per Regel im Kalender berechnet und verbindlich. Sie sagt nichts über andere Voraussetzungen:\n{timed['text']}"
    terms = "".join(f"\nBegriff: {t} = im Gesetz: {s}" for t, s in matches(question)) + "\n"
    states = list(dict.fromkeys(h["state"] for h in hits if h.get("state")))
    federal = "Der Auftraggeber dieser Frage gehört zum Bund oder steht in seinem Eigentum (per Regel am Namen erkannt): Zuständig ist das Bundesverwaltungsgericht nach dem 4. Teil. "
    note = land.prompt_note(states) if states else federal if land.is_federal(question) else "Fragt jemand danach, sage, dass dieses hier fehlt, und nenne Fristen und Gebühren des 4. Teils nur als Regel für den Bund. "
    review = REVIEW.format(land=note + cases.prompt_note(hits, question) + readings.prompt_note(hits) + notes.prompt_note(hits))
    return PROMPT.format(structure=STRUCTURE, review=review, scope=SCOPE_NOTES.get("public" if assumed is True else assumed or "", ""),
                         context=context, terms=terms, question=question) + lean.instruction(proven)


def uses_classic_rules(text: str) -> bool:
    """Does the result (from "Ergebnis" on, else the whole answer) rest on the 2nd part of the law only?"""
    def numbers(part: str) -> set[int]:
        return {int(re.sub(r"\D", "", c["section"])) for c in find_citations(part) if c["section"].startswith("§")}
    plain = text.replace("*", "")
    main = re.split(r"(?m)^.{0,4}(?:Hinweis|Wäre|Sonst)\b", plain)[0]  # the closing remark names the other part on purpose
    found = numbers(main)
    denied = re.search(r"(?:kein\w*|nicht (?:unter|als)\b[^.]{0,80}) Sektoren(?:tätigkeit|auftraggeber)|Daher gelten[^.]{0,60}öffentliche Auftraggeber", main)
    return bool(any(20 <= n <= 165 for n in found) and (denied or not any(176 < n <= 326 for n in found)))


def wrong_numbers(text: str, hits: list[dict]) -> list[str]:
    """"[4] § 4" although source 4 is § 20 of a state law and does not name § 4."""
    found = []
    for m in re.finditer(r"\[(\d+)\][,:]?\s*\(?§ (\d+[a-z]?)\b(?! Abs\. \w+(?: Z \w+)? BVergG| BVergG)", text.replace("*", "")):
        hit = hits[int(m[1]) - 1] if 0 < int(m[1]) <= len(hits) else {}
        if hit.get("law") and hit["section"] != f"§ {m[2]}" and not re.search(rf"§§? (?:\d+\w?, )*{m[2]}\b", hit["body"]):
            found.append(f"Quelle [{m[1]}] ist {hit['law']} {hit['section']}, nicht § {m[2]}")
    return list(dict.fromkeys(found))


TRIES = 3  # the first answer and at most two corrections


# English words the model slips into German sentences; none is also German ("also", "still") or usual in names ("of", "and")
ENGLISH = re.compile(r"(?<![\w-])(?:the|this|these|those|which|however|therefore|thus|hence|moreover|furthermore|further|otherwise|instead|unless|although|though|whether|because|since|while"
                     r"|if|is|are|been|has|have|does|would|should|could|must|cannot|not|only|very|already|earlier|later|previous|below|above|between|within|without|with|from"
                     r"|according|regardless|respectively|actually|usually|generally|typically|clearly|purchase|contract|closest|nearest|appropriate|[a-z]{3,}ly|likel[iy]hood|both|either|neither|each|its|their)(?![\w-])", re.I)


def english(text: str, question: str, hits: list[dict]) -> list[str]:
    """English words of the answer that stand neither in the question nor in a document."""
    found = dict.fromkeys(ENGLISH.findall(text))
    if not found:
        return []
    known = " ".join([question, *(f"{h['file']} {h.get('body') or h.get('snippet') or ''}" for h in hits)])
    return [w for w in found if not re.search(rf"\b{w}\b", known, re.I)]


def not_supplied(text: str, hits: list[dict], act: str) -> list[str]:
    """Provisions of this law the answer cites with an Absatz although they were neither supplied nor named in what was: often the number of the source."""
    given = land.names(hits)
    known = " ".join([*(h["body"] for h in hits), acts.structure(act)])
    return sorted({f"{c['section']} Abs. {c['absatz']}" for c in land.find_state_citations(text, [n for n in given if n], given)[0]
                   if c["absatz"] and c["section"] in acts.sections() and c["section"] not in given and not re.search(rf"\b{re.escape(c['section'].split(' ', 2)[2].removeprefix('§ '))} Abs\. {c['absatz']}\b", known)})


def correction(question: str, hits: list[dict], assumed: str | bool, text: str, sectors: bool | None = None, proven: dict | None = None) -> str | None:
    """Follow-up message if a finished answer contradicts a result computed by rule, None if it fits."""
    act = act_of(hits)
    decided = [] if act else decide(question, True if assumed == "sectors" else sectors)
    ignored = None if act else contradiction(text, decided, deadline_check(question, hits))
    if ignored and decided and (kind := one_kind(decided)):
        ignored += f"\nDer Auftrag ist: {kind}. Ordne ihn nicht anders ein und wende keine Grenze für andere Auftragsarten an."
    if not ignored and not proven and not act:  # Lean has decided this, the explanation states no result of its own
        ignored = timespans.contradiction(text, question, timespans.check(question, hits))
    if not ignored and assumed == "sectors" and uses_classic_rules(text):
        ignored = "Der Auftrag gehört zu einer Sektorentätigkeit. Das Ergebnis richtet sich nach dem 3. Teil (§§ 166 bis 326), nicht nach dem 2. Teil (§§ 4 bis 165)."
    names = land.names(hits)
    if not ignored and any(names):
        cited = land.find_state_citations(text, [n for n in names if n], names)[0]
        if invented := sorted({c["section"] for c in cited if c["section"] not in land.sections() and c["section"] not in acts.sections()}):  # often the source number taken for the section
            ignored = (f"Diese Fundstellen gibt es nicht: {', '.join(invented)}. Vorgelegt wurden: "
                       + ", ".join(f"[{i}] = {n}" for i, n in enumerate(names, 1) if n) + ".")
    if not ignored and act:
        ignored = acts.two_verdicts(text)
    if not ignored and act and (foreign_sections := not_supplied(text, hits, act)):
        ignored = (f"Diese Fundstellen wurden nicht vorgelegt: {', '.join(foreign_sections)}. Vorgelegt wurden: " + ", ".join(f"[{i}] = {n}" for i, n in enumerate(names, 1) if n) + ".")
    if not ignored and (wrong := wrong_numbers(text, hits)):
        ignored = "Die Quellennummer ist nicht die Paragrafennummer: " + "; ".join(wrong) + "."
    if not ignored and (unknown := cases.invented(text, hits, question)):
        ignored = f"Diese Geschäftszahlen stehen in keinem vorgelegten Dokument: {', '.join(unknown)}. Nenne nur Entscheidungen, die vorgelegt wurden."
    if not ignored and (dates := cases.wrong_dates(text, hits)):
        ignored = "Falsches Datum: " + "; ".join(dates) + "."
    if not ignored and (foreign := re.search(r"[\u3040-\u30ff\u4e00-\u9fff]+", text)):
        return f"Deine Antwort enthält fremde Schriftzeichen („{foreign[0]}“). Schreibe die ganze Antwort neu, nur auf Deutsch. Erwähne diese Korrektur nicht."
    if not ignored and (missing := special.overlooked(text, hits)):
        return ("Deine Antwort behandelt diese Bestimmungen nicht, die vor den Beträgen zu prüfen sind:\n" + missing + "\n\nSchreibe die ganze Antwort neu. Prüfe die Bestimmungen "
                "am Sachverhalt der Frage und nenne ihre Fundstelle. Passt eine nicht, sage in einem Satz warum. Erwähne weder diese Korrektur noch die erste Fassung.")
    if not ignored:
        ignored = special.unfollowed(question, text, hits) or None
    if not ignored:
        ignored = verdict_beside_question(question, text)
    if not ignored and (foreign_words := english(text, question, hits)):
        return (f"Deine Antwort enthält englische Wörter ({', '.join(foreign_words)}). Schreibe die ganze Antwort neu, nur auf Deutsch und inhaltlich unverändert. "
                "Erwähne diese Korrektur nicht.")
    return ignored and (f"Deine Antwort widerspricht diesem vorab geprüften, verbindlichen Ergebnis:\n{ignored}\n\n"
                        "Schreibe die ganze Antwort neu, sodass Begründung und Ergebnis dazu passen. Erwähne weder diese Korrektur noch die erste Fassung.")


def answer(question: str, hits: list[dict], assumed: str | bool, *, amounts: bool = True, think: bool | None = None, proven: dict | None = None) -> str:
    """`proven`: "lean" of the plan retrieve_case returns; its text opens the answer."""
    proven = proven if amounts else None
    messages = [{"role": "user", "content": build_prompt(question, hits, assumed, amounts=amounts, proven=proven)}]
    checked = not amounts
    for attempt in range(TRIES):
        text = chat(messages, think)["content"]
        follow_up = correction(question, hits, assumed, text, proven=proven) if amounts else None
        if not follow_up and not checked and attempt < TRIES - 1:
            checked = True  # one rewrite for this reason is enough
            if found := doubts(question, hits, assumed, text):
                follow_up = claims.follow_up(found)
        if not follow_up:
            break
        messages += [{"role": "assistant", "content": text}, {"role": "user", "content": follow_up}]
    return (proven["text"] if proven else "") + text + (remarks(question, hits, assumed, text) if amounts else readings.note(text, hits))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("question")
    ap.add_argument("-c", "--collection", action="append")
    ap.add_argument("--mode", default="vec", choices=["vec", "keywords", "search", "vsearch", "query"])
    ap.add_argument("--simple", action="store_true", help="search the question as it is, without planning")
    args = ap.parse_args()

    if args.collection:
        hits, assumed, steps = search(args.question, args.collection, args.mode, n=5, full=True), False, {}
    else:
        hits, assumed, steps = retrieve_case(args.question) if args.mode == "vec" and not args.simple else (*retrieve(args.question, args.mode), {})
        if steps.get("failed"):
            print("Kein Sprachmodell erreichbar: Gesucht wurde nur mit der Frage selbst, es können Bestimmungen fehlen.", file=sys.stderr)
        if steps.get("lean_failed"):
            print("Lean ist nicht erreichbar (QMD_LEAN): Das Datum des Nachweises wurde nicht damit berechnet.", file=sys.stderr)
    if steps.get("fixed"):
        print(steps["fixed"])
        return 0
    if not hits:
        print("Keine relevanten Dokumente gefunden.")
        return 1
    print("Quellen:", *(f"  [{i}] {h['file']}" for i, h in enumerate(hits, 1)), sep="\n")

    try:
        print("\n" + answer(args.question, hits, assumed, proven=steps.get("lean")) + coverage.note(steps.get("missing", [])))
    except (OSError, ValueError) as e:
        print(f"Keine Antwort vom Sprachmodell: {e}. Zugang siehe QMD/README.md.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
