#!/usr/bin/env python3
"""Retrieval evaluation on bvergg_30q.json: Recall@5, MRR@5, nDCG@10, latency, abstention.

  python3 benchmarks/eval_retrieval.py --engine qmd --mode search

Further engines (RAX) plug in via ENGINES: (question, collections, mode) -> ranked file names.
Questions whose expected documents are not in the local corpus are reported and not scored.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORPORA = {"bvergg_2018": ROOT / "corpus" / os.environ.get("BVERGG_CORPUS", "bvergg_2018"), "abt_einkauf_muster": ROOT / "sample_libraries/abt_einkauf_muster"}


def qmd_engine(question: str, collections: list[str], mode: str) -> list[str]:
    sys.path.insert(0, str(ROOT / "QMD"))
    if mode in ("ask", "ask-keywords"):  # exactly what QMD/ask.py uses: Absätze -> §§, default scope
        from ask import retrieve
        return [d["file"].split(" ")[0] + " " + d["file"].split(" ")[1] if d["file"].startswith(("§", "Anl"))
                else d["file"] for d in retrieve(question, "keywords" if mode == "ask-keywords" else "vec", 10)[0]]
    from qmd_client import search
    names = [CORPORA[c].name for c in collections]
    return [h["file"].rsplit("/", 1)[-1] for h in search(question, names, mode, n=40)]


_dense = None


def dense_engine(question: str, collections: list[str], mode: str) -> list[str]:
    """mode "dense": embeddings only; mode "hybrid": reciprocal rank fusion with QMD keywords."""
    global _dense
    if _dense is None:
        from dense_engine import DenseIndex
        _dense = DenseIndex(CORPORA)
    sys.path.insert(0, str(ROOT / "QMD"))
    from glossary import expand
    if mode == "dense":
        return _dense.search(expand(question), collections, 50)
    rankings = [_dense.search(expand(question), collections, 20), qmd_engine(question, collections, "keywords")]
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, f in enumerate(ranking, 1):
            scores[f] = scores.get(f, 0) + 1 / (60 + rank)
    return sorted(scores, key=scores.get, reverse=True)[:10]


def rax_engine(question: str, collections: list[str], mode: str) -> list[str]:
    from rax_engine import search
    return search(question, collections, mode)


ENGINES = {"qmd": qmd_engine, "dense": dense_engine, "rax": rax_engine}


def load_labels() -> dict[str, str]:
    """Map file name -> label used in expected_sections (§ for laws, file stem for libraries)."""
    labels = {p.name: p.stem for p in CORPORA["abt_einkauf_muster"].glob("*.md")}
    manifest = CORPORA["bvergg_2018"] / "manifest.json"
    if manifest.exists():
        labels |= {d["file"]: d["section"] for d in json.loads(manifest.read_text(encoding="utf-8"))["documents"]}
    return labels


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", choices=ENGINES, default="qmd")
    ap.add_argument("--mode", default="search")
    ap.add_argument("--suite", default="bvergg_30q", help="question file in benchmarks/, without .json")
    ap.add_argument("--rerank", action="store_true", help="rerank the top 10 with the cross-encoder")
    args = ap.parse_args()

    labels = load_labels()
    known = set(labels.values())
    questions = json.loads((ROOT / f"benchmarks/{args.suite}.json").read_text(encoding="utf-8"))["questions"]
    if args.engine == "dense":  # build/load the index outside of the latency measurement
        if args.mode not in ("dense", "hybrid"):
            ap.error("--engine dense needs --mode dense or hybrid")
        dense_engine("Aufwärmen", list(CORPORA), "dense")
    if args.engine == "rax":
        rax_engine("Aufwärmen", list(CORPORA), args.mode)
    rows, latencies, not_scored = [], [], []
    for q in questions:
        expected = set(q["expected_sections"])
        if q["answerable"] and not (expected and expected <= known):
            not_scored.append(q["id"])
            continue
        collections = list(CORPORA) if q["corpus"] == "both" else [q["corpus"]]
        t0 = time.perf_counter()
        files = ENGINES[args.engine](q["question"], collections, args.mode)
        scores = None
        if args.rerank:
            from reranker import rerank
            paths = {p.name: p for d in CORPORA.values() for p in d.glob("*.md")}
            scores = rerank(q["question"], [paths[f] for f in files])
            files = [f for f, _ in scores]
        latencies.append((time.perf_counter() - t0) * 1000)
        ranked = list(dict.fromkeys(labels.get(f, f) for f in files))[:10]
        row = {"id": q["id"], "category": q["category"], "answerable": q["answerable"], "ranked": ranked}
        if scores is not None:
            row["rerank_scores"] = [round(s, 3) for _, s in scores]
        if q["answerable"]:
            rank = next((i for i, x in enumerate(ranked[:5], 1) if x in expected), None)
            dcg = sum(1 / math.log2(i + 1) for i, x in enumerate(ranked[:10], 1) if x in expected)
            idcg = sum(1 / math.log2(i + 1) for i in range(1, min(len(expected), 10) + 1))
            row |= {"recall@5": len(expected & set(ranked[:5])) / len(expected),
                    "mrr@5": 1 / rank if rank else 0.0, "ndcg@10": dcg / idcg}
        else:
            row["abstained"] = not ranked
        rows.append(row)

    scored = [r for r in rows if r["answerable"]]
    negative = [r for r in rows if not r["answerable"]]
    lat = sorted(latencies)
    summary = {
        "suite": args.suite, "glossary": os.environ.get("SEARCH_GLOSSARY") != "off",
        "corpus": CORPORA["bvergg_2018"].name, "engine": args.engine, "mode": args.mode, "rerank": args.rerank,
        **({"model": os.environ["EMBED_MODEL"]} if args.engine in ("dense", "rax") else {}), "corpus_documents": len(labels),
        "scored": len(scored), "not_scored_missing_docs": not_scored,
        **{m: round(statistics.mean(r[m] for r in scored), 3) if scored else None for m in ("recall@5", "mrr@5", "ndcg@10")},
        "answerable_without_any_hit": sum(not r["ranked"] for r in scored),
        "abstention": f"{sum(r['abstained'] for r in negative)}/{len(negative)}",
        "latency_ms_p50": round(statistics.median(lat)) if lat else None,
        "latency_ms_p95": round(lat[math.ceil(0.95 * len(lat)) - 1]) if lat else None,
    }
    if args.engine == "rax":
        from rax_engine import stats
        summary["questions_with_keyword_hits"] = f"{stats['with_keyword_hits']}/{stats['questions']}"
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    out = ROOT / "benchmarks/results" / f"{args.engine}_{args.mode}{'_rerank' if args.rerank else ''}_{time.strftime('%Y%m%d_%H%M%S')}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"summary": summary, "questions": rows}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
