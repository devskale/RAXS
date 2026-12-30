"""Do the texts here say anything about a question, and what is missing?

A no is dear: a good question would be turned away. So it takes three steps: no word of procurement law in the question, the model sees another field of law,
and it finds nothing in the texts that the search brings up either. Which law is missing comes from a fixed list (config/missing_law.json), the model invents names.
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable

from gateway import chat_json
from words import CONFIG

AREAS = {a["key"]: a for a in json.loads((CONFIG / "missing_law.json").read_text(encoding="utf-8"))["areas"]}
# With one of these the question is about procurement, whatever the model says
PROCUREMENT = r"vergab|vergeb|vergib|ausschreib|auszuschreib|ausgeschrieben|bieter|auftraggeber|auftragswert|schwelle|nachprüf|bekanntmachung|zuschlag|direkt (?:kauf|beauftrag)|\bangebot|§\s*\d+"
HELD = """Ein Auskunftsdienst hat nur diese Texte: das österreichische Bundesvergabegesetz 2018, die Bundesvergabegesetze für Konzessionen und für Verteidigung und Sicherheit, die Gesetze der Bundesländer über die Nachprüfung von Vergaben und Gerichtsentscheidungen dazu.
Sie regeln, wie die öffentliche Hand und ihre Unternehmen einkaufen, mieten, bauen lassen und beauftragen: was ausgenommen ist, Beträge, Fristen, Verfahren, Nachweise der Firmen, Angebote, Vertragsinhalt, Befangenheit, Rechnungen, Beschwerden, Strafen dazu."""
SORT = HELD + """

Beantworte die Frage nicht, ordne sie nur ein.

<frage>
{question}
</frage>

covered: "ja", wenn diese Texte die Frage beantworten können. "teilweise", wenn sie für einen Teil reichen, für einen anderen Teil aber ein Text aus der Liste unten nötig ist.
"nein", wenn sie ganz zu einem anderen Gebiet gehört. "unklar", wenn du es nicht erkennst. Oft fehlt das Wort „Vergabe“: Wer als Gemeinde etwas kaufen oder als Firma einen öffentlichen Auftrag will, meint das Vergaberecht.
missing: bei "teilweise" und "nein" der Schlüssel des fehlenden Gebiets, höchstens zwei, sonst leer:
{areas}

Antworte als JSON: {{"covered": "ja", "missing": []}}"""
FOUND = """Beantworte die Frage nicht. Prüfe nur, ob einer dieser Texte von dem handelt, wonach gefragt ist. Ein gemeinsames Wort genügt nicht.

<frage>
{question}
</frage>

{texts}

Antworte als JSON: {{"handelt_davon": "ja"}} oder {{"handelt_davon": "nein"}}"""


def excerpt(hit: dict) -> str:
    """The Absätze that matched, best first."""
    parts = {m[1]: m[0] for m in re.finditer(r"^\((\d+\w?)\) .*?(?=^\(\d+\w?\) |\Z)", hit["body"], re.M | re.S)}
    return "\n".join(parts[a][:900] for a in hit.get("absaetze", [])[:2] if a in parts) or hit["body"][:1200]


def sort(question: str) -> tuple[str, list[str]]:
    """("ja", "teilweise", "nein" or "unklar", keys of AREAS that are missing). "unklar" if the model fails."""
    try:
        found = chat_json(SORT.format(question=question, areas="\n".join(f"- {k}: {a['when']}" for k, a in AREAS.items())))
        missing = [k for k in dict.fromkeys(found["missing"]) if k in AREAS][:2]
        return (found["covered"], missing) if found["covered"] in ("ja", "teilweise", "nein") else ("unklar", [])
    except (OSError, ValueError, KeyError, TypeError):
        return "unklar", []


def found_nothing(question: str, hits: list[dict]) -> bool:
    texts = "\n\n".join(f"<text>\n{h['file']}\n{excerpt(h)}\n</text>" for h in hits)
    try:
        return chat_json(FOUND.format(question=question, texts=texts))["handelt_davon"] == "nein"
    except (OSError, ValueError, KeyError, TypeError):
        return False


def check(question: str, search: Callable[[], list[dict]]) -> tuple[str, list[str]]:
    """("ja", []), ("teilweise", names of what is missing) or ("nein", names)."""
    said, missing = sort(question)
    names = [AREAS[k]["name"] for k in missing if AREAS[k]["name"] and k != "anderes_recht"]
    if said == "nein" and not re.search(PROCUREMENT, question, re.I) and found_nothing(question, search()):
        return "nein", names
    # next to an answer only where the question names the field: the model also misses civil law where the Act has the answer
    names = [AREAS[k]["name"] for k in missing if re.search(AREAS[k].get("beside") or "(?!)", question, re.I)]
    return ("teilweise", names) if names else ("ja", [])


def answer(names: list[str]) -> str:
    """The fixed text for a question the texts say nothing about."""
    where = f" Gebraucht wird vermutlich: {'; '.join(names)}." if names else ""
    return ("**Dazu habe ich keinen Text.** Vorhanden sind nur das Bundesvergabegesetz 2018, die Vergabegesetze für Konzessionen und für Verteidigung und Sicherheit, die Nachprüfungsgesetze der Bundesländer und Gerichtsentscheidungen dazu, "
            f"also das Recht des öffentlichen Einkaufs.{where}")


def note(names: list[str]) -> str:
    """Added to an answer that covers only a part."""
    return f"\n\n**Fehlt im Textstamm:** {'; '.join(names)}." if names else ""
