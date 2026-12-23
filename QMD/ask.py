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
from pathlib import Path

from glossary import matches
from qmd_client import search

PROMPT = """Beantworte die Frage nur anhand der Dokumente. Nenne die Quelle als [Nummer] mit § und Absatz.
Setze Anführungszeichen nur bei wörtlich übernommenem Text. Steht die Antwort nicht darin, sage das ausdrücklich.
{scope}
{context}
{terms}
Frage: {question}
Antwort:"""


CORPUS = Path(__file__).resolve().parents[1] / "corpus"
LAW, LAW_PARTS, LIBRARY = "bvergg_2018", "bvergg_2018_abs", "abt_einkauf_muster"
SECTORS = "Vergabeverfahren für Sektorenauftraggeber"
SCOPE_NOTE = """
Die Frage nennt keine Art von Auftraggeber. Antworte für klassische öffentliche Auftraggeber (2. Teil BVergG 2018)
und weise in einem Satz darauf hin, dass für Sektorenauftraggeber eigene Bestimmungen gelten.
"""


def retrieve(question: str, mode: str, n: int = 5) -> tuple[list[dict], bool]:
    """Search single Absätze, return whole §§ (parent documents).

    If the question does not mention Sektoren, rules for Sektorenauftraggeber are ranked last.
    Returns (documents, scope_assumed).
    """
    hits = search(question, [LAW_PARTS, LIBRARY], mode, n=40)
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
                           "body": re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S)}
    ranked = list(docs.values())
    assume = not re.search(r"sektor", question, re.I) and any(d["sectors"] for d in ranked[:n])
    if assume:
        ranked.sort(key=lambda d: d["sectors"])
    return ranked[:n], assume


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("question")
    ap.add_argument("-c", "--collection", action="append")
    ap.add_argument("--mode", default="keywords", choices=["vec", "keywords", "search", "vsearch", "query"])
    args = ap.parse_args()

    if args.collection:
        hits, assumed = search(args.question, args.collection, args.mode, n=5, full=True), False
    else:
        hits, assumed = retrieve(args.question, args.mode)
    if not hits:
        print("Keine relevanten Dokumente gefunden.")
        return 1
    print("Quellen:", *(f"  [{i}] {h['file']}" for i, h in enumerate(hits, 1)), sep="\n")

    base, model = os.environ.get("QMD_OPENAI_BASE_URL"), os.environ.get("QMD_OPENAI_CHAT")
    if not base or not model:
        print("Keine Antwortsynthese: QMD_OPENAI_BASE_URL und QMD_OPENAI_CHAT setzen.", file=sys.stderr)
        return 0
    context = "\n\n".join(f"[{i}] {h['file']}\n{(h.get('body') or h.get('snippet') or '')[:30000]}" for i, h in enumerate(hits, 1))
    terms = "".join(f"\nBegriff: {t} = im Gesetz: {s}" for t, s in matches(args.question)) + "\n"
    payload = {"model": model, "temperature": 0.1,
               "messages": [{"role": "user", "content": PROMPT.format(scope=SCOPE_NOTE if assumed else "", context=context, terms=terms, question=args.question)}]}
    headers = {"Content-Type": "application/json"}
    if key := os.environ.get("QMD_OPENAI_KEY"):
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(f"{base.rstrip('/')}/chat/completions", json.dumps(payload).encode(), headers)
    with urllib.request.urlopen(req, timeout=120) as resp:
        print("\n" + json.load(resp)["choices"][0]["message"]["content"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
