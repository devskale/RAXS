"""Test vector-only, BM25-only, and hybrid search against indexed AAB data.

Shows side-by-side results for each search mode so you can compare retrieval quality.

Usage:
    uv run python tests/test_search_modes.py
    uv run python tests/test_search_modes.py --questions 3
"""

from __future__ import annotations

import argparse
import time
from dataclasses import dataclass, field

from rax.config import get_db_connection_string
from rax.embed.embadder import EmbeddingGenerator
from rax.rag.hybrid import hybrid_search, _bm25_only_search


DB = get_db_connection_string()
FILTERS = {"projekt_name": "bvergg_2018"}

QUESTIONS = [
    "Ausschreibungsgegenstand",
    "Betriebshaftpflichtversicherung Deckungssumme",
    "Angebotsfrist Einreichung",
    "Zahlungsbedingungen Skonto",
    "Eignungskriterien Referenzen",
    "Sicherheitsleistung Gewährleistung",
]


@dataclass
class SearchResult:
    rank: int
    heading: str
    content_preview: str
    score_label: str
    score_value: float


def run_all(gen: EmbeddingGenerator, query: str, limit: int = 5
             ) -> tuple[list[SearchResult], list[SearchResult], list[SearchResult]]:
    """Run vector, BM25, and hybrid with a single embedding call."""
    emb = gen._generate_embedding(query)

    vec_rows = hybrid_search(DB, emb, query, limit=limit, filters=FILTERS,
                             vector_weight=1.0, keyword_weight=0.0)
    bm_rows = _bm25_only_search(DB, query, limit=limit, filters=FILTERS)
    hyb_rows = hybrid_search(DB, emb, query, limit=limit, filters=FILTERS,
                             vector_weight=0.5, keyword_weight=0.5)

    vec = [
        SearchResult(i + 1, r["heading"][:70], r["content"][:120].replace("\n", " "),
                     "sim", r["similarity"])
        for i, r in enumerate(vec_rows)
    ]
    bm = [
        SearchResult(i + 1, r["heading"][:70], r["content"][:120].replace("\n", " "),
                     "bm25", r["text_similarity"])
        for i, r in enumerate(bm_rows)
    ]
    hyb = [
        SearchResult(i + 1, r["heading"][:70], r["content"][:120].replace("\n", " "),
                     "hybrid", r["hybrid_score"])
        for i, r in enumerate(hyb_rows)
    ]
    return vec, bm, hyb


def print_row(r: SearchResult) -> None:
    print(f"  {r.rank}. [{r.score_label}={r.score_value:.4f}] {r.heading}")
    print(f"     {r.content_preview}")


def print_section(title: str, results: list[SearchResult], elapsed: float) -> None:
    print(f"\n  --- {title} ({elapsed:.2f}s) ---")
    if not results:
        print("  (no results)")
    for r in results:
        print_row(r)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--questions", type=int, default=None, help="Limit to N questions")
    parser.add_argument("--limit", type=int, default=5, help="Results per mode")
    args = parser.parse_args()

    questions = QUESTIONS[: args.questions]
    gen = EmbeddingGenerator(DB)

    print(f"DB: {DB.split('@')[1:]}")
    print(f"Questions: {len(questions)}, limit per mode: {args.limit}")

    for q in questions:
        print(f"\n{'═' * 80}")
        print(f"  Q: {q}")
        print(f"{'═' * 80}")

        # All three modes (single embedding call)
        t0 = time.time()
        vec, bm, hyb = run_all(gen, q, args.limit)
        total_t = time.time() - t0

        print_section("VECTOR ONLY", vec, total_t)
        print_section("BM25 ONLY", bm, total_t)
        print_section("HYBRID (50/50)", hyb, total_t)


if __name__ == "__main__":
    main()
