"""The two other federal procurement laws: BVergGKonz 2018 (concessions) and BVergGVS 2012 (defence and security).

They use the same words as the BVergG 2018 with other amounts, deadlines and procedures. So a question belongs to one law: if it is one of these two,
its provisions come from their own index (setup_acts.sh), and neither the rules nor the amounts of the BVergG 2018 are applied.
"""
from __future__ import annotations

import datetime
import functools
import json
import re
from pathlib import Path

from amounts import UnreadableLaw, current
from period import period
from qmd_client import search
from rules import TOPIC, amounts_in, day_of, decide, euro, one_kind
from words import CONFIG

CORPUS = Path(__file__).resolve().parents[1] / "corpus"
ACTS = json.loads((CONFIG / "acts.json").read_text(encoding="utf-8"))["acts"]
LONG = 9000  # characters: definitions and annexes beyond this are supplied as the passages that matched
AT_MOST = 7
WHICH = """Hier ist eine Frage zum österreichischen Vergaberecht. Beantworte sie NICHT, ordne sie nur ein.

<frage>
{question}
</frage>

Welches Gesetz regelt den geschilderten Vorgang? Es zählt der Vorgang selbst, nicht welches Gesetz die Frage nennt."""
ORDINARY = ("Bundesvergabegesetz 2018: gewöhnlicher Auftrag, den der Auftraggeber bezahlt, auch für den Betrieb eines Bades oder Parkhauses, wenn die Einnahmen der Nutzer dem Auftraggeber bleiben, auch vom Bundesheer oder von der Polizei, wenn die Leistung nicht militärisch und nicht geheim ist "
            "(Büromöbel, Reinigung, Lebensmittel), oder Miete, Pacht und Kauf von Gebäuden ohne Auftrag zum Betrieb, oder aus der Frage nicht erkennbar")


@functools.cache
def sections() -> dict[str, dict]:
    """Every section of both laws by its full name, e.g. "BVergGKonz 2018 § 22"; empty if they are not imported."""
    result = {}
    for key, act in ACTS.items():
        file = CORPUS / act["folder"] / "manifest.json"
        for d in json.loads(file.read_text(encoding="utf-8"))["documents"] if file.exists() else []:
            head, body = (CORPUS / act["folder"] / d["file"]).read_text(encoding="utf-8").split("\n---\n", 1)
            meta = dict(re.findall(r'^(\w+): "(.*)"$', head, re.M))
            result[f"{act['short']} {d['section']}"] = {
                "act": key, "law": act["short"], "section": d["section"], "title": d["title"], "breadcrumb": meta["breadcrumb"], "effective_from": meta["effective_from"],
                "as_of": meta["as_of"], "ris_url": meta["ris_url"], "raw": re.sub(r"\A\s*# .*\n+(?:> .*\n+)?", "", body).strip()}
    return result


@functools.cache
def versions(key: str) -> dict[str, list[dict]]:
    return json.loads((CORPUS / ACTS[key]["folder"] / "versions.json").read_text(encoding="utf-8"))


@functools.cache
def parts(key: str) -> dict[str, dict]:
    """Section and wording of every search document, by its two leading numbers ("0022_03")."""
    folder = CORPUS / f"{ACTS[key]['folder']}_abs"
    return {"_".join(d["file"].split("_")[:2]): {"section": d["section"], "file": folder / d["file"]} for d in json.loads((folder / "manifest.json").read_text(encoding="utf-8"))["documents"]}


def former(name: str, day: datetime.date | None) -> dict | None:
    """The former wording that applied on this day, None if today's did."""
    entry = sections()[name]
    return next((v for v in versions(entry["act"]).get(entry["section"], []) if v["from"] <= day.isoformat() <= v["to"]), None) if day else None


def text_of(name: str, day: datetime.date | None = None) -> str:
    """The wording on this day with the amounts in force then."""
    old = former(name, day)
    return current(old["text"] if old else sections()[name]["raw"], day)


def which(question: str, picked: dict | list = ()) -> str | None:
    """Key of the law the question belongs to, None for the BVergG 2018 and if unsure. `picked`: circumstances special.py found."""
    from quick import choose_both  # quick.py imports ask.py, which imports this module

    if not sections():
        return None
    if len(named := [k for k, a in ACTS.items() if re.search(a["name"], question, re.I)]) == 1 and not re.search(r"BVergG(?: 2018)?\b|Bundesvergabegesetz(?: 2018)?(?! Konz| Vert)\b", question):
        return named[0]
    if len(sure := [k for k, a in ACTS.items() if a.get("terms") and re.search(a["terms"], question, re.I)]) == 1:
        return sure[0]
    if not any(a["special"] in picked or re.search(a["words"], question, re.I) for a in ACTS.values()):
        return None
    votes = [0.0] * (len(ACTS) + 1)
    try:
        for more in range(3):  # the small model wavers on some questions: if its two choices differ, the majority of three rounds counts
            best, sure = choose_both(WHICH.format(question=question), [ORDINARY, *(a["when"] for a in ACTS.values())])
            if not more and sure == 1:
                return list(ACTS)[best - 1] if best else None
            votes[best] += sure if sure == 1 else 0
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return None
    best = max(range(len(votes)), key=votes.__getitem__)
    return list(ACTS)[best - 1] if best and votes[best] > sum(votes) / 2 else None


def mentioned(question: str) -> list[str]:
    """Keys of the laws a word of the question points to, without a language model."""
    return [k for k, a in ACTS.items() if sections() and re.search(f"{a['name']}|{a['words']}", question, re.I)]


def hit(name: str, day: datetime.date, pieces: list[str] = ()) -> dict:
    d = sections()[name]
    text = text_of(name, day)
    if len(text) > LONG and pieces and not former(name, day):
        text = "Auszug:\n" + "\n…\n".join(current(p, day) for p in pieces)
    return {"file": f"{name} {d['title']}".strip(), "sectors": False, "classic": False, **{k: d[k] for k in ("act", "law", "section", "title", "as_of", "ris_url")}, "body": text}


def documents(question: str, key: str, queries: list[str] = (), n: int = AT_MOST) -> list[dict]:
    """Best sections of this law in the shape of ask.retrieve plus `act`, `law`, `section`."""
    act, day = ACTS[key], day_of(question)
    found: dict[str, list[str]] = {}

    def add(text: str, most: int) -> None:
        for h in search(text, [f"{act['folder']}_abs"], "vec", n=25, index="acts"):
            part = parts(key)["_".join(h["file"].rsplit("/", 1)[-1].replace("-", "_").split("_")[:2])]
            name = f"{act['short']} {part['section']}"
            if name not in found and most <= 0:
                continue
            most -= name not in found
            piece = part["file"].read_text(encoding="utf-8")
            if len(found.setdefault(name, [])) < 3 and piece not in found[name]:
                found[name].append(re.sub(r"\A\s*# .*\n+(?:> .*\n+)?", "", piece).strip())
    add(question, n)
    for q in queries:
        add(q, 1)
    always = act["always"] + (act["amounts"] if re.search(TOPIC, question, re.I) or amounts_in(question) else [])
    return [hit(n, day, p) for n, p in found.items()] + [hit(n, day) for s in always if (n := f"{act['short']} {s}") not in found]


def limit(name: str, absatz: str, marker: str, day: datetime.date) -> float:
    """The first amount after this wording in the Absatz."""
    text = text_of(name, day)
    rule = re.search(rf"^\({absatz}\) .*$", text, re.M) if absatz else re.search(r".+", text, re.S)
    start = re.search(marker, rule[0]) if rule else None
    values = amounts_in(rule[0][start.end():]) if start else []
    if not values or values[0] < 10_000:
        raise UnreadableLaw(f"{name} Abs. {absatz}: Betrag am {day} nicht lesbar")
    return values[0]


def facts(key: str, question: str = "") -> str:
    """The amounts of this law on the day of the question, read from its wording. Raises UnreadableLaw."""
    day, short = day_of(question), ACTS[key]["short"]
    if key == "konzession":
        lines = [f"- Oberschwellenbereich ab genau {euro(limit(f'{short} § 11', '1', 'mindestens', day))} geschätztem Wert der Konzession (§ 11 Abs. 1), für Bau- und Dienstleistungskonzessionen und jeden Auftraggeber gleich.",
                 "- Der Wert ist der gesamte Umsatz des Konzessionärs über die ganze Laufzeit ohne Umsatzsteuer (§ 12 Abs. 1), nicht nur die Zahlung des oder an den Auftraggeber."]
        if not any("irektvergabe" in d["raw"] for d in sections().values() if d["act"] == key):
            lines.append("- Dieses Gesetz kennt keine Direktvergabe und keinen Betrag, bis zu dem eine Konzession formlos vergeben werden darf. Die Vergabe ist bekannt zu machen (§ 22 Abs. 2), außer in den Fällen des § 22 Abs. 3.")
        if "4. im Unterschwellenbereich im Hinblick auf die spezifischen Merkmale der Konzession kein eindeutiges grenzüberschreitendes Interesse" in text_of(f"{short} § 22", day):
            lines.append("- Unter dem Schwellenwert entfällt die Bekanntmachung auch, wenn kein eindeutiges grenzüberschreitendes Interesse besteht (§ 22 Abs. 3 Z 4). Das ist bei kleinen, örtlichen Konzessionen immer zu prüfen und im Ergebnis zu nennen. "
                         "Auch dann ist grundsätzlich ein Verfahren mit mehreren Unternehmern nötig, mit nur einem insbesondere in den Fällen des § 22 Abs. 3 Z 2 und 3 (§ 22 Abs. 6).")
        lines.append("- Für besondere Dienstleistungskonzessionen nach Anhang IV, zum Beispiel Gesundheits- und Sozialdienste, gilt nicht das volle Verfahren, sondern nur, was § 25 Abs. 1 aufzählt; das Verfahren ist im Übrigen frei gestaltbar (§ 25 Abs. 3).")
        return "\n".join(lines)
    works, goods = "bei Bauaufträgen", "bei Liefer- und Dienstleistungsaufträgen"
    direct = {k: limit(f"{short} § 32", "2", m if re.search(m, text_of(f"{short} § 32", day)) else "geschätzte Auftragswert", day) for k, m in ((works, "Bauaufträgen"), (goods, "Liefer- und Dienstleistungsaufträgen"))}
    announced = {k: limit(f"{short} § 33", "2", m, day) for k, m in ((works, "Bauaufträgen"), (goods, "Liefer- und Dienstleistungsaufträgen"))}
    threshold = {works: limit(f"{short} § 10", "1", "Bauaufträgen mindestens", day), goods: limit(f"{short} § 10", "1", "Dienstleistungsaufträgen mindestens", day)}
    other = limit(f"{short} § 123", "3", "Auftragswert von", day)
    lines = [f"- {k[0].upper()}{k[1:]}: Direktvergabe unter {euro(direct[k])} (§ 32 Abs. 2), Direktvergabe mit vorheriger Bekanntmachung unter {euro(announced[k])} (§ 33 Abs. 2), "
             f"Oberschwellenbereich ab genau {euro(threshold[k])} (§ 10 Abs. 1)." for k in (works, goods)]
    lines.append(f"- Nur bei nicht prioritären Dienstleistungen (Anhang IV) gilt stattdessen: Direktvergabe bis {euro(other)} (§ 123 Abs. 3).")
    decided = decide(question) if question else []
    values = {r["value"] for r in decided}
    if len(values) == 1 and not any(r["derivation"] for r in decided):
        value, kind = values.pop(), one_kind(decided) or ""
        for k in [works] if "Bau" in kind else [goods] if kind else [works, goods]:
            lines.append(f"- Der Auftrag der Frage, {euro(value)}, {k}: Direktvergabe {'zulässig' if value < direct[k] else 'nicht zulässig'}, mit vorheriger Bekanntmachung "
                         f"{'zulässig' if value < announced[k] else 'nicht zulässig'}, {'Oberschwellenbereich' if value >= threshold[k] else 'Unterschwellenbereich'}.")
    return "\n".join(lines)


def structure(key: str) -> str:
    """What the prompt says about the law instead of the structure of the BVergG 2018."""
    act = ACTS[key]
    return f"""Maßgebliches Gesetz: Der geschilderte Vorgang fällt unter das {act['full']} ({act['short']}), nicht unter das BVergG 2018. {act['scope']}
Beträge, Fristen, Verfahrensarten, Direktvergabe und Ausnahmen des BVergG 2018 gelten hier nicht. Übertrage keine davon, auch nicht als Vergleich oder „sinngemäß“.
Schreibe das Gesetz immer direkt hinter den Paragrafen, also „§ … Abs. … {act['short']}“, und nimm die Nummer des Paragrafen aus der Überschrift des Dokuments. Fragt jemand nach dem BVergG 2018, sage, dass es hier nicht gilt und welches Gesetz stattdessen (§ 9 Abs. 1 BVergG 2018), sonst erwähne es nicht.
Die Einordnung ist geprüft, schreibe keinen Abschnitt darüber. Nur wenn die Frage offenlässt, ob das Gesetz passt, nenne am Ende in einem Satz die Voraussetzung: {act['condition']}"""


def two_verdicts(text: str) -> str | None:
    """"Direktvergabe: Nein." at the top and "Ergebnis: Ja" below: the first word was written before the comparison."""
    plain = re.sub(r"[*#_]", "", text)
    first = re.match(r"\s*(?:Antwort:?\s+)?(?:[\w -]{1,40}:\s*)?(Ja|Nein)\b", plain)
    last = re.findall(r"Ergebnis:?\s*(Ja|Nein)\b", plain)
    if not first or not last or first[1] == last[-1]:
        return None
    return f"Am Anfang steht „{first[1]}“, im Ergebnis „{last[-1]}“. Vergleiche die Werte noch einmal, schreibe zuerst die Regel und den Vergleich und nur ein Ergebnis am Ende."


def review(key: str, by_state: bool) -> str:
    return ACTS[key]["review_state" if by_state else "review_federal"]


def context_note(key: str, question: str) -> str:
    """Amounts and the day, computed by rule, below the documents."""
    day, asked, text = day_of(question), period(question), ""
    try:
        text = f"\n\nBeträge dieses Gesetzes am {day.day}.{day.month}.{day.year}, per Regel aus dem Gesetz gelesen und verbindlich:\n{facts(key, question)}"
    except UnreadableLaw:
        text = "\n\nDie Beträge konnten nicht per Regel gelesen werden. Sage, dass sie im RIS nachzusehen sind."
    if not asked:
        text += "\n\nDie Frage nennt eine Zeit vor dem 21.8.2018. Sage zuerst, dass dafür hier keine geprüfte Fassung vorliegt."
    elif asked != (datetime.date.today(),) * 2:
        text += ("\n\nFür ein Vergabeverfahren gilt die Rechtslage am Tag seiner Einleitung. Die Bestimmungen oben stehen in der damaligen Fassung. Nenne im Ergebnis, für welchen Zeitraum es gilt."
                 + (" Weise darauf hin, dass damals durch Verordnung höhere Beträge gegolten haben können, die hier fehlen." if key == "verteidigung" else ""))
    return text
