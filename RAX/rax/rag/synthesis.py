#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
RAG Enhanced Synthesis (POC)

Simple retrieval + synthesis pipeline:
- tries vector search via EmbeddingGenerator (DB/API)
- falls back to local JSON chunk file (tschanks.json) if DB/API unavailable
- tries UniInfer deepseek-r1 for synthesis, else uses a lightweight summarizer
"""
from typing import List, Dict, Any, Optional
from datetime import datetime
import json
import os
import logging
import time

# Local imports (migrated to rax package)
from rax.config import get_db_connection_string, get_llm_api_key
from rax.embed.embadder import EmbeddingGenerator


def _load_glossary() -> dict:
    """Load legal glossary from config/legal_glossary.yaml."""
    try:
        import yaml
        glossary_path = os.path.join(os.path.dirname(__file__), '..', '..', 'config', 'legal_glossary.yaml')
        glossary_path = os.path.abspath(glossary_path)
        if not os.path.exists(glossary_path):
            return {}
        with open(glossary_path, encoding='utf-8') as f:
            data = yaml.safe_load(f)
        return data.get('glossary', {})
    except Exception as e:
        logger.warning(f'Could not load glossary: {e}')
        return {}


def _glossary_system_text(glossary: dict) -> str:
    """Format glossary for system prompt injection."""
    if not glossary:
        return ""
    lines = ["Wichtige Begriffe und ihre rechtliche Bedeutung:"]
    for term, definition in glossary.items():
        lines.append(f"- {term}: {definition}")
    return "\n".join(lines)


def _glossary_check(query: str, answer: str, glossary: dict) -> list[str]:
    """Post-synthesis validation: flag likely term confusions."""
    warnings = []
    q_lower = query.lower()
    a_lower = answer.lower()

    # Known confusion pairs: (question_term, wrong_answer_term, correct_doc_type)
    confusion_pairs = [
        ("sozialversicherung", "haftpflicht", "Sozialversicherung ≠ Haftpflichtversicherung"),
        ("unbedenklichkeitsbescheinigung", "haftpflicht", "Unbedenklichkeitsbescheinigung ≠ Haftpflichtversicherung"),
        ("unbedenklichkeitsbescheinigung", "versicherungsbestätigung", "Unbedenklichkeitsbescheinigung (OGK) ≠ Versicherungsbestätigung (Haftpflicht)"),
        ("rückstandsbescheinigung", "versicherung", "Rückstandsbescheinigung (Finanzamt) ≠ Versicherung"),
        ("strafregister", "insolvenz", "Strafregisterbescheinigung (person) ≠ Insolvenzdatei (company)"),
        ("insolvenz", "strafregister", "Insolvenzdatei (company) ≠ Strafregisterbescheinigung (person)"),
        ("ksv", "versicherung", "KSV Bonitätsauskunft ≠ Versicherung"),
        ("befugnis", "versicherung", "Gewerberechtliche Befugnis (GISA) ≠ Versicherung"),
    ]

    for q_term, wrong_a_term, explanation in confusion_pairs:
        if q_term in q_lower and wrong_a_term in a_lower and q_term not in a_lower:
            warnings.append(explanation)

    return warnings

# Logging
logging.basicConfig(level=logging.INFO,
                    format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

from rax import llm as _llm


def _strip_context_prefix(content: str) -> str:
    """
    Strip LLM-generated context prefix from contextualized chunks.

    Contextualization prepends a generic summary like:
      "Dieser Abschnitt regelt die Anforderungen..."
    This bloats the chunk and drowns actual facts. Strip until we
    hit a markdown heading, bullet point, or substantive content.
    """
    import re
    if not content:
        return content

    lines = content.split('\n')
    for i, line in enumerate(lines):
        # Real content starts at markdown heading
        if line.startswith('##'):
            return '\n'.join(lines[i:])
        # Real content starts at bullet point or numbered list
        if line.strip().startswith('-') or re.match(r'^\s*\(\d+\)', line.strip()):
            return '\n'.join(lines[i:]) if i > 0 else content
        # Substantive keyword = real content, not meta-description
        if i > 0 and any(kw in line for kw in [
            'EUR', '€', 'Uhr', 'Monate', 'Mindest', 'versichern',
            'Deckung', 'Rating', 'Dienstnehmer', 'Umsatz',
            'Frist', 'zulässig', 'unzulässig', 'Nachweis', '300.000',
            'Betriebshaftpflicht', 'offene', 'Rahmenvertrag', 'Bieter',
        ]):
            return '\n'.join(lines[i:])

    return content


class RAGSynthesizer:
    def __init__(self, db_connection_string: str | None = None, model_name: str | None = None):
        from rax.llm import DEFAULT_LLM
        model_name = model_name or DEFAULT_LLM
        _db = db_connection_string or get_db_connection_string()
        self.embedder = EmbeddingGenerator(_db)
        self.model_name = model_name
        self.llm_provider = None

        self.llm_model = model_name
        logger.info(f"Synthesizer ready: model={model_name}")

    def retrieve_and_synthesize(self, query: str, max_chunks: int = 8, similarity_threshold: float = 0.0, filters: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        start_time = datetime.now()
        logger.info(f"Retrieving chunks for: {query[:80]}")

        # Retrieval: DB/API if available, else local file fallback
        try:
            if self.embedder is not None:
                search_results = self.embedder.hybrid_search_chunks(
                    query_text=query, limit=max_chunks, filters=filters)
                if filters:
                    logger.info(f"Applied filters: {list(filters.keys())}")
            else:
                search_results = []
        except Exception as e:
            logger.warning(
                f"Vector search failed, falling back to local chunks: {e}")
            search_results = []

        retrieval_time = (datetime.now() - start_time).total_seconds()
        retrieval_mode = "db" if self.embedder is not None else "local-fallback"
        logger.info(
            f"Retrieval summary: mode={retrieval_mode}, results={len(search_results)}, threshold={similarity_threshold}, latency_ms={int(retrieval_time*1000)}"
        )
        if search_results:
            top_preview = ", ".join(
                [f"{r.get('similarity', 0.0):.3f} [{(r.get('heading') or 'n/a')[:40]}]" for r in search_results[:3]]
            )
            logger.info(f"Top matches: {top_preview}")

        if not search_results:
            # Fallback to local tschanks.json (POC)
            local_file = os.path.join(
                os.path.dirname(__file__), "tschanks.json")
            if os.path.exists(local_file):
                try:
                    with open(local_file, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    chunks = data.get("chunks", [])
                    # naive top-N by size as placeholder
                    chunks_sorted = sorted(
                        chunks, key=lambda c: -len(c.get("content", "")))[:max_chunks]
                    search_results = [
                        {
                            "chunk_id": c.get("chunk_id"),
                            "heading": c.get("heading"),
                            "heading_level": c.get("heading_level"),
                            "content": c.get("content", ""),
                            "similarity": 0.5,  # neutral similarity in fallback
                        }
                        for c in chunks_sorted
                    ]
                    logger.info(
                        f"Local file fallback used; returned {len(search_results)} chunks"
                    )
                except Exception as e:
                    logger.error(f"Local fallback failed: {e}")
                    search_results = []

        if not search_results:
            return {
                "query": query,
                "synthesized_answer": "Keine relevanten Informationen gefunden.",
                "confidence": 0.0,
                "source_chunks": [],
                "retrieval_time_seconds": retrieval_time,
                "synthesis_time_seconds": 0.0,
                "total_time_seconds": retrieval_time,
            }

        # Build context from chunks
        context_parts: List[str] = []
        filtered = [r for r in search_results if r.get(
            "similarity", 0) >= similarity_threshold]
        if not filtered:
            filtered = search_results

        for i, r in enumerate(filtered, 1):
            heading = r.get("heading") or f"Chunk {i}"
            content = r.get("content", "")
            # Strip LLM context prefix from contextualized chunks
            content = _strip_context_prefix(content)
            context_parts.append(f"### {heading}\n{content}")
        context = "\n\n".join(context_parts)
        logger.info(
            f"Context built: chunks={len(filtered)}, context_chars={len(context)}"
        )

        # Synthesis
        synth_start = datetime.now()
        answer = self._synthesize_answer(query, context)
        synth_time = (datetime.now() - synth_start).total_seconds()
        total_time = (datetime.now() - start_time).total_seconds()

        # Post-synthesis glossary validation
        glossary = _load_glossary()
        glossary_warnings = _glossary_check(query, answer, glossary)
        if glossary_warnings:
            logger.warning(f'Glossary confusion detected: {glossary_warnings}')

        avg_sim = sum(r.get("similarity", 0.5)
                      for r in filtered) / len(filtered)
        confidence = max(0.0, min(avg_sim, 1.0))

        return {
            "query": query,
            "synthesized_answer": answer,
            "glossary_warnings": glossary_warnings,
            "confidence": confidence,
            "source_chunks": [
                {
                    "chunk_id": r.get("chunk_id"),
                    "heading": r.get("heading"),
                    "similarity": r.get("similarity", 0.0),
                    "content_preview": (r.get("content", "")[:200] + "...") if len(r.get("content", "")) > 200 else r.get("content", ""),
                    "projekt_name": r.get("projekt_name"),
                    "bieter_name": r.get("bieter_name"),
                    "document_name": r.get("document_name"),
                    "document_type": r.get("document_type"),
                    "parser_name": r.get("parser_name"),
                }
                for r in filtered
            ],
            "retrieval_time_seconds": retrieval_time,
            "synthesis_time_seconds": synth_time,
            "total_time_seconds": total_time,
        }

    def _synthesize_answer(self, query: str, context: str) -> str:
        """LLM synthesis via OpenAI-compatible endpoint."""
        logger.info(
            f"LLM synthesis start: model={self.llm_model}, query_chars={len(query)}, context_chars={len(context)}"
        )
        try:
            glossary = _load_glossary()
            system_prompt = (
                "Du bist ein Experte für österreichische Vergabeverfahren."
                " Antworte präzise und nur mit Informationen aus dem Kontext."
            )
            glossary_text = _glossary_system_text(glossary)
            if glossary_text:
                system_prompt += "\n\n" + glossary_text

            t0 = time.time()
            text = _llm.chat(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": (
                        f"Frage: {query}\n\nKontext (Auszüge):\n{context}\n\n"
                        "Antworte knapp und zitiere relevante Passagen, falls sinnvoll."
                    )},
                ],
                model=self.llm_model,
                temperature=0.2,
                max_tokens=4096,
            )
            llm_latency_ms = int((time.time() - t0) * 1000)

            if text and text.strip():
                logger.info(f"LLM synthesis: {len(text)} chars, {llm_latency_ms}ms")
                return text.strip()
        except Exception as e:
            logger.warning(f"LLM synthesis failed, using fallback: {e}")

        # Fallback: simple extractive summary
        lines = [ln.strip() for ln in context.splitlines() if ln.strip()]
        key_lines = []
        for ln in lines:
            if any(k in ln.lower() for k in ["zweck", "ziel", "frist", "vertrags", "versicherung", "kriter", "kommunik", "anzahl", "geschäftsführer", "mitarbeiter"]):
                key_lines.append(ln)
            if len(key_lines) >= 10:
                break
        if not key_lines:
            key_lines = lines[:8]
        summary = ("\n".join(key_lines)).strip(
        ) or "Keine klare Antwort im Kontext gefunden."
        logger.info(
            f"Fallback extractive summary produced: lines={len(key_lines)}, chars={len(summary)}"
        )
        return summary

    def evaluate_synthesis_quality(self, results: List[Dict[str, Any]]) -> Dict[str, Any]:
        if not results:
            return {
                "total_queries": 0,
                "successful_syntheses": 0,
                "success_rate": 0.0,
                "avg_confidence": 0.0,
                "avg_retrieval_time_seconds": 0.0,
                "avg_synthesis_time_seconds": 0.0,
                "avg_total_time_seconds": 0.0,
                "avg_answer_length_chars": 0.0,
                "performance_summary": {
                    "retrieval_efficiency": "n/a",
                    "synthesis_efficiency": "n/a",
                    "answer_quality": "n/a",
                },
            }

        total_queries = len(results)
        successful_syntheses = len(
            [r for r in results if "synthesized_answer" in r and r.get("synthesized_answer")])
        avg_confidence = sum(r.get("confidence", 0)
                             for r in results) / max(1, total_queries)
        avg_retrieval_time = sum(r.get("retrieval_time_seconds", 0)
                                 for r in results) / max(1, total_queries)
        avg_synthesis_time = sum(r.get("synthesis_time_seconds", 0)
                                 for r in results) / max(1, total_queries)
        avg_total_time = sum(r.get("total_time_seconds", 0)
                             for r in results) / max(1, total_queries)

        ans_lengths = [len((r.get("synthesized_answer") or ""))
                       for r in results]
        avg_answer_length = sum(ans_lengths) / max(1, len(ans_lengths))

        return {
            "total_queries": total_queries,
            "successful_syntheses": successful_syntheses,
            "success_rate": successful_syntheses / max(1, total_queries),
            "avg_confidence": avg_confidence,
            "avg_retrieval_time_seconds": avg_retrieval_time,
            "avg_synthesis_time_seconds": avg_synthesis_time,
            "avg_total_time_seconds": avg_total_time,
            "avg_answer_length_chars": avg_answer_length,
            "performance_summary": {
                "retrieval_efficiency": "Good" if avg_retrieval_time < 2.0 else "Needs improvement",
                "synthesis_efficiency": "Good" if avg_synthesis_time < 5.0 else "Needs improvement",
                "answer_quality": "Good" if avg_confidence > 0.7 else ("Moderate" if avg_confidence > 0.5 else "Low"),
            },
        }


def load_test_questions(file_path: str = os.path.join(os.path.dirname(__file__), "..", "test_questions.json")) -> List[str]:
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and "test_questions" in data:
            questions = [q["question"] for q in data["test_questions"]
                         if isinstance(q, dict) and "question" in q]
        elif isinstance(data, list):
            questions = [str(x) for x in data]
        else:
            questions = []
        if not questions:
            raise ValueError("no questions parsed")
        logger.info(f"Loaded {len(questions)} test questions")
        return questions
    except Exception:
        logger.info("Using fallback hardcoded questions")
        return [
            "Welche Schwellenwerte gelten gemäß BVergG 2018 für Liefer- und Dienstleistungsaufträge?",
            "Welche Versicherungsanforderungen gelten für Bieter?",
            "Wie lange ist die Vertragslaufzeit?",
            "Welche Zuschlagskriterien werden angewendet?",
            "Was sind die wichtigsten Kommunikationsregeln?",
        ]


def main():
    logger.info("Starting RAG Enhanced Synthesis (POC)")

    # Credentials optional in POC: we try, else None -> fallback path
    try:
        db_connection_string = get_db_connection_string()
    except Exception as e:
        logger.warning(f"No DB credentials, running in local mode: {e}")
        db_connection_string = None

    synthesizer = RAGSynthesizer(db_connection_string)
    questions = load_test_questions()

    results: List[Dict[str, Any]] = []
    for i, q in enumerate(questions, 1):
        logger.info(f"Q{i}/{len(questions)}: {q}")
        res = synthesizer.retrieve_and_synthesize(q)
        results.append(res)
        if res.get("synthesized_answer"):
            logger.info(
                f"Answer: {res['synthesized_answer'][:300]}{'...' if len(res['synthesized_answer']) > 300 else ''}")
        else:
            logger.info("No answer")

    eval_summary = synthesizer.evaluate_synthesis_quality(results)
    logger.info(
        f"Success rate: {eval_summary['success_rate']:.1%}, avg conf: {eval_summary['avg_confidence']:.2f}")

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    # Save results into examples/results for visibility and to keep rax package clean
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    results_dir = os.path.join(repo_root, "examples", "results")
    os.makedirs(results_dir, exist_ok=True)
    out_file = os.path.join(results_dir, f"rag_synthesis_results_{ts}.json")
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump({
            "synthesis_metadata": {
                "timestamp": datetime.now().isoformat(),
                "model_used": synthesizer.model_name,
                "mode": "db" if db_connection_string else "local-fallback",
            },
            "evaluation_summary": eval_summary,
            "detailed_results": results,
        }, f, ensure_ascii=False, indent=2)
    logger.info(f"Saved results to {out_file}")


if __name__ == "__main__":
    main()
