"""Rerank candidate files with a cross-encoder served by vLLM (/classify, Nemotron-3.5-Rerank format).

Env: RERANK_BASE_URL (default http://localhost:7999), RERANK_MODEL,
     RERANK_MIN_SCORE (optional raw logit; candidates below are dropped -> abstention)
"""
from __future__ import annotations

import json
import os
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from dense_engine import chunks

MODEL = os.environ.get("RERANK_MODEL", "nvidia/Nemotron-3.5-Rerank-1B-BF16")


def score(question: str, passage: str) -> float:
    url = os.environ.get("RERANK_BASE_URL", "http://localhost:7999").rstrip("/") + "/classify"
    body = {"model": MODEL, "add_special_tokens": False, "use_activation": False, "messages": [
        {"role": "query", "content": [{"type": "text", "text": question}]},
        {"role": "document", "content": [{"type": "text", "text": passage}]}]}
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)["data"][0]["probs"][0]


def rerank(question: str, paths: list) -> list[tuple[str, float]]:
    """Score every chunk of every candidate file; a file counts as its best chunk."""
    jobs = [(p.name, c) for p in paths for c in chunks(p)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        scores = list(pool.map(lambda j: score(question, j[1]), jobs))
    best: dict[str, float] = {}
    for (name, _), s in zip(jobs, scores, strict=True):
        best[name] = max(best.get(name, float("-inf")), s)
    ranked = sorted(best.items(), key=lambda x: x[1], reverse=True)
    floor = os.environ.get("RERANK_MIN_SCORE")
    return [r for r in ranked if floor is None or r[1] >= float(floor)]
