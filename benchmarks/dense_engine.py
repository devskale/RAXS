"""Exact dense retrieval over the shared corpus via a vLLM (or other OpenAI-compatible) endpoint.

Used to compare embedding models independently of QMD and RAX. Env:
  EMBED_BASE_URL (default http://localhost:7997/v1), EMBED_MODEL (required),
  EMBED_QUERY_PREFIX / EMBED_DOC_PREFIX (model-specific, e.g. "query: " / "passage: ")
  EMBED_API=v2 uses vLLM's /v2/embed instead: the server applies the checkpoint's own
  query/document prefixes and chat template, EMBED_*_PREFIX must then stay empty.
Document vectors are cached in benchmarks/.cache.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import urllib.request
from pathlib import Path

CACHE = Path(__file__).resolve().parent / ".cache"
CHUNK, OVERLAP = 3600, 540  # characters, same as QMD's remote chunker


def embed(texts: list[str], input_type: str) -> list[list[float]]:
    base = os.environ.get("EMBED_BASE_URL", "http://localhost:7997/v1").rstrip("/")
    v2 = os.environ.get("EMBED_API") == "v2"
    out: list[list[float]] = []
    for i in range(0, len(texts), 32):
        batch = texts[i:i + 32]
        if v2:
            url = f"{base.removesuffix('/v1')}/v2/embed"
            body = {"model": os.environ["EMBED_MODEL"], "input_type": input_type, "embedding_types": ["float"],
                    "truncate": "NONE", "inputs": [{"content": [{"type": "text", "text": t}]} for t in batch]}
        else:
            url = f"{base}/embeddings"
            body = {"model": os.environ["EMBED_MODEL"], "input": batch}
        req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.load(resp)
        vectors = data["embeddings"]["float"] if v2 else [d["embedding"] for d in sorted(data["data"], key=lambda d: d["index"])]
        if len(vectors) != len(batch):
            raise RuntimeError(f"expected {len(batch)} vectors, got {len(vectors)}")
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
        key = hashlib.sha256(json.dumps([os.environ["EMBED_MODEL"], os.environ.get("EMBED_API", "v1"), texts]).encode()).hexdigest()[:20]
        cache = CACHE / f"{key}.json"
        if cache.exists():
            vectors = json.loads(cache.read_text())
        else:
            vectors = embed(texts, "document")
            CACHE.mkdir(exist_ok=True)
            cache.write_text(json.dumps(vectors))
        self.rows = [(name, file, v) for (name, file, _), v in zip(rows, vectors, strict=True)]

    def search(self, question: str, collections: list[str], n: int = 10) -> list[str]:
        q = embed([os.environ.get("EMBED_QUERY_PREFIX", "") + question], "query")[0]
        best: dict[str, float] = {}
        for name, file, v in self.rows:
            if name in collections:
                best[file] = max(best.get(file, -1.0), sum(map(float.__mul__, q, v)))
        return sorted(best, key=best.get, reverse=True)[:n]
