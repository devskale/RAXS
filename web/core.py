"""One core for website, JSON API and MCP: search, read a section, follow references, answer, check citations.

Search and prompt come unchanged from QMD/ask.py, so everything here is what the benchmarks measure.
"""
from __future__ import annotations

import datetime
import functools
import json
import re
import sys
import textwrap
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "QMD"))

import acts  # noqa: E402
import cases  # noqa: E402
import claims  # noqa: E402
from gateway import Unusable, chat, events  # noqa: E402
import land  # noqa: E402
import notes  # noqa: E402
import readings  # noqa: E402
from amounts import current, resolve_references, thresholds_12  # noqa: E402
from citations import find_citations, key  # noqa: E402
from amounts import former, former_text  # noqa: E402
from rules import as_text, amounts_in, day_of, decide, problem  # noqa: E402
from period import IN_FORCE, period  # noqa: E402
import coverage  # noqa: E402
from quick import quick_answer  # noqa: E402
from ask import CLASSIC, CORPUS, LAW, SECTORS, TRIES, act_of, build_prompt, correction, doubts, remarks, retrieve, retrieve_case  # noqa: E402

RIS = "https://ogd.ris.bka.gv.at/Dokumente/Bundesnormen/{0}/{0}.html"
MAX_STEPS, MAX_DOCS, EXTRA = 5, 12, 4
AUDIENCES = {"auto": None, "public": False, "sectors": True}



@functools.cache
def law() -> dict:
    """Manifest plus the raw text and metadata of every section."""
    manifest = json.loads((CORPUS / LAW / "manifest.json").read_text(encoding="utf-8"))
    sections = {}
    for d in manifest["documents"]:
        head, body = (CORPUS / LAW / d["file"]).read_text(encoding="utf-8").split("\n---\n", 1)
        meta = dict(re.findall(r'^(\w+): "(.*)"$', head, re.M))
        body = re.sub(r"\A\s*# .*\n+(?:> .*\n+)?", "", body).strip()
        sections[d["section"]] = {"section": d["section"], "title": d["title"], "breadcrumb": meta["breadcrumb"], "raw": body,
                                  "in_force_since": meta["effective_from"], "as_of": meta["as_of"], "ris_url": meta["ris_url"]}
    return {"name": manifest["law"], "as_of": manifest["as_of"], "attribution": manifest["attribution"], "sections": sections}


@functools.cache
def state_outline() -> dict:
    """The nine state laws on procurement review with their fee regulations, by state."""
    root = {"name": "Landesgesetze", "children": []}
    for name, d in land.sections().items():
        if not root["children"] or root["children"][-1]["name"] != d["state"]:
            root["children"].append({"name": d["state"], "children": []})
        laws = root["children"][-1]["children"]
        if not laws or laws[-1]["name"] != d["law"]:
            laws.append({"name": d["law"], "children": []})
        laws[-1]["children"].append({"name": d["title"] or "Ohne Titel", "section": name, "label": d["section"], "size": len(land.text_of(name))})
    return root


@functools.cache
def outline(act: str | None = None) -> dict:
    """The law as a tree of parts, chapters and sections; `size` is the length of the text. `act`: one of the two laws of acts.py."""
    root = {"name": acts.ACTS[act]["short"] if act else "BVergG 2018", "children": []}
    for name, entry in ({n: d for n, d in acts.sections().items() if d["act"] == act} if act else law()["sections"]).items():
        node = root
        for part in entry["breadcrumb"].split(" > ")[1:-1] or ["Anhänge"]:
            last = node["children"][-1] if node["children"] else {}
            if last.get("name") != part or "section" in last:
                last = {"name": part, "children": []}
                node["children"].append(last)
            node = last
        node["children"].append({"name": entry["title"], "section": name, "size": len(entry["raw"])} | ({"short": entry["section"]} if act else {}))
    return root


def text_in_force(name: str, day: datetime.date | None = None) -> str:
    text = former_text(name, day) if day else None
    return resolve_references(current(text or law()["sections"][name]["raw"], day), {} if problem() else thresholds_12(day))


class TooOld(ValueError):
    """Asked for a day before the BVergG 2018 was in force."""


def check_day(day: datetime.date | None) -> None:
    if day and day < IN_FORCE:
        raise TooOld(f"Das BVergG 2018 gilt erst seit {IN_FORCE.day}.{IN_FORCE.month}.{IN_FORCE.year}. Frühere Fassungen und das BVergG 2006 fehlen hier.")


def not_that_day(since: str | None, day: datetime.date | None) -> dict:
    """{"wording_note"} if the text shown was not yet in force on this day and no former wording is at hand."""
    if not day or not since or since <= day.isoformat():
        return {}
    return {"wording_note": f"Dieser Wortlaut gilt erst seit {'.'.join(str(int(x)) for x in reversed(since.split('-')))}. Eine Fassung vom {day.day}.{day.month}.{day.year} fehlt hier."}


def audience_of(breadcrumb: str) -> str:
    return "sectors" if SECTORS in breadcrumb else "public" if CLASSIC in breadcrumb else "all"


def paragraphs_of(text: str) -> list[dict]:
    found = [(re.match(r"\((\d+[a-z]?)\) ", part), part) for part in re.split(r"\n\n+", text)]
    return [{"absatz": m[1] if m else None, "text": part[m.end():] if m else part} for m, part in found]


def act_section(name: str, day: datetime.date | None = None) -> dict:
    """One section of the BVergGKonz 2018 or the BVergGVS 2012, as it stood on `day`."""
    d, old = acts.sections()[name], acts.former(name, day)
    return {"section": name, "title": d["title"], "breadcrumb": d["breadcrumb"], "as_of": d["as_of"], "applies_to": acts.ACTS[d["act"]]["short"],
            "in_force_since": old["from"] if old else d["effective_from"], "ris_url": RIS.format(old["doknr"]) if old else d["ris_url"],
            **({"in_force_until": old["to"]} if old else {}), "paragraphs": paragraphs_of(acts.text_of(name, day)), **({} if old else not_that_day(d["effective_from"], day))}


def other_law(name: str, day: datetime.date | None = None) -> dict | None:
    """Section of state law or of one of the two other federal laws by its full name, None if there is none."""
    return act_section(name, day) if name in acts.sections() else state_section(name) if name in land.sections() else None


def state_section(name: str) -> dict:
    d = land.sections()[name]
    paragraphs = []
    for part in re.split(r"\n\n+|\n(?=\(\d+[a-z]?\) )", land.text_of(name)):
        m = re.match(r"\((\d+[a-z]?)\) ", part)
        paragraphs.append({"absatz": m[1] if m else None, "text": part[m.end():] if m else part})
    return {"section": name, "title": d["title"], "breadcrumb": f"{d['state']} > {d['law']} > {d['section']}", "in_force_since": d["effective_from"],
            "as_of": d["as_of"], "ris_url": d["ris_url"], "applies_to": d["state"], "paragraphs": paragraphs}


def case_page(ident: str) -> dict:
    """One court decision in the shape of a section."""
    d = cases.by_id()[ident]
    old = cases.changed_since(d)
    paragraphs = [{"absatz": None, "text": t} for t in re.split(r"\n\n+", cases.text_of(d))]
    paragraphs.append({"absatz": None, "text": "Angewendete Bestimmungen: " + "; ".join(d["norms"])})
    return {"section": cases.label(d), "title": "", "breadcrumb": f"Rechtssatz > {d['organ']} > {d['number']}", "decided": d["date"], "in_force_since": None,
            "as_of": cases.manifest()["as_of"], "ris_url": d["ris_url"], "applies_to": "all", "paragraphs": paragraphs,
            "older_wording": [{"section": s, "in_force_since": cases.in_force_since()[s]} for s in old],
            "also": [f"{a['number']} vom {'.'.join(reversed(a['date'].split('-')))}" for a in d["also"]]}


def reading_page(ident: str) -> dict:
    """One interpretation in the shape of a section, without the Markdown marks."""
    d = readings.by_id()[ident]
    rows = [r for r in readings.text_of(d).split("\n") if r.strip() and not re.match(r"\|[-|]+\|$", r)]
    texts = [re.sub(r"^\s*[-|]\s*|\s*\|$|\*\*", "", r).replace(" | ", " – ") for r in rows]
    return {"section": ident, "title": d["title"], "breadcrumb": f"Auslegung > lean4austrianlaw > {ident}", "in_force_since": None, "as_of": readings.manifest()["as_of"],
            "ris_url": None, "url": d["url"], "reviewed": False, "applies_to": "all", "paragraphs": [{"absatz": None, "text": t} for t in texts]}


def note_page(ident: str) -> dict:
    """One passage of the explanatory notes in the shape of a section."""
    d = notes.by_id()[ident]
    return {"section": notes.label(d), "title": "", "breadcrumb": f"Erläuterungen > {d['bill']} > {d['heading']}", "in_force_since": None, "as_of": notes.manifest()["as_of"],
            "ris_url": d["ris_url"], "applies_to": "all", "paragraphs": [{"absatz": None, "text": t} for t in re.split(r"\n\n+", notes.text_of(d))],
            "explains": {"date": d["date"], "changed": notes.changed_since(d)}}


def section_citations(name: str) -> list[dict]:
    """Citations in the text of a section that can be opened. In state law and in the two other federal laws a bare § means the same law."""
    text = "\n".join(p["text"] for p in get_section(name)["paragraphs"])
    if name in cases.by_id():  # decisions name many laws; only the sections the RIS lists for this one are safe to open
        return [c for c in find_citations(text, every_wording=True) if c["section"] in cases.by_id()[name]["sections"] and c["section"] in law()["sections"]]
    if name in notes.by_id():  # they name many laws and the former numbering; only the sections they explain are safe to open
        return [c for c in find_citations(text, every_wording=True) if c["section"] in notes.by_id()[name]["sections"] and c["section"] in law()["sections"]]
    if name in readings.by_id():  # they name other laws too
        return [c for c in find_citations(text, every_wording=True) if c["section"] in readings.by_id()[name]["sections"]]
    if not other_law(name):
        return [c for c in find_citations(text, every_wording=True) if c["section"] in law()["sections"]]
    text = re.sub(r"§§?[^§;()\n]{0,80}?(?:BVergG|Bundesvergabegesetz)\w*", " ", text)
    own = re.split(r" (?:§|Anl\.) ", name)[0]
    return [c | {"section": full} for c in find_citations(text, every_wording=True) if (full := f"{own} {c['section']}") in land.sections() or full in acts.sections()]


def get_section(name: str, day: datetime.date | None = None) -> dict:
    """Full text of one section, split into Absätze, as it stood on `day` (default: today). State law: "WVRG 2020 § 19", in today's wording only.

    `wording_note` says so if the text was not in force on `day`. Raises KeyError if the section does not exist, TooOld for a day before this law.
    """
    check_day(day)
    if name in land.sections():
        found = state_section(name)
        return found | not_that_day(found["in_force_since"], day)
    if name in acts.sections():
        return act_section(name, day)
    if name in cases.by_id():
        return case_page(name)
    if name in readings.by_id():
        return reading_page(name)
    if name in notes.by_id():
        return note_page(name)
    entry = law()["sections"][key(name)]
    paragraphs = paragraphs_of(text_in_force(entry["section"], day))
    if old := former(entry["section"], day):
        entry = entry | {"in_force_since": old["from"], "in_force_until": old["to"], "ris_url": RIS.format(old["doknr"])}
    return {**{k: v for k, v in entry.items() if k != "raw"}, "applies_to": audience_of(entry["breadcrumb"]), "paragraphs": paragraphs,
            **not_that_day(entry["in_force_since"], day)}


def get_references(name: str) -> dict:
    """Sections this one refers to, and sections that refer to it."""
    if name in cases.by_id():
        return {"section": name, "refers_to": [{"section": s, "title": law()["sections"][s]["title"]} for s in cases.by_id()[name]["sections"] if s in law()["sections"]], "referred_to_by": []}
    if entry := readings.by_id().get(name) or notes.by_id().get(name):
        return {"section": name, "refers_to": [{"section": s, "title": law()["sections"][s]["title"]} for s in entry["sections"] if s in law()["sections"]], "referred_to_by": []}
    if other_law(name):
        out, titles = [s for s in dict.fromkeys(c["section"] for c in section_citations(name)) if s != name], land.sections() | acts.sections()
        return {"section": name, "refers_to": [{"section": s, "title": titles[s]["title"]} for s in out], "referred_to_by": []}
    name = key(name)
    sections = law()["sections"]
    if name not in sections:
        raise KeyError(name)
    return {"section": name, "refers_to": refers_to(name, sections[name]["raw"]),
            "referred_to_by": [{"section": s, "title": sections[s]["title"]} for s in backlinks().get(name, [])]}


@functools.cache
def backlinks() -> dict[str, list[str]]:
    links: dict[str, list[str]] = {}
    for name, entry in law()["sections"].items():
        for target in dict.fromkeys(c["section"] for c in find_citations(entry["raw"])):
            if target != name:
                links.setdefault(target, []).append(name)
    return links


def section_of(hit: dict) -> str | None:
    m = re.match(r"(§ \d+[a-z]?|Anl\. \d+)\b", hit["file"])
    return m[1] if m and m[1] in law()["sections"] else None


def describe(hits: list[dict], day: datetime.date | None = None) -> list[dict]:
    """Sources as fields: section, title, date and RIS link (sample documents only have a name)."""
    result = []
    for i, h in enumerate(hits, 1):
        if h.get("law"):
            result.append({"number": i, "section": f"{h['law']} {h['section']}", "title": h["title"], "applies_to": h.get("state") or h["law"], "as_of": h["as_of"], "ris_url": h["ris_url"]})
            if h.get("act") and (old := acts.former(result[-1]["section"], day)):
                result[-1] |= {"in_force_until": old["to"], "ris_url": RIS.format(old["doknr"])}
            continue
        if h.get("case"):
            result.append({"number": i, "section": h["case"], "label": h["file"], "title": textwrap.shorten(h["body"], 92, placeholder=" …"), "applies_to": "all", "as_of": h["date"],
                           "ris_url": h["ris_url"], "older_wording": h["changed"]})
            continue
        if h.get("reading"):
            result.append({"number": i, "section": h["reading"], "label": f"Auslegung {h['reading']}", "title": h["title"], "applies_to": "all",
                           "as_of": readings.manifest()["as_of"], "ris_url": None, "url": h["url"], "reviewed": False})
            continue
        if h.get("note"):
            result.append({"number": i, "section": h["note"], "label": h["file"], "title": textwrap.shorten(h["body"], 92, placeholder=" …"), "applies_to": "all",
                           "as_of": h["date"], "ris_url": h["ris_url"], "law": False, "changed": h["changed"]})
            continue
        name = section_of(h)
        entry = law()["sections"].get(name, {})
        result.append({"number": i, "section": name, "title": entry.get("title", h["file"]), "applies_to": audience_of(entry.get("breadcrumb", "")),
                       "as_of": entry.get("as_of"), "ris_url": entry.get("ris_url")})
        if old := former(name, day):
            result[-1] |= {"in_force_until": old["to"], "ris_url": RIS.format(old["doknr"])}
    return result


def refers_to(name: str, text: str) -> list[dict]:
    """The other sections of the law that this wording names, in its order."""
    sections = law()["sections"]
    named = dict.fromkeys(c["section"] for c in find_citations(text) if c["section"] in sections and c["section"] != name)
    return [{"section": s, "title": sections[s]["title"]} for s in named]


def search_law(question: str, audience: str = "auto", limit: int = 5, day: datetime.date | None = None) -> dict:
    """Texts are in the wording of `day`; without it of the day the question names, else today's.

    Each section says which Absätze matched, best first, and which sections it refers to. The index holds today's wording: an Absatz
    that did not exist on `day` is left out. `wording_note` marks a text that was not in force on `day`. Raises TooOld for a day before this law.
    """
    check_day(day)
    too_old = day is None and period(question) is None  # the question itself names a time before this law
    day = day or day_of(question)
    hits, assumed = retrieve(question, "vec", limit, AUDIENCES[audience], library=False)
    state_hits = land.documents(question, land.wanted(question))
    case_hits = cases.documents(question, sections=[s for h in hits if (s := section_of(h))])
    act_hits = [h for act in acts.mentioned(question) for h in acts.documents(question, act, n=3)]
    results = describe(hits + act_hits + state_hits + case_hits, day)
    matched = {section_of(h): h["absaetze"] for h in hits}
    for r in results:
        if r["section"] in cases.by_id():
            r["text"] = cases.text_of(cases.by_id()[r["section"]])
        elif r["section"]:
            if r["section"] in acts.sections():
                r["text"] = acts.text_of(r["section"], day)
                continue
            if r["section"] in land.sections():
                r["text"] = land.text_of(r["section"])
                r |= not_that_day(land.sections()[r["section"]]["effective_from"], day)
                continue
            r["text"] = text_in_force(r["section"], day)
            page = get_section(r["section"], day)
            existing = {p["absatz"] for p in page["paragraphs"]}
            r |= {k: page[k] for k in ("wording_note",) if k in page}
            r |= {"absaetze": [a for a in matched.get(r["section"], []) if a in existing], "refers_to": refers_to(r["section"], r["text"])}
    return {"question": question, "on": day.isoformat(), "assumed_public_authority": assumed, "results": results,
            **({"wording_note": "Die Frage nennt eine Zeit vor dem BVergG 2018. Die Texte stehen in der heutigen Fassung, damals galt das BVergG 2006."} if too_old else {})}


def check_item(citation: dict, answer: str, day: datetime.date | None = None) -> tuple[str, str | None]:
    """Does the cited Ziffer exist, and is the amount written next to the citation really in it?"""
    paragraph = next(p["text"] for p in get_section(citation["section"], day)["paragraphs"] if p["absatz"] == citation["absatz"])
    parts = re.split(r"(?:^|(?<=\s))(\d{1,2})\. (?=\D)", paragraph)
    items = dict(zip(parts[1::2], parts[2::2]))
    if not items:
        return "ok", None
    if citation["ziffer"] not in items:
        return "wrong_item", None
    for line in answer.split("\n"):
        if citation["text"] in line and (values := set(amounts_in(line.replace("*", "")))):
            fitting = [z for z, t in items.items() if values & set(amounts_in(t))]
            if len(fitting) == 1 and fitting[0] != citation["ziffer"]:
                return "wrong_item", f"Z {fitting[0]}"
    return "ok", None


def check(text: str, hits: list[dict], context: str = "", day: datetime.date | None = None) -> dict:
    """Does the answer only cite what it was given? Rules only, no language model.

    wrong_source = the source number next to it is another section (`hint`).
    wrong_item = the Ziffer does not exist, or the amount next to it stands in another one (`hint`).
    ok = the section was supplied and has this Absatz; mentioned = only named in the supplied texts (`context`: the prompt without the question); missing = neither.
    """
    states = land.names(hits)
    state_citations, text_left = land.find_state_citations(text, [s for s in states if s], states) if any(states) or any(h.get("case") for h in hits) else ([], text)
    supplied = {s for h in hits if not h.get("law") and (s := section_of(h))}
    named = {c["section"] for t in [context, *(law()["sections"][s]["raw"] for s in supplied)] for c in find_citations(t)}
    citations = []
    for c in state_citations:
        given = c["section"] in states
        absaetze = {p["absatz"] for p in other_law(c["section"], day)["paragraphs"]} if given else set()
        named_there = any(c["section"].endswith(f" {o['section']}") for s in states if s and s.split(" § ")[0] == c["section"].split(" § ")[0] for o in find_citations("\n".join(p["text"] for p in other_law(s, day)["paragraphs"])))
        citations.append({**c, "status": "ok" if given and (not c["absatz"] or c["absatz"] in absaetze) else "mentioned" if not given and named_there else "missing"})
    for c in find_citations(text_left, every_wording=True):
        exists = c["section"] in law()["sections"]
        if c["section"] in supplied:
            absaetze = {p["absatz"] for p in get_section(c["section"], day)["paragraphs"]}
            status = "ok" if not c["absatz"] or c["absatz"] in absaetze else "missing"
            if status == "ok" and c["ziffer"]:
                status, hint = check_item(c, text, day)
                c |= {"hint": hint} if hint else {}
        else:
            status = "mentioned" if exists and c["section"] in named else "missing"
        citations.append({**c, "status": status})
    given_cases = {re.sub(r"\s", "", h["number"]): h for h in reversed(hits) if h.get("case")}
    for number in dict.fromkeys(m[0].rstrip(".") for m in cases.NUMBER.finditer(text)):
        hit = given_cases.get(re.sub(r"\s", "", number))
        named_there = re.sub(r"\s", "", number) in re.sub(r"\s", "", " ".join(h.get("body", "") for h in hits if h.get("case") or h.get("reading") or h.get("note")))
        citations.append({"text": number, "section": hit["case"] if hit else number, "absatz": None, "ziffer": None, "case": True,
                          "status": "ok" if hit else "mentioned" if named_there else "missing"})
    for c in citations:  # "[6] § 1" although source 6 is § 7 and does not mention § 1
        for m in re.finditer(rf"\[(\d+)\][,:]?\s*{re.escape(c['text'])}(?!\w)", text):
            source = hits[int(m[1]) - 1] if 0 < int(m[1]) <= len(hits) else {}
            own = source.get("section") if source.get("law") else None if source.get("case") or source.get("reading") or source.get("note") else section_of(source) if source else None
            cited = c["section"][c["section"].index("§"):] if "§" in c["section"] else None
            if own and cited and own != cited and c["status"] == "ok" and not re.search(rf"{re.escape(cited.removeprefix('§ '))}\b", source.get("body", "")):
                c |= {"status": "wrong_source", "hint": own}
    flat = lambda t: re.sub(r"[\W_]+", " ", t.lower()).strip()  # noqa: E731
    corpus = flat(" ".join(text_in_force(s, day) for s in supplied) + " " + " ".join(h.get("body", "") for h in hits if not section_of(h)))
    quotes = []
    for m in re.finditer(r"[„“\"]([^„“”\"]{15,}?)[“”\"]", text):
        parts = [flat(p) for p in re.split(r"\[?(?:…|\.\.\.)\]?", m[1])]
        quotes.append({"text": m[1], "status": "ok" if all(p in corpus for p in parts) else "missing"})
    return {"citations": citations, "quotes": quotes}


TOOLS = [
    {"type": "function", "function": {
        "name": "search_law", "description": "Sucht im BVergG 2018 mit einer deutschen Suchanfrage nach passenden Paragrafen.",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "get_section", "description": "Liest einen Paragrafen (z. B. '§ 46') oder Anhang (z. B. 'Anhang XVI') des BVergG 2018.",
        "parameters": {"type": "object", "properties": {"section": {"type": "string"}}, "required": ["section"]}}},
]
AGENT_PROMPT = """Du sammelst Gesetzestexte, mit denen sich eine Frage zum BVergG 2018 vollständig beantworten lässt. Du beantwortest sie nicht.
Prüfe, ob die vorhandenen Paragrafen reichen. Fehlt etwas, etwa eine Bestimmung, auf die verwiesen wird, eine Ausnahme oder ein
zweiter Teil der Frage, dann lies oder suche es mit den Werkzeugen. Reicht alles, antworte nur mit: FERTIG

Frage: {question}

Vorhanden:
{documents}"""


def collect(question: str, hits: list[dict], sectors: bool | None) -> Iterator[dict]:
    """Agent mode: the model searches on its own, at most MAX_STEPS rounds. Extends `hits`, yields every step."""
    documents = "\n\n".join(f"{h['file']}\n{h['body'][:6000]}" for h in hits)
    messages: list[dict] = [{"role": "user", "content": AGENT_PROMPT.format(question=question, documents=documents)}]
    for _ in range(MAX_STEPS):
        try:
            message = chat(messages, tools=TOOLS)
        except Unusable:
            return
        calls = message.get("tool_calls") or []
        if not calls or len(hits) >= MAX_DOCS:
            return
        messages.append({"role": "assistant", "content": message.get("content") or "", "tool_calls": calls})
        for call in calls:
            name, new = call["function"]["name"], []
            try:
                value = str(next(iter(json.loads(call["function"]["arguments"]).values())))
                if name == "get_section":
                    entry = law()["sections"][key(value)]
                    new = [{"file": f"{entry['section']} {entry['title']}".strip(), "body": entry["raw"]}]
                else:
                    new = retrieve(value, "vec", 3, sectors, library=False)[0]
            except (KeyError, ValueError, StopIteration):
                value = call["function"]["arguments"]
            known = {h["file"] for h in hits}
            added = [h for h in new if h["file"] not in known][:MAX_DOCS - len(hits)]
            hits += added
            yield {"type": "step", "tool": name, "input": value, "added": [h["file"] for h in added]}
            result = "\n\n".join(f"{h['file']}\n{h['body'][:6000]}" for h in added) or "Nichts Neues gefunden."
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": result})


def ask_events(question: str, audience: str = "auto", agent: bool = False, detailed: bool = False) -> Iterator[dict]:
    """Events: plan, decision, sources, step*, (sources), text*, check. The website shows them live, API and MCP collect them.

    A pure amount question is answered at once with a fixed text (quick.py) and `quick` in the check, unless `agent` or `detailed` is set.
    """
    sectors = AUDIENCES[audience]
    day = day_of(question)
    if not agent and not detailed and (fast := quick_answer(question, sectors)):
        yield {"type": "decision", "decision": fast["decision"], "decision_text": as_text(fast["decision"])}
        yield {"type": "sources", "sources": describe(fast["hits"], day), "assumed_scope": fast["assumed"]}
        yield {"type": "text", "text": fast["text"]}
        yield {"type": "check", "quick": True, "complete": True, "contradicts_rule": False, "doubtful": [], **check(fast["text"], fast["hits"], as_text(fast["decision"]), day)}
        return
    hits, assumed, steps = retrieve_case(question, sectors=sectors, extra=EXTRA, always=agent or detailed)
    if steps.get("fixed"):
        yield {"type": "sources", "sources": [], "assumed_scope": ""}
        yield {"type": "text", "text": steps["fixed"]}
        yield {"type": "check", "covered": False, "missing": steps["missing"], "complete": True, "contradicts_rule": False, "doubtful": [], "citations": [], "quotes": []}
        return
    act = act_of(hits)  # one of the two other federal laws: the rules, the agent and the part on Sektoren know the BVergG 2018 only
    decision = [] if act else decide(question, True if assumed == "sectors" else sectors)
    yield {"type": "plan", "queries": steps["queries"], "failed": steps.get("failed", False), "lean_failed": steps.get("lean_failed", False)}
    yield {"type": "decision", "decision": decision, "decision_text": as_text(decision)}
    yield {"type": "sources", "sources": describe(hits, day), "assumed_scope": assumed}
    if agent and not act:
        yield from collect(question, hits, sectors)
        yield {"type": "sources", "sources": describe(hits, day), "assumed_scope": assumed}
    proven = steps.get("lean")
    prompt = build_prompt(question, hits, assumed, sectors=sectors, proven=proven)
    if sectors is not None and not act:
        who = "Sektorenauftraggeber (3. Teil BVergG 2018)" if sectors else "klassische öffentliche Auftraggeber (2. Teil BVergG 2018)"
        prompt = f"Die Frage betrifft {who}.\n{prompt}"
    messages = [{"role": "user", "content": prompt}]
    rewritten, found = False, []
    for attempt in range(TRIES):
        text, finish = "", None
        if proven:  # not written by the model, stands above every version
            yield {"type": "text", "text": proven["text"]}
        try:
            for kind, piece in events(messages):
                if kind == "finish":
                    finish = piece
                elif kind == "content":
                    text += piece
                    yield {"type": "text", "text": piece}
        except Unusable:
            if attempt < TRIES - 1:
                yield {"type": "rewrite"}
                continue
            finish = "length"
        follow_up = correction(question, hits, assumed, text, sectors, proven)
        contradicts = bool(follow_up)
        found = []  # doubts about a text that is written again are void
        if not follow_up:
            found = doubts(question, hits, assumed, text, sectors)
            if found and not rewritten:  # one rewrite for this reason is enough, what is still in doubt then is shown
                rewritten, follow_up = True, claims.follow_up(found)
        if not follow_up or attempt == TRIES - 1:
            break
        yield {"type": "rewrite"}  # the text so far contradicts a result computed by rule or a provision it cites
        messages += [{"role": "assistant", "content": text}, {"role": "user", "content": follow_up}]
    if remark := remarks(question, hits, assumed, text, sectors):
        yield {"type": "text", "text": remark}
    if missing := coverage.note(steps.get("missing", [])):
        yield {"type": "text", "text": missing}
    checked = check(text, hits, prompt.rpartition("\nFrage:")[0], day)
    if proven:  # its citations come from the program, not from the model
        known = {c["text"] for c in checked["citations"]}
        checked["citations"] = [c | {"status": "ok"} for c in find_citations("\n".join(proven["citations"]), every_wording=True) if c["text"] not in known] + checked["citations"]
    yield {"type": "check", "covered": True, "missing": steps.get("missing", []), "complete": finish == "stop", "contradicts_rule": contradicts, "doubtful": found, **checked}


def ask_law(question: str, audience: str = "auto", agent: bool = False, detailed: bool = False) -> dict:
    result: dict = {"question": question, "answer": "", "steps": [], "quick": False, "covered": True, "missing": []}
    for e in ask_events(question, audience, agent, detailed):
        kind = e.pop("type")
        if kind == "text":
            result["answer"] += e["text"]
        elif kind == "rewrite":
            result["answer"] = ""
        elif kind == "step":
            result["steps"].append(e)
        else:
            result |= e
    return result | {"as_of": law()["as_of"], "notice": "Automatisch erstellt, keine Rechtsberatung. Maßgeblich ist der Text im RIS."}
