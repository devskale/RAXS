#!/usr/bin/env python3
"""QMD retrieval + answer from an OpenAI-compatible LLM.

  python3 QMD/ask.py "Was gilt als Bauauftrag?" [-c bvergg_2018] [--mode vec|keywords|search|vsearch|query]

Env: QMD_OPENAI_BASE_URL, QMD_OPENAI_CHAT (both required), QMD_OPENAI_KEY (optional).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request

from qmd_client import search

PROMPT = """Beantworte die Frage nur anhand der Dokumente. Nenne die Quelle als [Nummer].
Steht die Antwort nicht darin, sage das ausdrücklich.

{context}

Frage: {question}
Antwort:"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("question")
    ap.add_argument("-c", "--collection", action="append")
    ap.add_argument("--mode", default="keywords", choices=["vec", "keywords", "search", "vsearch", "query"])
    args = ap.parse_args()

    hits = search(args.question, args.collection or ["bvergg_2018", "abt_einkauf_muster"], args.mode, n=5, full=True)
    if not hits:
        print("Keine relevanten Dokumente gefunden.")
        return 1
    print("Quellen:", *(f"  [{i}] {h['file']}" for i, h in enumerate(hits, 1)), sep="\n")

    base, model = os.environ.get("QMD_OPENAI_BASE_URL"), os.environ.get("QMD_OPENAI_CHAT")
    if not base or not model:
        print("Keine Antwortsynthese: QMD_OPENAI_BASE_URL und QMD_OPENAI_CHAT setzen.", file=sys.stderr)
        return 0
    context = "\n\n".join(f"[{i}] {h['file']}\n{(h.get('body') or h.get('snippet') or '')[:8000]}" for i, h in enumerate(hits, 1))
    payload = {"model": model, "temperature": 0.1,
               "messages": [{"role": "user", "content": PROMPT.format(context=context, question=args.question)}]}
    headers = {"Content-Type": "application/json"}
    if key := os.environ.get("QMD_OPENAI_KEY"):
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(f"{base.rstrip('/')}/chat/completions", json.dumps(payload).encode(), headers)
    with urllib.request.urlopen(req, timeout=120) as resp:
        print("\n" + json.load(resp)["choices"][0]["message"]["content"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
