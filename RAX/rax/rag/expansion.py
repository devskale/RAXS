"""
Query expansion: transform a user query into structured lex/vec/hyde variants.

Inspired by qmd's query document format. Takes a short user query like
"Angebotsfrist" and expands it into:
  - lex: keyword terms for BM25 matching
  - vec: reformulated natural language question for vector search
  - hyde: hypothetical answer for answer-like vector matching

All three are searched in parallel and fused via RRF.
"""
from __future__ import annotations

import json
import logging
from typing import Dict

logger = logging.getLogger(__name__)


def _build_prompt(query: str) -> str:
    return f"""You are a search query expander for German tender documents (Vergabeverfahren, Ausschreibungen).
Given a user query, generate exactly 3 search variants in JSON format.

Rules:
- lex: extract key terms, compound word parts, abbreviations. Space-separated.
- vec: rephrase as a natural German question that captures the information need
- hyde: write a 1-2 sentence hypothetical answer as if you found the perfect document

Respond ONLY with valid JSON, no markdown fences.

Examples:
Query: "Angebotsfrist"
{json.dumps({"lex": "Angebotsfrist Angebot Frist Einreichung Deadline", "vec": "Bis wann müssen Angebote eingereicht werden? Was ist die Frist?", "hyde": "Die Angebotsfrist endet am 18.12.2025 um 10:00 Uhr. Angebote sind über die Vergabeplattform einzureichen."}, ensure_ascii=False)}

Query: "Betriebshaftpflichtversicherung"
{json.dumps({"lex": "Betriebshaftpflichtversicherung Haftpflicht Versicherung Deckungssumme Schadenfall", "vec": "Welche Betriebshaftpflichtversicherung wird gefordert? Wie hoch ist die Mindestdeckung?", "hyde": "Es wird eine Betriebshaftpflichtversicherung mit einer Deckungssumme von mindestens EUR 300.000,00 pro Schadenfall benötigt."}, ensure_ascii=False)}

Query: "{query}"
"""


def expand_query(query: str, model: str | None = None) -> Dict[str, str]:
    """
    Expand a user query into lex/vec/hyde variants using an LLM.

    Returns dict with keys: lex, vec, hyde.
    Falls back to the raw query for all three on failure.
    """
    try:
        from rax import llm as _llm
        from rax.rate_limit import tu_wait

        model = model or _llm.DEFAULT_LLM
        tu_wait()  # centralized rate limiter

        prompt = _build_prompt(query)
        result = _llm.chat_json(
            messages=[{"role": "user", "content": prompt}],
            model=model, temperature=0.0, max_tokens=4096,
        )

        # Validate structure
        for key in ["lex", "vec", "hyde"]:
            if key not in result:
                result[key] = query

        logger.info(f"Expanded '{query}' → lex={result['lex'][:60]}...")
        return result

    except Exception as e:
        logger.warning(f"Query expansion failed, using raw query: {e}")
        return {"lex": query, "vec": query, "hyde": query}
