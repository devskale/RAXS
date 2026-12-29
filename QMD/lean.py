"""Is a certificate usable by its date? Calculated by lean4austrianlaw, a program whose rules are proven to agree with each other.

A model only reads the facts out of the question (`read`), rules compare them with its wording (`fits`), Lean decides. Its sentence is put above the
answer unchanged, together with the facts it rests on; the model just explains it. Only days and codes are sent to the program, never the question.
Whatever is missing or does not fit gives None, then everything works as without Lean.

Measured on 35 questions, two runs: 69 of 70 right with the fixed sentence, 62 of 70 when the model was only told the result. No lawyer has reviewed the rules.

Env: QMD_LEAN, the command that starts legal-demo, here or through ssh. Without it Lean is not used.
"""
from __future__ import annotations

import datetime
import json
import logging
import os
import re
import shlex
import subprocess

from gateway import chat_json
from period import MONTHS, NAMES
from timespans import LIMIT, SPAN, dates_in, german, number
from words import CONFIG

KNOWN = json.loads((CONFIG / "evidence_facts.json").read_text(encoding="utf-8"))
KINDS, PROCEDURES = KNOWN["kinds"], KNOWN["procedures"]
DAYS = {"laterOn": "Frist zum Vorlegen bis", "checkedOn": "Prüfung der Eignung am", "awardOn": "Zuschlag am", "limitOn": "Höchstalter gerechnet zum"}
STATES = {"covers": ("Er sagt etwas über den Stand an diesem Tag aus", "Er sagt nichts über den Stand an diesem Tag aus"),
          "newest": ("es ist die zuletzt ausgestellte Bescheinigung", "es gibt eine neuere Bescheinigung"),
          "accurate": ("der Inhalt trifft an diesem Tag noch zu", "der Inhalt trifft an diesem Tag nicht mehr zu")}
SAYS_SO = {"covers": r"\bstand\b|\bsagt?\b|aussage|weist", "newest": r"zuletzt|neuere?|neueste|letzt", "accurate": r"\btr[aie]f|stimm|inhalt"}  # words without which a state was made up
ABOUT_THE_DAY = r"\büber (?:den|diesen) (?:tag|stand|\d)|\bden stand am\b"  # then the question says what the certificate covers
CHANGED = datetime.date(2026, 3, 1)  # procedures started from this day on follow the new § 79
SECONDS = 15
OTHER_LAW = r"sektor|konzession|verteidigung|rahmenvereinbarung|dynamisch\w* beschaffung"  # not modelled
ABOUT_AGE = r"verwend|verwert|gültig|gelten|\balt\b|\balte|älter|\balters|datum|aktuell|\bpass(?:t|en)\b|\breich(?:t|en)\b|genüg|zu spät"  # what a question on the date of a certificate asks
log = logging.getLogger("raxs")

READ = """Lies aus der Frage die Tatsachen zum Datum eines Eignungsnachweises heraus. Beurteile nichts und rechne nichts, übernimm nur, was dort steht.
Was nicht dasteht, ist null. Tage als JJJJ-MM-TT.

Antworte als JSON mit genau diesen Feldern:
"kind": Art des Nachweises, eine von:
{kinds}
Eine Auskunft aus einer Verwaltungsstrafevidenz ist nie "authorization", auch wenn sie die Befugnis betrifft: nach § 35 LSD-BG zur Befugnis "wageRecord", sonst "penaltyRecord"
"procedure": Verfahrensart, eine von:
{procedures}
"initiatedOn": Tag, an dem das Verfahren eingeleitet wurde. Steht nur ein Monat da, der erste Tag davon. Steht nur ein Jahr da, null
"eventOn": Tag des Ereignisses, das bei der Verfahrensart in Klammern steht
"laterOn": Ende einer Frist zum Nachreichen oder Vorlegen von Nachweisen, die nach diesem Ereignis gesetzt wurde
"issued": Ausstellungstag des Nachweises
"limitMonths": Höchstalter in Monaten, das die Ausschreibung verlangt, als Zahl. Nennt sie keines, null
"limitOn": Tag, zu dem dieses Höchstalter gerechnet wird, wenn die Frage einen nennt
"checkedOn": Tag, an dem der Auftraggeber die Eignung prüft
"awardOn": Tag des Zuschlags
"covers": sagt der Nachweis selbst etwas über den Stand am Tag des Ereignisses aus? "yes", "no" oder "unknown", wenn die Frage dazu nichts sagt
"newest": ist es die zuletzt ausgestellte Bescheinigung? "yes", "no" oder "unknown"
"accurate": trifft der Inhalt am Tag des Ereignisses noch zu? "yes", "no" oder "unknown"
"certificates": wie viele Nachweise werden vorgelegt oder eingeholt? Als Zahl. Zwei Nachweise vom selben Tag sind 2
"asked": true, wenn die Frage wissen will, ob dieser Nachweis verwendbar, gültig, zu alt oder zu spät ausgestellt ist, sonst false

Frage: {question}"""
EXPLAIN = """

Über deiner Antwort steht bereits dieser geprüfte Satz, er wird automatisch eingefügt:
{sentence}
Schreibe nur die Erklärung dazu, in höchstens fünf Sätzen: Welche Bestimmung ist maßgeblich und warum führt sie zu diesem Ergebnis?
Wiederhole den Satz nicht, schreibe kein eigenes Ergebnis und beginne nicht mit Ja oder Nein. Rechne keine Fristen oder Tage neu aus.
Ist das Ergebnis offen, erkläre nur, was das Gesetz offenlässt, und entscheide dich für keine Lesart.
Nur wenn ausdrücklich noch eine zweite Frage gestellt ist, etwa nach einer Frist oder einem anderen Mangel, beantworte sie danach in einem eigenen Absatz. Sonst schreibe nichts weiter."""


def asked(question: str) -> bool:
    """Is it worth reading the facts? At least two days, a certificate the program knows, and a word for its age or use."""
    found = dates_in(question)
    return bool(os.environ.get("QMD_LEAN") and found and len(found[1]) > 1 and not re.search(OTHER_LAW, question, re.I) and re.search(ABOUT_AGE, question, re.I)
                and any(re.search(k["words"], question, re.I) for k in KINDS.values()))


def read(question: str) -> dict | None:
    """The facts as the model reads them, None if the question is about something else."""
    facts = chat_json(READ.format(question=question, kinds="\n".join(f"- {k}: {v['text']}" for k, v in KINDS.items()),
                                  procedures="\n".join(f"- {k}: {v['text']} ({v['event']})" for k, v in PROCEDURES.items())))
    if facts.get("asked") is not True or facts.get("certificates") != 1 or facts.get("kind") not in KINDS or facts.get("procedure") not in PROCEDURES:
        return None
    states = {k: facts.get(k) if facts.get(k) in ("yes", "no") else "unknown" for k in STATES}
    return {k: facts.get(k) for k in ("kind", "procedure", "initiatedOn", "eventOn", "laterOn", "issued", "limitMonths", "limitOn", "checkedOn", "awardOn")} | states


def as_day(value: object) -> datetime.date | None:
    """ValueError for anything that is not a day."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"no day: {value!r}")
    return datetime.date.fromisoformat(value)


def fits(question: str, facts: dict) -> dict | None:
    """The facts if the question really says so: every day, the kind of certificate and the highest age. None if one was misread or a day was left out.

    A start named by month is accepted; a start the question does not name is removed, then both versions of the law are calculated.
    """
    if not (found := dates_in(question)):
        return None
    text, dates = found
    named = {d for d, _, _ in dates}
    months = {datetime.date(int(m[2]), MONTHS[m[1].lower()], 1) for m in re.finditer(rf"\b({NAMES})\s+(20\d\d)\b", text, re.I)} - named
    try:
        days = {k: as_day(facts[k]) for k in ("initiatedOn", "eventOn", "issued", *DAYS)}
    except ValueError:
        return None
    if days["initiatedOn"] not in named | months:
        days["initiatedOn"] = None
    if not days["eventOn"] or not days["issued"] or named != set(days.values()) - {None} - months:
        return None
    likely = {k for k, v in KINDS.items() if re.search(v["words"], question, re.I)}
    if facts["kind"] not in likely or "wageRecord" in likely and facts["kind"] not in ("wageRecord", "penaltyRecord"):
        return None  # "Auskunft … nach § 35 LSD-BG zur Befugnis" is no proof of the Befugnis by the bidder
    spans = [m for m in re.finditer(rf"\b{SPAN.format('x')}", text, re.I) if number(m["xn"])]
    allowed = {number(m["xn"]) * (12 if m["xu"].lower().startswith("jahr") else 1) for m in spans if m["xu"].lower().startswith(("monat", "jahr"))}
    if any(m["strict"] for m in LIMIT.finditer(text)) or len(spans) > 1 or allowed != {facts["limitMonths"]} - {None} or len(allowed) != len(spans):
        return None  # the program counts whole months and takes "nicht älter als"
    states = {k: facts[k] if re.search(words, question, re.I) else "unknown" for k, words in SAYS_SO.items()}
    if states["covers"] == "unknown" and re.search(ABOUT_THE_DAY, question, re.I):
        return None
    return facts | states | {k: d and d.isoformat() for k, d in days.items()}


def variants(facts: dict) -> list[dict]:
    """Without the start of the procedure, one case for each version of the law it can fall under."""
    if facts["initiatedOn"]:
        return [facts]
    event = datetime.date.fromisoformat(facts["eventOn"])
    days = [event] if event < CHANGED else [CHANGED - datetime.timedelta(days=1), event]
    return [facts | {"initiatedOn": d.isoformat()} for d in days]


def run(cases: list[dict]) -> list[dict]:
    """The program's results. OSError if it does not answer; it ends with 2 if it rejects a case."""
    try:
        done = subprocess.run([*shlex.split(os.environ["QMD_LEAN"]), "--nachweispruefung", "-"], input=json.dumps(cases), capture_output=True, text=True, timeout=SECONDS, check=False)
        results = json.loads(done.stdout)["results"]
    except (subprocess.TimeoutExpired, ValueError, KeyError, TypeError) as e:
        raise OSError(f"no result from Lean ({type(e).__name__})") from e
    if len(results) != len(cases):
        raise OSError("incomplete result from Lean")
    return results


def premises(question: str, facts: dict) -> str:
    """The facts in words, so that a misread one is noticed."""
    by_month = facts["initiatedOn"] not in {d.isoformat() for d, _, _ in dates_in(question)[1]}  # the question names no day for the start
    assumed = facts["procedure"] == "open" and not re.search(r"\boffene\w* verfahren", question, re.I)
    day = lambda k: german(datetime.date.fromisoformat(facts[k]))  # noqa: E731
    procedure = PROCEDURES[facts["procedure"]]
    started = "Tag der Einleitung nicht genannt" if not facts["initiatedOn"] else f"eingeleitet {'im ' + day('initiatedOn').split('.', 1)[1].replace('.', '/') if by_month else 'am ' + day('initiatedOn')}"
    parts = [f"{KINDS[facts['kind']]['text']}, ausgestellt am {day('issued')}",
             f"{procedure['text']}{' (angenommen, in der Frage nicht genannt)' * assumed}, {started}",
             f"{procedure['event']} am {day('eventOn')}", *(f"{text} {day(k)}" for k, text in DAYS.items() if facts[k]),
             f"Höchstalter laut Ausschreibung {facts['limitMonths']} Monat{'e' * (facts['limitMonths'] != 1)}" if facts["limitMonths"] else "kein Höchstalter der Ausschreibung genannt",
             *(texts[facts[k] == "no"] for k, texts in STATES.items() if facts[k] != "unknown")]
    return "; ".join(parts)


def find(question: str) -> dict | None:
    """{"sentence", "text", "citations", "facts"}: `text` stands above the answer. None if Lean does not decide this question, OSError if it is away."""
    if not asked(question):
        return None
    try:
        facts = read(question)
    except (OSError, ValueError):  # no model: the answer itself will say so
        return None
    if not facts or not (facts := fits(question, facts)):
        return None
    results = run(variants(facts))
    if not all(r.get("ok") for r in results) or len({r["sentence"] for r in results}) > 1:
        return None
    first = results[0]
    if first["case"]["finding"]["status"] != "certain" and (not first["alternatives"] or any(c["question"] in STATES for a in first["alternatives"] for c in a["conditions"])):
        return None  # open because the question leaves out a fact, not because the law does; the sentence would list every combination
    citations = list(dict.fromkeys(c for r in results for c in r["citations"]))
    warnings = list(dict.fromkeys(w for r in results for w in r["warnings"]))
    text = (f"**{first['sentence']}**\n\nFundstellen: {', '.join(citations)}\n\nAusgegangen wird von: {premises(question, facts)}. Stimmt etwas davon nicht, gilt das Ergebnis nicht.\n\n"
            + " ".join(["**Hinweis:** Berechnet mit lean4austrianlaw. Die Regeln dahinter sind nicht juristisch geprüft.", *warnings]) + "\n\n")
    return {"sentence": first["sentence"], "text": text, "citations": citations, "facts": facts}


def sections(proven: dict | None) -> list[str]:
    """The sections the result rests on, for the documents of the answer. § 376 only says which version of the law applies."""
    names = [re.match(r"§ \d+\w*", c)[0] for c in proven["citations"]] if proven else []
    return [n for n in dict.fromkeys(names) if n != "§ 376"]


def instruction(proven: dict | None) -> str:
    """Closing part of the prompt: only explain what is already decided."""
    return EXPLAIN.format(sentence=proven["sentence"]) if proven else ""
