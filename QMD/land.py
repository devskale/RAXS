"""State law on procurement review. The BVergG covers it for contracting authorities of the federation only (§ 327).

Which state is meant is decided by rule from the names in the question. If a city or municipality is meant but no state is named,
the best matching section of every state law is returned, so that the answer can compare them.
"""
from __future__ import annotations

import functools
import json
import re
from pathlib import Path

from qmd_client import search
from timespans import DECLARATION
from words import CONFIG, STATES, either

LAND = Path(__file__).resolve().parents[1] / "corpus" / "land"
ACTS = json.loads((CONFIG / "acts.json").read_text(encoding="utf-8"))["acts"]
REVIEW, LOCAL, FEDERAL = either("review_topic"), either("local_authorities", whole=True), either("federal_authorities", whole=True)


def states_in(question: str) -> list[str]:
    text = question
    found = []
    for state, entry in STATES.items():  # "Wiener Neustadt" is not in Vienna, so Niederösterreich goes first and is cut out
        text, n = re.subn(r"\b(?:" + "|".join(entry["places"]) + ")", " ", text, flags=re.I)
        if n:
            found.append(state)
    return found


def is_federal(question: str) -> bool:
    return bool(re.search(FEDERAL, question, re.I)) and not re.search(LOCAL, question, re.I)


def wanted(question: str, review: bool = False) -> list[str]:
    """States whose review law the question needs; all nine if the state is open, none for authorities of the federation (even "in Wien").

    `review`: the planning step says that the question is about a review, whatever words it uses.
    """
    after_award = re.search("feststell", question, re.I) and re.search(r"zuschlag|vergeben|widerruf", question, re.I)
    if not (review or after_award or re.search(REVIEW, question, re.I)) or not (LAND / "manifest.json").exists():
        return []
    if is_federal(question):
        return []
    local = re.search(LOCAL, question, re.I)
    return states_in(question) or (list(STATES) if local else [])


@functools.cache
def manifest() -> dict:
    return json.loads((LAND / "manifest.json").read_text(encoding="utf-8"))


@functools.cache
def sections() -> dict[str, dict]:
    """Every section of state law by its full name, e.g. "WVRG 2020 § 19"."""
    return {f"{d['short']} {d['section']}": d for d in manifest()["documents"]} if (LAND / "manifest.json").exists() else {}


def text_of(name: str) -> str:
    return (LAND / sections()[name]["file"]).read_text(encoding="utf-8").split("\n", 1)[1].strip()


def names(hits: list[dict]) -> list[str | None]:
    """Full name of every provision that is not of the BVergG 2018, None for the other documents: state law and the two laws of acts.py."""
    return [f"{h['law']} {h['section']}" if h.get("law") else None for h in hits]


def find_state_citations(text: str, supplied: list[str], order: list[str | None] = ()) -> tuple[list[dict], str]:
    """Citations of state law and of the two laws of acts.py if they are supplied, and the text with them blanked out so that they are not taken for the BVergG.

    `supplied`: full names of the state sections given to the model. `order`: the same by source number, None for other sources.
    A § belongs to state law if its short name follows ("§ 19 Abs. 1 WVRG 2020") or precedes it, if the source number does ("[2] § 19"),
    or if only one supplied state section has this number and the text names no other law.
    """
    import acts  # after ask.py and claims.py, which import this module

    act = next((a["short"] for a in ACTS.values() if any(s.startswith(f"{a['short']} ") for s in supplied)), None)  # then a bare § means this law
    shorts = sorted({d["short"] for d in manifest()["documents"]} | {act} - {None}, key=len, reverse=True) if sections() else [act] if act else []
    if not shorts:
        return [], text
    law = "|".join(re.escape(s).replace(r"\ ", r"\s+") + (r"(?:\s+20\d\d)?" if not re.search(r"20\d\d$", s) else "") for s in shorts)
    loose = {re.sub(r"\W|20\d\d", "", s).lower(): s for s in shorts}
    short = "|".join(re.escape(re.sub(r" 20\d\d$", "", s)).replace(r"\ ", r"\s+") for s in shorts)
    pattern = re.compile(rf"(?:(?P<before>{law}|{short})(?:\s*\([^)]*\))?[,:]?\s*|\[(?P<n>\d+)\][,:]?\s*)?§\s*(?P<sec>\d+[a-z]?)\b"
                         rf"(?:\s*Abs\.?\s*(?P<abs>\d+[a-z]?))?(?:\s*(?:und|bis|,)\s*(?:Abs\.\s*)?\d+[a-z]?\b(?!\s*\.))*(?:\s*(?:Z|lit\.)\s*\w+\)?)*"
                         rf"(?:\s*(?:des|der|\()?\s*(?P<after>{law}|{short}))?")
    found, out, pos = {}, [], 0
    for m in pattern.finditer(text):
        named = m["after"] or m["before"]
        section, name = f"§ {m['sec']}", None
        if named:
            name = f"{loose[re.sub(r'[^A-Za-zÄÖÜäöüß]', '', named).lower()]} {section}"
        elif not re.match(r"\s*(?:BVergG|AVG|VwGVG|B-VG)", text[m.end():]):
            by_number = order[int(m["n"]) - 1] if m["n"] and 0 < int(m["n"]) <= len(order) else None
            same = [s for s in supplied if s.endswith(f" {section}")]
            if by_number and by_number.endswith(f" {section}"):
                name = by_number
            elif not m["n"] and len(same) == 1:
                name = same[0]
            elif act and f"{act} {section}" in acts.sections() and (not m["n"] or by_number and by_number.startswith(f"{act} ")):
                name = f"{act} {section}"
        if not name:
            continue
        start = m.start() if m["before"] else text.index("§", m.start())
        label = text[start:m.end()]
        found.setdefault((name, m["abs"], label), {"text": label, "section": name, "absatz": m["abs"], "ziffer": None})
        out.append(text[pos:start] + " " * len(label))
        pos = m.end()
    return list(found.values()), "".join(out) + text[pos:]


def prompt_note(states: list[str]) -> str:
    """How the answer must treat the state laws among the documents."""
    if not states:
        return ""
    laws = "\n".join(f"- {s}: " + ", ".join(law["short"] for law in STATES[s]["laws"]) for s in states)
    open_state = """Das Bundesland ist nicht genannt. Sage das. Nenne, was nach den vorliegenden Landesgesetzen überall gleich ist, und danach nur die Unterschiede,
jeweils mit Land. Fehlt ein Land in den Dokumenten, sage auch das. Frage am Ende nach dem Bundesland.
""" if len(states) == len(STATES) else ""
    return f"""
Landesrecht: Für die Nachprüfung bei Ländern, Städten, Gemeinden und ihren Unternehmen gelten diese Landesgesetze, nicht der 4. Teil des BVergG 2018:
{laws}
Entnimm Fristen, Gebühren, Zuständigkeit und Ablauf der Nachprüfung nur dem Gesetz des betroffenen Landes. Was dort nicht steht, übernimm nicht aus einem anderen.
Sagt die Frage, seit wann jemand von einer Entscheidung weiß, suche den Fristbeginn bei Kenntnis und rechne aus, ob die Frist abgelaufen ist.
Schreibe das Gesetz immer direkt hinter den Paragrafen, zum Beispiel: § 5 Abs. 1 {STATES[states[0]]["laws"][0]["short"]}. Welche Entscheidungen und Pflichten im
Vergabeverfahren selbst gelten, steht weiter im BVergG 2018.
{open_state}"""


def collection(state: str) -> str:
    return "land_" + state.lower().replace("ä", "ae").replace("ö", "oe")


def documents(question: str, states: list[str], per_state: int = 4) -> list[dict]:
    """Best sections per state, in the shape of ask.retrieve plus `state`, `law`, `section`, `ris_url`."""
    if not states:
        return []
    per_state = per_state if len(states) == 1 else 2
    entries = {(collection(d["state"]), re.sub(r"[^a-z0-9]", "", d["file"].rsplit("/", 1)[-1].lower())): d for d in manifest()["documents"]}
    chosen: dict[str, list[dict]] = {s: [] for s in states}
    if re.search(r"gebühr|\bkoste|teu(?:er|re)|günstig|billig|\bzahl", question, re.I):  # the table of fees always comes along
        for d in manifest()["documents"]:  # and for one or two states also its reductions and surcharges
            if d["state"] in states and d["kind"] == "fees" and (len(states) <= 2 and re.search("gebühr", d["title"], re.I)
                                                                 or "Direktvergaben: " in text_of(f"{d['short']} {d['section']}")):
                chosen[d["state"]].append(d)
    # a missed deadline decides every review, so its section never depends on the search
    if len(states) <= 2 or re.search(r"\b(?:frist\w*|wann|lange|noch|tage?n?|wochen?|monate?n?|rechtzeitig|spät\w*)\b", question, re.I):
        for d in manifest()["documents"]:
            if d["state"] in states and re.match(r"Fristen (?:für|bei) (?:Nachprüfung|Nichtigerklärung)", d["title"]):
                chosen[d["state"]].append(d)
    if re.search("feststell", question, re.I):  # the same for an application after the award
        for d in manifest()["documents"]:
            if d["state"] in states and d not in chosen[d["state"]] and DECLARATION.search(text_of(f"{d['short']} {d['section']}")):
                chosen[d["state"]].append(d)
    for hit in search(question, [collection(s) for s in states], "vec", n=40 * len(states), index="land"):
        m = re.match(r"qmd://(land_\w+)/(.+)", hit["file"])
        entry = entries.get((m[1], re.sub(r"[^a-z0-9]", "", m[2].rsplit("/", 1)[-1].lower()))) if m else None
        if entry and entry not in chosen[entry["state"]] and len(chosen[entry["state"]]) < per_state:
            chosen[entry["state"]].append(entry)
    return [{"file": f"{d['short']} {d['section']} {d['title']}".strip(), "sectors": False, "classic": False, "state": d["state"], "law": d["short"],
             "section": d["section"], "title": d["title"], "as_of": d["as_of"], "ris_url": d["ris_url"],
             "body": text_of(f"{d['short']} {d['section']}")} for s in states for d in chosen[s]]
