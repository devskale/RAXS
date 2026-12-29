"""Exact dense retrieval over the shared corpus via a vLLM (or other OpenAI-compatible) endpoint.

Used to compare embedding models independently of QMD and RAX. Env:
  as for QMD/gateway.py; EMBED_MODEL (required),
  EMBED_QUERY_PREFIX / EMBED_DOC_PREFIX (model-specific, e.g. "query: " / "passage: ")
Document vectors are cached in benchmarks/.cache.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "QMD"))

from gateway import embeddings  # noqa: E402

CACHE = Path(__file__).resolve().parent / ".cache"
CHUNK, OVERLAP = 3600, 540  # characters, same as QMD's remote chunker


def embed(texts: list[str]) -> list[list[float]]:
    out: list[list[float]] = []
    for i in range(0, len(texts), 32):
        vectors = embeddings(os.environ["EMBED_MODEL"], texts[i:i + 32])
        for vec in vectors:
            norm = math.sqrt(sum(x * x for x in vec))
            out.append([x / norm for x in vec])
    return out


def chunks(path: Path) -> list[str]:
    text = re.sub(r"\A---\n.*?\n---\n", "", path.read_text(encoding="utf-8"), flags=re.S).strip()
    title = text.split("\n", 1)[0].lstrip("# ")
    parts = [text[i:i + CHUNK] for i in range(0, max(len(text) - OVERLAP, 1), CHUNK - OVERLAP)]
    return [parts[0]] + [f"{title}\n{p}" for p in parts[1:]]


class DenseIndex:
    def __init__(self, corpora: dict[str, Path]) -> None:
        rows = [(name, p.name, c) for name, d in corpora.items() for p in sorted(d.glob("*.md")) for c in chunks(p)]
        texts = [os.environ.get("EMBED_DOC_PREFIX", "") + c for _, _, c in rows]
        key = hashlib.sha256(json.dumps([os.environ["EMBED_MODEL"], "v1", texts]).encode()).hexdigest()[:20]
        cache = CACHE / f"{key}.json"
        if cache.exists():
            vectors = json.loads(cache.read_text())
        else:
            vectors = embed(texts)
            CACHE.mkdir(exist_ok=True)
            cache.write_text(json.dumps(vectors))
        self.rows = [(name, file, v) for (name, file, _), v in zip(rows, vectors, strict=True)]

    def search(self, question: str, collections: list[str], n: int = 10) -> list[str]:
        q = embed([os.environ.get("EMBED_QUERY_PREFIX", "") + question])[0]
        best: dict[str, float] = {}
        for name, file, v in self.rows:
            if name in collections:
                best[file] = max(best.get(file, -1.0), sum(map(float.__mul__, q, v)))
        return sorted(best, key=best.get, reverse=True)[:n]
