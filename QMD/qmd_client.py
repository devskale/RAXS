"""Thin wrapper around the pinned upstream QMD CLI (no fork, stdlib only)."""
from __future__ import annotations

import json
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from glossary import expand

ROOT = Path(__file__).resolve().parent
QMD_BIN = os.environ.get("QMD_BIN", str(ROOT / "node_modules" / ".bin" / "qmd"))


# Generic German function/question words only, not tuned to the benchmark
STOPWORDS = set("""aber alle allen aller als am an auch auf aus bei beim bis das dass dem den der des die dies diese dieser
durch ein eine einem einen einer eines er es für gemäß gibt gilt hat hoch ich ihre im in ist kann können laut man mit muss müssen
nach nicht oder ob ohne sich sie sind so sowie über um und uns unser unsere unseren unter vom von vor wann war was welche welchem
welchen welcher welches wenn wer werden wie wird wo wofür zu zum zur zwischen""".split())


def keyword_search(question: str, collections: list[str], n: int = 10, full: bool = False) -> list[dict]:
    """One BM25 search per keyword, merged by reciprocal rank fusion.

    `qmd search` requires every term to match, so whole questions usually return nothing.
    """
    terms = [t for t in dict.fromkeys(re.findall(r"\w+", question.lower())) if len(t) > 2 and t not in STOPWORDS]
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda t: search(t, collections, n=20, full=full), terms))
    scores: dict[str, float] = {}
    docs: dict[str, dict] = {}
    for hits in results:
        for rank, hit in enumerate(hits, 1):
            scores[hit["file"]] = scores.get(hit["file"], 0) + 1 / (60 + rank)
            docs[hit["file"]] = hit
    return [docs[f] | {"score": round(scores[f], 4)} for f in sorted(scores, key=scores.get, reverse=True)[:n]]


def search(question: str, collections: list[str], mode: str = "search", n: int = 10, full: bool = False) -> list[dict]:
    """Run `qmd search|vsearch|query`, or mode "keywords" / "vec". Raises RuntimeError if QMD fails."""
    if mode in ("keywords", "vec"):
        question = expand(question)
    if mode == "keywords":
        return keyword_search(question, collections, n, full)
    if mode == "vec":  # embeddings only: skips QMD's local expansion and rerank models
        # QMD reads " -word" as negation and rejects it ("Bau- oder -dienstleistungen")
        question = re.sub(r"(^|\s)-+(?=\S)", r"\1", " ".join(question.split()))
        mode, question, extra = "query", "vec: " + question, ["--no-rerank"]
    else:
        extra = []
    cmd = [QMD_BIN, mode, question, *extra, "--format", "json", "-n", str(n)]
    for c in collections:
        cmd += ["-c", c]
    if full:
        cmd.append("--full")
    env = {"INDEX_PATH": str(ROOT / "index.sqlite"), "QMD_CONFIG_DIR": str(ROOT / ".qmd-config"), **os.environ}
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120, cwd=ROOT, env=env)
    if r.returncode != 0:
        raise RuntimeError(f"qmd {mode} failed: {r.stderr.strip()[:500]}")
    out = r.stdout.strip()
    return json.loads(out) if out.startswith("[") else []
