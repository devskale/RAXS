"""Pure amount questions answered at once: rules.py decides, the text is fixed, the language model only classifies the question.

"Darf die Gemeinde Laptops um 90 000 Euro direkt vergeben?" needs no written explanation. Whether a question asks for nothing else is a choice
between given options: one token, whose probability says how sure the model is. If anything is unsure, `quick_answer` returns None and ask.py answers.
"""
from __future__ import annotations

import collections
import datetime
import json
import math
import re
import threading
from concurrent.futures import ThreadPoolExecutor

from amounts import current, section
from ask import law_document, open_chat
from rules import day_of, decide, euro, one_kind
from words import either

SURE = 0.8  # probability needed for every choice
LETTERS = "ABCDEFGHIJKL"
SLOTS = threading.BoundedSemaphore(6)  # requests at the same time; the model server is shared

# result field of rules.py: words that ask for it, how the option shown to the model describes it. The first match counts.
TOPICS = {
    "closed_award": (r"nicht[ -]offen", "ob ein nicht offenes Verfahren ohne vorherige Bekanntmachung zulässig ist"),
    "announced_award": (r"\bmit (?:vorherige\w* )?bekanntmachung", "ob eine Direktvergabe mit vorheriger Bekanntmachung zulässig ist"),
    "above_threshold": (r"schwelle", "ob der Auftrag im Oberschwellenbereich oder im Unterschwellenbereich liegt"),
    "direct_award": (r"\bdirekt|ohne (?:\w+ )?(?:ausschreib|verfahren)|ausschreib|freihändig|einfach", "ob direkt vergeben, direkt gekauft oder ohne Ausschreibung vergeben werden darf")}
OPEN = r"\b(?:welche\w*|wie (?:viele?|lange|hoch|oft)|wann|warum|wieso|wer|was)\b"  # not a question with two possible answers
# exemptions of §§ 9 and 10, other ways to award without a notice (§§ 35 to 37), several purchases, "obwohl", "wenn": the model alone overlooked some
NOT_PLAIN = either("not_plain", whole=True)
ONLY = "Nur, {}"
MORE = ("Etwas anderes oder zusätzlich noch etwas anderes, zum Beispiel wie viele Angebote nötig sind, welche Verfahren es gibt, Fristen, Meldepflichten, Eignung, "
        "Anfechtung oder wie hoch eine Grenze ist")
TOPIC_TASK = ("Was will der Fragesteller wissen? Angaben zu Auftraggeber, Ware, Betrag, Vertragsdauer oder Datum gehören zum Sachverhalt "
              "und sind keine zusätzliche Frage.")
PLAIN = ["Nur gewöhnliche Angaben: Auftraggeber, Ware, Leistung oder Bauvorhaben, Betrag, Umsatzsteuer, Laufzeit oder Tag der Einleitung",
         "Auch ein besonderer Umstand, der die Antwort ändern könnte, zum Beispiel eigene Tochterfirma, Konzession, Grundstück, Anwalt, Militär, Dringlichkeit, "
         "nur ein möglicher Anbieter, günstige Gelegenheit, mehrere Aufträge, Aufteilung, Vertragsänderung, Rahmenvertrag, Interessenkonflikt oder ein privater Auftraggeber"]
PLAIN_TASK = "Welche Angaben zum Sachverhalt enthält die Frage?"
NO_SECTOR = "Keine dieser Tätigkeiten, zum Beispiel allgemeine Verwaltung, oder nicht erkennbar"
ACTIVITIES = ["Betrieb eines Netzes für Strom, Gas, Wärme oder Wasser", "Betrieb von Bahn, U-Bahn, Straßenbahn, Bus oder Seilbahn (nicht Straßenbau)",
              "Flughafen oder Hafen", "Postdienste", "Förderung von Öl, Gas oder Kohle", NO_SECTOR]
ACTIVITY_TASK = "Wofür wird die gekaufte Leistung gebraucht? Es zählt der Zweck dieses Einkaufs, nicht was der Auftraggeber sonst tut."


def choose(prompt: str, options: list[str]) -> list[float]:
    """The probability of every option. One token, about 0.3 s."""
    letters = LETTERS[:len(options)]
    text = prompt + "\n\n" + "\n".join(f"{x}: {o}" for x, o in zip(letters, options)) + "\n\nAntworte nur mit dem Buchstaben."
    with SLOTS, open_chat([{"role": "user", "content": text}], think=False, max_tokens=1, temperature=0, logprobs=True, top_logprobs=20) as resp:
        top = json.load(resp)["choices"][0]["logprobs"]["content"][0]["top_logprobs"]
    found: collections.Counter = collections.Counter()
    for t in top:
        if (letter := t["token"].strip()) and letter in letters:
            found[letter] += math.exp(t["logprob"])
    total = sum(found.values()) or 1
    return [found[x] / total for x in letters]


def choose_both(prompt: str, options: list[str]) -> tuple[int, float]:
    """The best option and its probability, averaged over both orders of the options, because the order alone can change the choice."""
    with ThreadPoolExecutor(2) as pool:
        turned = pool.submit(choose, prompt, options[::-1])
        mean = [(a + b) / 2 for a, b in zip(choose(prompt, options), turned.result()[::-1])]
    best = max(range(len(options)), key=mean.__getitem__)
    return best, mean[best]


def classify(question: str, task: str, options: list[str]) -> tuple[int, float]:
    return choose_both(f"Hier ist eine Frage, die jemand gestellt hat. Beantworte sie NICHT, ordne sie nur ein.\n\n<frage>\n{question}\n</frage>\n\n{task}", options)


def further_condition(result: dict, topic: str, day: datetime.date) -> tuple[str, str]:
    """(sentence, source) of what the law asks for besides the amount, read from the wording of this day. ("", "") if there is nothing."""
    if topic == "closed_award" and result[topic] and "genügend geeignete Unternehmer bekannt" in current(section("§ 43", day), day):
        return "Dem Auftraggeber müssen außerdem genügend geeignete Unternehmer bekannt sein, um einen freien und lauteren Wettbewerb sicherzustellen", "§ 43"
    if topic == "direct_award" and "offers_above" in result and result["value"] > result["offers_above"]:
        return (f"Über {euro(result['offers_above'])} muss sich der Auftraggeber um mindestens drei Angebote oder unverbindliche Preisauskünfte bemühen, "
                "sofern nicht sachliche Gründe entgegenstehen"), result["offers_source"]
    return "", ""


def text_of(result: dict, topic: str, numbers: dict[str, int], by_activity: bool, day: datetime.date) -> str:
    """The fixed answer. `numbers`: source number of every section."""
    def cite(source: str) -> str:
        return f"[{numbers[re.match(r'§ [0-9]+[a-z]?', source)[0]]}] {source}"

    r, up_to = result, "bis" if "Anhang XVI" in result["contract"] else "unter"
    value = euro(r["value"])
    names = {"direct_award": ("Eine Direktvergabe", "direct_limit", "direct_source"),
             "announced_award": ("Eine Direktvergabe mit vorheriger Bekanntmachung", "announced_limit", "announced_source"),
             "closed_award": ("Ein nicht offenes Verfahren ohne vorherige Bekanntmachung", "closed_limit", "closed_source")}

    if topic == "above_threshold":
        head = f"Der Auftrag liegt im {'Oberschwellenbereich' if r[topic] else 'Unterschwellenbereich'}."
        reason = f"Der Schwellenwert beträgt {euro(r['threshold'])}, der Oberschwellenbereich beginnt genau bei diesem Betrag {cite(r['threshold_source'])}."
    else:
        name, limit, source = names[topic]
        head = f"{name} ist {'zulässig' if r[topic] else 'nicht zulässig'}."
        rule = "darf diese Grenze nicht überschreiten" if up_to == "bis" else "muss unter dieser Grenze liegen"
        reason = f"Die Grenze beträgt {euro(r[limit])}, der Auftragswert {rule} {cite(r[source])}."
    lines = [f"**{head}**", f"Auftragswert: {value}" + (f", nämlich {r['derivation']}" if r["derivation"] else "") + f". {reason}"]
    condition, source = further_condition(r, topic, day)
    if condition:
        lines.append(f"{condition} {cite(source)}.")
    given = [f"Eingeordnet als {r['contract']}" + (", Sektorenauftraggeber" if r["sectors"] else "") + (f", {r['condition']}" if r["condition"] else "") + "."]
    if by_activity:
        given.append("Der Zweck des Einkaufs wurde als Sektorentätigkeit erkannt. Trifft das nicht zu, gelten die Grenzen für öffentliche Auftraggeber.")
    elif not r["sectors"]:
        given.append("Für Sektorenauftraggeber gelten eigene Grenzen.")
    given.append("Der Betrag muss der gesamte geschätzte Auftragswert ohne Umsatzsteuer sein. Ausnahmen vom Gesetz, etwa für Grundstücke oder eigene Tochterfirmen, sind nicht geprüft.")
    return "\n\n".join([*lines, " ".join(given)])


def quick_answer(question: str, sectors: bool | None = None) -> dict | None:
    """{"text", "hits", "decision", "assumed"} for a question that asks for one amount decision only, else None.

    `sectors` as in ask.retrieve_case: None lets the purpose of the purchase decide.
    """
    if not any(len(decide(question, s)) == 1 for s in ((None, True) if sectors is None else (sectors,))):
        return None  # most questions end here, without any model call
    field = next((f for f, (words, _) in TOPICS.items() if re.search(words, question, re.I)), None)
    if not field or re.search(OPEN, question, re.I) or re.search(NOT_PLAIN, question, re.I):
        return None
    ask_activity = sectors is None and not re.search("sektor", question, re.I)
    try:
        with ThreadPoolExecutor(3) as pool:
            topic = pool.submit(classify, question, TOPIC_TASK, [ONLY.format(TOPICS[field][1]), MORE])
            plain = pool.submit(classify, question, PLAIN_TASK, PLAIN)
            activity = pool.submit(classify, question, ACTIVITY_TASK, ACTIVITIES) if ask_activity else None
            (more, sure), (special, sure_plain) = topic.result(), plain.result()
            kind, sure_kind = activity.result() if activity else (None, 1.0)
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return None
    if more or special or min(sure, sure_plain) < SURE:
        return None
    if sure_kind < SURE and len({r.get(field) for s in (False, True) for r in decide(question, s)}) != 1:
        return None  # unsure about the activity, and it would change the result
    by_activity = kind is not None and ACTIVITIES[kind] != NO_SECTOR and sure_kind >= SURE
    decided = decide(question, True if by_activity else sectors)
    if len(decided) != 1 or not one_kind(decided) or field not in decided[0]:
        return None
    result = decided[0]
    if field == "direct_award" and not result[field]:
        return None  # an exemption or another procedure may still allow the purchase, which needs an explanation; it never turns a yes into a no
    cited = [result["derivation"], result["threshold_source"] if field == "above_threshold" else result["direct_source"] if field == "direct_award" else "",
             result["announced_source"] if field == "announced_award" else "", result.get("closed_source", "") if field == "closed_award" else ""]
    sections = list(dict.fromkeys(re.findall(r"§ \d+[a-z]?", " ".join(cited[1:] + cited[:1]))))
    return {"text": text_of(result, field, {s: i for i, s in enumerate(sections, 1)}, by_activity, day_of(question)), "hits": [law_document(s) for s in sections],
            "decision": decided, "assumed": "sectors" if by_activity else ""}
