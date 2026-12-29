"""Exemptions from the law and other ways to award without a notice, checked before any amount.

"Miete von Büroräumen, 5 000 Euro im Monat" is no question of limits: § 9 exempts it. The search often misses that, because everyday words share
nothing with the long list in § 9. The model assigns the question to a fixed catalogue (config/special_cases.json), the wording comes from the law.
"""
from __future__ import annotations

import collections
import datetime
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor

from amounts import current, documents, section
from words import CONFIG

CASES = {c["key"]: c for c in json.loads((CONFIG / "special_cases.json").read_text(encoding="utf-8"))["cases"]}
KINDS = {"bau": "works", "ware": "supplies", "dienstleistung": "services"}
AT_MOST = 3
PROMPT = """Ordne eine Frage zum österreichischen Vergaberecht ein. Beantworte sie nicht.

Welche dieser Umstände kommen in der Frage vor? Wähle nur, was sie ausdrücklich beschreibt, höchstens drei. Oft trifft keiner zu.
{cases}

Auftragsart: "bau", "ware", "dienstleistung" oder "unklar".

Frage: {question}

Antworte als JSON: {{"umstaende": ["Schlüssel aus der Liste"], "auftragsart": "..."}}"""


def pick(question: str, keys: list[str]) -> tuple[list[str], str | None] | None:
    """The model's choice from the catalogue shown in this order, None if it fails twice."""
    from ask import open_chat  # ask.py imports this module

    prompt = PROMPT.format(question=question, cases="\n".join(f"{k}: {CASES[k]['when']}" for k in keys))
    for _ in range(2):
        try:
            with open_chat([{"role": "user", "content": prompt}], think=False, temperature=0, max_tokens=100, response_format={"type": "json_object"}) as resp:
                found = json.loads(json.load(resp)["choices"][0]["message"]["content"])
            return [k for k in dict.fromkeys(found["umstaende"]) if k in CASES], KINDS.get(found.get("auftragsart"))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return None


def find(question: str) -> tuple[dict[str, bool], str | None]:
    """({key of the catalogue: chosen in both orders}, kind of contract or None). The order of the catalogue alone changes some choices.

    Without the model only what the patterns (`words`) find.
    """
    known = dict.fromkeys((k for k, c in CASES.items() if c.get("words") and re.search(c["words"], question, re.I)), True)
    if not os.environ.get("QMD_OPENAI_BASE_URL"):
        return known, None
    with ThreadPoolExecutor(2) as pool:
        picks = [p for p in pool.map(lambda keys: pick(question, keys), (list(CASES), list(CASES)[::-1])) if p]
    votes = collections.Counter(k for keys, _ in picks for k in keys)
    found = known | {k: n == len(picks) for k, n in votes.most_common() if k not in known}
    kinds = {kind for _, kind in picks}
    return dict(list(found.items())[:AT_MOST]), kinds.pop() if len(kinds) == 1 else None


def needed(question: str, found: dict[str, bool], decided: list[dict]) -> dict[str, bool]:
    """Without the procedures that need no notice if the value allows a direct award anyway: they only distract then."""
    if not decided or not all(r["direct_award"] for r in decided) or re.search("verhandlungsverfahren", question, re.I):
        return found
    return {k: sure for k, sure in found.items() if CASES[k]["effect"] != "procedure"}


def excerpt(name: str, absatz: str, start: str, day: datetime.date) -> tuple[str, str]:
    """("§ 9 Abs. 1 Z 10", its wording on this day). `start`: first words of the numbered item, "" for the whole Absatz. ("", "") if it is not there."""
    text = current(section(name, day), day)
    if not absatz:
        return name, re.sub(r"\A\s*(?:# .*\n+)?(?:> .*\n+)?", "", text).strip()
    if not (rule := re.search(rf"^\({absatz}\) .*$", text, re.M)):
        return "", ""
    if not start:
        return f"{name} Abs. {absatz}", rule[0]
    if not (item := re.search(rf"\s(\d+)([a-z]?)\. {re.escape(start)}", rule[0])):
        return "", ""
    rest = rule[0][item.start() + 1:]
    end = re.search(rf"\s(?:{int(item[1]) + 1}|{item[1]}[a-z])\. ", rest[4:])
    intro = re.split(r"\s1\. ", rule[0])[0]
    return f"{name} Abs. {absatz} Z {item[1]}{item[2]}", f"{intro} … {rest[:end.start() + 4] if end else rest}"


def documents_for(keys: dict[str, bool], kind: str | None, sectors: bool, day: datetime.date) -> list[dict]:
    """One document per section with the wording of the provisions to check; `special` holds what the prompt says about them."""
    titles = {d["section"]: f"{d['section']} {d['title']}".strip() for d in documents()}
    docs: dict[str, dict] = {}
    for key, sure in keys.items():
        for name, absatz, start, *only in CASES[key]["sectors" if sectors else "public"]:
            if only and kind and only[0] != kind:
                continue
            source, text = excerpt(name, absatz, start, day)
            if not source:
                continue
            doc = docs.setdefault(name, {"file": titles[name], "sectors": sectors, "classic": not sectors, "body": "Auszug" if absatz else "", "special": []})
            if text not in doc["body"]:
                doc["body"] += f"\n{text}" if absatz else text
            doc["special"].append({"key": key, "sure": sure, "source": source, "quote": text if start and len(text) < 1200 else ""})
    return list(docs.values())


APPLIES = ["Ja, der geschilderte Fall fällt unter diese Bestimmung, oder er fällt darunter, wenn übliche weitere Voraussetzungen erfüllt sind, die die Frage nicht nennt",
           "Nein, eine Angabe in der Frage schließt aus, dass diese Bestimmung anwendbar ist"]
FOLLOWS = ["Ja, das Ergebnis der Antwort lässt diesen Weg zu, auch wenn sie dafür Voraussetzungen nennt",
           "Nein, das Ergebnis der Antwort verneint ihn, verlangt trotzdem eine Ausschreibung oder lässt das offen"]
SURE = 0.95  # below it, the choice was wrong for some of the 74 test questions


def judge(question: str, found: list[dict]) -> None:
    """Decides beforehand whether a provision fits (`fits` True or False), for cases that hang on one fact. Written answers got that wrong more often."""
    from quick import choose_both  # quick.py imports ask.py, which imports this module

    for key in {s["key"] for d in found for s in d["special"] if CASES[s["key"]].get("single")}:
        provisions = [s for d in found for s in d["special"] if s["key"] == key]
        text = "\n".join(s["quote"] or next(d["body"] for d in found if s in d["special"])[:3000] for s in provisions)
        try:
            best, sure = choose_both(f"Fall aus dem österreichischen Vergaberecht:\n<frage>\n{question}\n</frage>\n\nBestimmung:\n{text}\n{CASES[key]['hint']}\n\n"
                                     "Ist diese Bestimmung auf den Fall anwendbar?", APPLIES)
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            continue
        if sure >= SURE:
            for s in provisions:
                s["fits"] = best == 0


def unfollowed(question: str, text: str, hits: list[dict]) -> str:
    """The provision that fits by `judge` although the finished answer denies or ignores its effect, "" if there is none."""
    from quick import choose_both

    fitting = [(key, [s for _, s in found]) for key, found in by_case(hits).items() if found[0][1].get("fits")]
    for key, provisions in fitting:
        names = " oder ".join(dict.fromkeys(s["source"] for s in provisions))
        way = "keine Vergabe nach dem BVergG 2018 nötig (Ausnahme vom Gesetz)" if CASES[key]["effect"] == "exempt" else "Verhandlungsverfahren ohne vorherige Bekanntmachung zulässig"
        try:
            best, sure = choose_both(f"<frage>\n{question}\n</frage>\n\n<antwort>\n{text}\n</antwort>\n\nWeg nach {names}: {way}.\nLässt das Ergebnis der Antwort diesen Weg zu?", FOLLOWS)
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            continue
        if best == 1 and sure >= 0.8:
            return f"{names}: Der Sachverhalt fällt darunter. {EFFECTS[CASES[key]['effect']]}"
    return ""


def add(docs: list[dict], found: list[dict]) -> list[dict]:
    """Supplies the excerpts; a section that the search already found in full only gets the remark."""
    for new in found:
        name = " ".join(new["file"].split(" ")[:2])
        old = next((d for d in docs if d["file"].startswith(name + " ") and not d.get("state")), None)
        if old:
            old["special"] = new["special"]
        else:
            docs.append(new)
    return docs


EFFECTS = {
    "exempt": "Trifft das zu, gilt das BVergG 2018 für diesen Auftrag nicht: Es braucht kein Vergabeverfahren danach, und Betragsgrenzen sind ohne Bedeutung.",
    "buyer": "Davon hängt ab, ob das BVergG 2018 für diesen Käufer überhaupt gilt.",
    "procedure": "Trifft das zu, ist das dort genannte Verfahren ohne Bekanntmachung zulässig, auch über der Grenze der Direktvergabe. Es ist keine Direktvergabe, sondern ein eigenes Verfahren. Den Auftrag vorher bekannt zu machen ist dann nicht nötig.",
    "service": "Davon hängt ab, welche Grenzen gelten.",
    "value": "Davon hängt der Auftragswert ab.",
    "rule": ""}


def by_case(hits: list[dict]) -> dict[str, list[tuple[int, dict]]]:
    """Key of the catalogue -> its provisions with their source numbers."""
    found: dict[str, list[tuple[int, dict]]] = {}
    for i, h in enumerate(hits, 1):
        for s in h.get("special") or []:
            found.setdefault(s["key"], []).append((i, s))
    return found


def prompt_note(hits: list[dict]) -> str:
    """What the answer has to check first."""
    if not (cases := by_case(hits)):
        return ""
    lines = []
    for key, provisions in cases.items():
        named = "; ".join(f"[{i}] {s['source']}" + (f": „{s['quote'].rstrip(', ')}“" if s["quote"] else "") for i, s in provisions)
        fits = provisions[0][1].get("fits")
        before = "" if fits is None else ("Vorprüfung: Der Sachverhalt fällt darunter. Das Ergebnis muss dem folgen, offene Voraussetzungen nennst du mit „wenn“." if fits else
                                          "Vorprüfung: Der Sachverhalt fällt nicht darunter.")
        lines.append(" ".join(f"- {CASES[key]['when']}: {named}. {EFFECTS[CASES[key]['effect']]} {CASES[key]['hint']} {before}".split()))
    return ("\n\nPrüfe zuerst diese Bestimmungen am Sachverhalt, noch vor den Beträgen:\n" + "\n".join(lines) + "\n"
            "Erfüllt der Sachverhalt eine davon, richtet sich das Ergebnis danach. Hängt sie von Voraussetzungen ab, die die Frage nicht nennt, nenne diese im Ergebnis mit „wenn“, "
            "statt die Bestimmung zu verneinen. Passt sie nicht auf den Fall, sage in einem Satz warum und wende die übrigen Regeln an. "
            "Fragt jemand, ob er ausschreiben oder ein Verfahren durchführen muss, und die Ausnahme greift, beginnt das Ergebnis mit „Nein“. "
            "Ist eine Direktvergabe zu teuer, aber ein anderes Verfahren ohne Bekanntmachung zulässig, nenne beides.\n")


def overlooked(text: str, hits: list[dict]) -> str:
    """The provisions that a finished answer had to check but does not mention, "" if there are none."""
    plain, missing = text.replace("*", ""), []
    for provisions in by_case(hits).values():
        if not provisions[0][1]["sure"] or provisions[0][1].get("fits") is False:
            continue
        patterns = []
        for _, s in provisions:
            name, _, item = s["source"].partition(" Z ")
            section = re.escape(" ".join(name.split(" ")[:2]))
            patterns.append(rf"{section}\b.{{0,60}}\bZ(?:iffer)?\.? ?{item}\b" if item else rf"{section}\b")
        if not any(re.search(p, plain) for p in patterns):
            missing += [s["source"] + (f": „{s['quote'].rstrip(', ')}“" if s["quote"] else "") for _, s in provisions]
    return "\n".join(missing)
