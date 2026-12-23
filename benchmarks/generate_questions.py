#!/usr/bin/env python3
"""Generate retrieval questions with an LLM that sees one legal text and nothing of our search setup.

  python3 benchmarks/generate_questions.py sections               # one question per § -> bvergg_sections.json
  python3 benchmarks/generate_questions.py lean MANIFEST.json     # one per statement bound in lean4austrianlaw
  python3 benchmarks/generate_questions.py topics DIR             # private check criteria -> private/kontext.json

"topics" has no expected § yet; judge_pool.py adds them. Env: QMD_OPENAI_BASE_URL, QMD_OPENAI_CHAT.
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "corpus/bvergg_2018"
SECTORS = "Vergabeverfahren für Sektorenauftraggeber"
RULES = """Regeln:
- Alltagssprache einer Person, die das Gesetz nicht auswendig kennt; ein Satz, höchstens 25 Wörter.
- Keine Paragrafennummern, kein Verweis auf "das Gesetz", "den Text" oder "diese Bestimmung".
- Keine Formulierungen von mehr als drei Wörtern aus dem Text übernehmen, auch nicht aus der Überschrift.
- Die Frage muss für sich allein verständlich und konkret sein."""


def chat(prompt: str, max_tokens: int = 400, temperature: float = 0) -> dict:
    body = {"model": os.environ["QMD_OPENAI_CHAT"], "temperature": temperature, "max_tokens": max_tokens,
            "response_format": {"type": "json_object"}, "chat_template_kwargs": {"enable_thinking": False},
            "messages": [{"role": "user", "content": prompt}]}
    req = urllib.request.Request(os.environ["QMD_OPENAI_BASE_URL"].rstrip("/") + "/chat/completions",
                                 json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as resp:
        return json.loads(json.load(resp)["choices"][0]["message"]["content"])


def documents() -> dict[str, dict]:
    docs = {}
    for d in json.loads((CORPUS / "manifest.json").read_text(encoding="utf-8"))["documents"]:
        head, body = (CORPUS / d["file"]).read_text(encoding="utf-8").split("\n---\n", 1)
        docs[d["section"]] = {"title": d["title"], "body": body.strip(), "sectors": SECTORS in head}
    return docs


def ask(text: str, focus: str, sectors: bool) -> dict:
    scope = ("- Die Regel gilt nur für Sektorenauftraggeber: Das Wort Sektorenauftraggeber muss in der Frage vorkommen."
             if sectors else "- Nicht nach Sektorenauftraggebern fragen.")
    q = chat(f"""Du arbeitest im Einkauf einer österreichischen Behörde oder als Bieter. Schreibe eine praktische Frage,
die der folgende Rechtstext beantwortet.{focus}

{RULES}
{scope}

Rechtstext:
{text[:9000]}

Antworte als JSON: {{"question": "..."}}""")["question"].strip()
    check = chat(f"""Beantwortet der Rechtstext die Frage inhaltlich?

Frage: {q}

Rechtstext:
{text[:9000]}

Antworte als JSON: {{"answered": true oder false}}""")
    ok = check.get("answered") is True and "§" not in q and (not sectors or "sektor" in q.lower())
    return {"question": q, "ok": ok}


def run(items: list, fn) -> list:
    def safe(item):
        try:
            return fn(item)
        except (KeyError, ValueError, OSError) as e:
            print(f"skipped {item[0]}: {e}", file=sys.stderr)
            return None
    with ThreadPoolExecutor(8) as pool:
        return [r for r in pool.map(safe, items) if r]


def save(path: Path, description: str, rows: list[dict]) -> None:
    kept = [{k: v for k, v in r.items() if k != "ok"} for r in rows if r["ok"]]
    for i, r in enumerate(kept, 1):
        r["id"] = i
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({"description": description, "generator": os.environ["QMD_OPENAI_CHAT"], "questions": kept},
                               indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(kept)} of {len(rows)} questions kept -> {path.relative_to(ROOT)}")


def main() -> int:
    kind = sys.argv[1]
    if kind == "topics":
        files = sorted(p for p in Path(sys.argv[2]).glob("[efqz]_*.md"))

        def topic(item):
            name, text = item
            qs = chat(f"""Ein Prüfer kontrolliert Angebote in einem österreichischen Vergabeverfahren nach dieser Anleitung.
Schreibe 6 verschiedene Rechtsfragen zum Bundesvergabegesetz 2018, die sich ihm dabei stellen.

{RULES}
- Keine Namen von Personen, Firmen, Programmen oder Dateien. Nur Fragen, die ein Gesetz beantworten kann.

Anleitung:
{text[:14000]}

Antworte als JSON: {{"questions": ["...", "..."]}}""", 900)["questions"]
            return [{"category": name, "corpus": "bvergg_2018", "question": q, "answerable": True, "expected_sections": [],
                     "ok": "§" not in q} for q in qs]
        rows = [r for rs in run([(p.stem, p.read_text(encoding="utf-8")) for p in files], topic) for r in rs]
        save(ROOT / "benchmarks/private/kontext.json", "Private: aus Prüfkriterien, § per Urteil ergänzt", rows)
        return 0
    docs = documents()
    if kind == "sections":
        items = [(s, d["body"], "", d["sectors"]) for s, d in docs.items() if len(d["body"]) > 200]
        out, text = "bvergg_sections.json", "Eine Frage je Paragraf/Anlage, vom LLM aus dem Gesetzestext formuliert und gegengeprüft"
    else:
        seen, items = set(), []
        for sec in json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))["sections"]:
            label = sec["paragraph"] if sec["paragraph"].startswith("Anl") else f"§ {sec['paragraph']}"
            for st in sec["statements"]:
                if "bvergg2018" in sec["sourceId"] and st["excerpt"] not in seen and label in docs:
                    seen.add(st["excerpt"])
                    d = docs[label]
                    items.append((label, d["body"], f'\nDie Frage muss genau auf diese Aussage zielen: "{st["excerpt"]}"', d["sectors"]))
        out, text = "lean_statements.json", "Eine Frage je im lean4austrianlaw-Manifest gebundener Aussage, vom LLM formuliert und gegengeprüft"
    rows = run(items, lambda i: {"category": "sektoren" if i[3] else "allgemein", "corpus": "bvergg_2018", "answerable": True,
                                 "expected_sections": [i[0]], **ask(i[1], i[2], i[3])})
    save(ROOT / "benchmarks" / out, text, rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
