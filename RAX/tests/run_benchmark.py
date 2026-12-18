#!/usr/bin/env python3
"""
Generic RAG benchmark runner. Reads questions from JSON, paces via rate limiter.

Usage:
    uv run python tests/run_benchmark.py                                    # default: AAB questions
    uv run python tests/run_benchmark.py tests/benchmark_bidder_questions.json  # bidder questions
    uv run python tests/run_benchmark.py --no-synth                          # retrieval only
    uv run python tests/run_benchmark.py --json results.json                 # save results

The JSON file defines scope via its top-level fields:
  - "scope": "projekt"  → filters to A/ (projekt-level) docs only
  - "bieter_name": "..." → filters to that specific bidder's docs
  - Neither → searches all docs in the project

Exit code: 0 if all pass, 1 if any fail.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")

VECTOR_WEIGHT = 0.4
KEYWORD_WEIGHT = 0.6
SEARCH_LIMIT = 5
SYNTH_CHUNKS = 5

DEFAULT_QUESTIONS = Path(__file__).parent / "benchmark_aab_questions.json"


def load_questions(path: Path) -> tuple[List[Dict], Dict]:
    """Load questions and metadata from JSON."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return data["questions"], data


def build_filters(meta: Dict[str, Any]) -> Dict[str, Any]:
    """Build search filters from question file metadata."""
    filters: Dict[str, Any] = {"projekt_name": meta["project"]}
    if meta.get("scope"):
        filters["scope"] = meta["scope"]
    elif meta.get("bieter_name"):
        filters["bieter_name"] = meta["bieter_name"]
    return filters


def scope_label(meta: Dict[str, Any]) -> str:
    if meta.get("bieter_name"):
        return f"{meta['project']} / {meta['bieter_name']}"
    elif meta.get("scope") == "projekt":
        return f"{meta['project']} (AAB only)"
    else:
        return meta["project"]


def _check_pass(q: Dict, text: str) -> bool:
    """Check if answer matches expected keywords (legacy, string-based).
    
    Each keyword entry can be a string or list of alternatives (any match counts).
    
    answerable=true  → every keyword group must have at least one match
    answerable=false → at least one keyword must appear (answer says info is missing)
    """
    text_lower = text.lower()
    raw = q["keywords"]
    
    # Normalize: each entry becomes a list of alternatives
    groups: list[list[str]] = []
    for k in raw:
        if isinstance(k, list):
            groups.append([x.lower() for x in k])
        else:
            groups.append([k.lower()])
    
    if q.get("answerable", True):
        return all(any(alt in text_lower for alt in group) for group in groups)
    else:
        return any(any(alt in text_lower for alt in group) for group in groups)


def _judge_pass(q: Dict, answer: str) -> tuple[bool, str]:
    """LLM-as-judge: ask LLM if answer is semantically correct.
    
    Returns (passed, reason).
    Uses 'expected' field from question JSON. Falls back to keyword match if no LLM available.
    """
    expected = q.get("expected")
    if not expected:
        # No expected fact — fall back to keyword matching if available
        if "keywords" in q:
            return _check_pass(q, answer), "keyword-fallback"
        else:
            return False, "no-expected-no-keywords"

    try:
        from rax import llm as _llm
        import json_repair

        prompt = (
            f"Frage: {q['question']}\n"
            f"Erwartete Antwort: {expected}\n"
            f"Tatsächliche Antwort: {answer[:600]}\n\n"
            f"Bewerte ob die tatsächliche Antwort die erwartete Antwort korrekt wiedergibt. "
            f"Berücksichtige OCR-Fehler (z.B. Beforderung=Beförderung, bestatigt=bestätigt) "
            f"sowie sinngemäße Übereinstimmung. Kleinere Zusätze (wie Gerichtskürzel 'g' nach FN-Nummer) sind ok. "
            f"Antworte als JSON: {{\"pass\": true/false, \"reason\": \"...\"}}"
        )

        text = _llm.chat(
            messages=[{"role": "user", "content": prompt}],
            model=_llm.DEFAULT_LLM_QUALITY, temperature=0.0, max_tokens=512,
        )

        if text:
            result = json_repair.loads(text)
            return result.get("pass", False), result.get("reason", "?")
    except Exception as e:
        logger.warning(f"Judge LLM failed, falling back to keywords: {e}")
    
    if "keywords" in q:
        return _check_pass(q, answer), "keyword-fallback"
    return False, "judge-failed"


def run_with_synthesis(gen, synth, questions: List[Dict], filters: Dict, judge: bool = False) -> List[Dict]:
    from rax.rag.synthesis import _strip_context_prefix
    from rax.rate_limit import tu_wait

    results = []
    for i, q in enumerate(questions):
        t0 = time.time()
        hits = gen.hybrid_search_chunks(
            q["question"], limit=SEARCH_LIMIT, filters=filters,
            vector_weight=VECTOR_WEIGHT, keyword_weight=KEYWORD_WEIGHT,
        )
        stripped = [_strip_context_prefix(h.get("content", "")) for h in hits[:SYNTH_CHUNKS]]
        chunks_text = "\n---\n".join(stripped)
        answer = synth._synthesize_answer(q["question"], chunks_text)
        latency = time.time() - t0

        if judge:
            passed, judge_reason = _judge_pass(q, answer)
        else:
            passed = _check_pass(q, answer)
            judge_reason = ""

        results.append({
            "id": q["id"], "question": q["question"], "category": q["category"],
            "answerable": q.get("answerable", True),
            "passed": passed, "latency_s": round(latency, 2),
            "answer": answer[:300].replace("\n", " "),
            "top_heading": hits[0].get("heading", "")[:50] if hits else "NONE",
            "judge_reason": judge_reason,
        })

        if i < len(questions) - 1:
            from rax.rate_limit import tu_wait
            tu_wait(n=3 if judge else 2)

    return results


def run_retrieval_only(gen, questions: List[Dict], filters: Dict, judge: bool = False) -> List[Dict]:
    from rax.rate_limit import tu_wait

    results = []
    for i, q in enumerate(questions):
        t0 = time.time()
        hits = gen.hybrid_search_chunks(
            q["question"], limit=SEARCH_LIMIT, filters=filters,
            vector_weight=VECTOR_WEIGHT, keyword_weight=KEYWORD_WEIGHT,
        )
        latency = time.time() - t0

        all_content = " ".join(h.get("content", "") for h in hits)
        if judge:
            passed, judge_reason = _judge_pass(q, all_content)
        else:
            passed = _check_pass(q, all_content)
            judge_reason = ""

        results.append({
            "id": q["id"], "question": q["question"], "category": q["category"],
            "answerable": q.get("answerable", True),
            "passed": passed, "latency_s": round(latency, 2),
            "top_heading": hits[0].get("heading", "")[:50] if hits else "NONE",
            "n_results": len(hits),
            "judge_reason": judge_reason,
        })

        if i < len(questions) - 1:
            tu_wait(n=1)

    return results


def print_report(results: List[Dict], mode: str, label: str) -> bool:
    passed = sum(1 for r in results if r["passed"])
    total = len(results)
    pct = passed * 100 // total if total else 0
    avg_latency = sum(r["latency_s"] for r in results) / total if total else 0

    cats: Dict[str, Dict] = {}
    for r in results:
        c = r["category"]
        cats.setdefault(c, {"passed": 0, "total": 0})
        cats[c]["total"] += 1
        if r["passed"]:
            cats[c]["passed"] += 1

    print(f"\n{'═' * 60}")
    print(f"  RAX Benchmark — {mode}")
    print(f"  Scope: {label}")
    print(f"  {passed}/{total} correct ({pct}%)  avg latency: {avg_latency:.1f}s")
    print(f"{'═' * 60}")

    for cat, s in sorted(cats.items()):
        cpct = s["passed"] * 100 // s["total"] if s["total"] else 0
        mark = "✅" if cpct == 100 else ("⚠️" if cpct >= 50 else "❌")
        print(f"  {mark} {cat:20s}  {s['passed']}/{s['total']} ({cpct}%)")

    failures = [r for r in results if not r["passed"]]
    if failures:
        print(f"\n  FAILURES ({len(failures)}):")
        for r in failures:
            tag = "NOT-ANSWERABLE" if not r.get("answerable", True) else "ANSWERABLE"
            print(f"  ❌ [{r['id']}] ({tag}) {r['question']}")
            if "answer" in r:
                print(f"     → {r['answer'][:200]}")
            print(f"     top_heading: {r['top_heading']}")
            print()
    else:
        print(f"\n  All {total} tests passed! 🎉")

    print(f"{'═' * 60}\n")
    return passed == total


def main():
    parser = argparse.ArgumentParser(description="RAG Benchmark Runner")
    parser.add_argument("questions", type=Path, nargs="?", default=DEFAULT_QUESTIONS,
                        help="Questions JSON file")
    parser.add_argument("--no-synth", action="store_true", help="Retrieval only")
    parser.add_argument("--judge", action="store_true", help="Use LLM-as-judge instead of keyword matching")
    parser.add_argument("--json", type=Path, help="Write results to JSON")
    args = parser.parse_args()

    questions, meta = load_questions(args.questions)
    filters = build_filters(meta)
    label = scope_label(meta)
    mode = "retrieval" if args.no_synth else "retrieval+synthesis"
    if args.judge:
        mode += "+judge"

    print(f"  Loaded {len(questions)} questions from {args.questions}")
    print(f"  Scope: {label}")
    print(f"  Filters: {filters}")
    print(f"  Mode: {mode}")
    print()

    from rax.config import get_db_connection_string
    from rax.embed.embadder import EmbeddingGenerator
    db = get_db_connection_string()
    gen = EmbeddingGenerator(db)

    if args.no_synth:
        results = run_retrieval_only(gen, questions, filters, judge=args.judge)
    else:
        from rax.rag.synthesis import RAGSynthesizer
        synth = RAGSynthesizer(db)
        results = run_with_synthesis(gen, synth, questions, filters, judge=args.judge)

    all_passed = print_report(results, mode, label)

    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump({
                "mode": mode, "scope": label, "filters": filters,
                "settings": {"vector_weight": VECTOR_WEIGHT, "keyword_weight": KEYWORD_WEIGHT,
                             "search_limit": SEARCH_LIMIT, "synth_chunks": SYNTH_CHUNKS},
                "results": results,
                "summary": {"passed": sum(1 for r in results if r["passed"]), "total": len(results)},
            }, f, indent=2, ensure_ascii=False)
        print(f"  Results written to {args.json}\n")

    sys.exit(0 if all_passed else 1)


if __name__ == "__main__":
    main()
