"""Vector search, hybrid search, and local fallback."""

from __future__ import annotations

import json
import os
import time
import logging
from typing import Any, Dict, List, Optional

try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
    _PSYCOPG2_AVAILABLE = True
except Exception:
    psycopg2 = None  # type: ignore
    RealDictCursor = None  # type: ignore
    _PSYCOPG2_AVAILABLE = False

from rax.embed.filters import validate_and_normalize_filters

logger = logging.getLogger(__name__)


def search_similar_chunks(
    db_connection_string: str | None,
    query_embedding: List[float],
    query_text: str,
    limit: int = 5,
    filters: Optional[Dict[str, Any]] = None,
    embed_dimensions: int = 4096,
) -> List[Dict[str, Any]]:
    """Vector similarity search via pgvector cosine distance."""
    normalized_filters = validate_and_normalize_filters(filters)

    if not db_connection_string or not _PSYCOPG2_AVAILABLE:
        logger.warning("No DB connection — cannot search")
        return []

    where_conditions = []
    filter_params = []

    if normalized_filters:
        if "projekt_name" in normalized_filters:
            where_conditions.append("projekt_name = %s")
            filter_params.append(normalized_filters["projekt_name"])
        if "bieter_name" in normalized_filters:
            where_conditions.append("bieter_name = %s")
            filter_params.append(normalized_filters["bieter_name"])
        if "parser_name" in normalized_filters:
            where_conditions.append("parser_name = %s")
            filter_params.append(normalized_filters["parser_name"])
        if "document_name" in normalized_filters:
            where_conditions.append("document_name = %s")
            filter_params.append(normalized_filters["document_name"])
        if "document_type" in normalized_filters:
            where_conditions.append("document_type = %s")
            filter_params.append(normalized_filters["document_type"])
        if "scope" in normalized_filters:
            if normalized_filters["scope"] == "projekt":
                where_conditions.append("bieter_name IS NULL")
            elif normalized_filters["scope"] == "bieter":
                where_conditions.append("bieter_name IS NOT NULL")

    where_clause = "WHERE " + " AND ".join(where_conditions) if where_conditions else ""

    embedding_str = '[' + ','.join(map(str, query_embedding)) + ']'

    query = f"""
        SELECT 
            chunk_id, projekt_name, bieter_name, document_name, 
            document_type, parser_name, heading, heading_level, content, metadata,
            1 - (embedding <=> %s::vector) as similarity
        FROM document_embeddings
        {where_clause}
        ORDER BY embedding <=> %s::vector
        LIMIT %s;
    """

    params = [embedding_str] + filter_params + [embedding_str, limit]

    with psycopg2.connect(db_connection_string) as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, params)
            results = [dict(row) for row in cur.fetchall()]

    if results:
        top = ", ".join(
            f"{r.get('similarity', 0.0):.3f} [{(r.get('heading') or 'n/a')[:40]}]"
            for r in results[:3]
        )
        avg = sum(r.get("similarity", 0.0) for r in results) / len(results)
        logger.info(f"Vector search: {len(results)} rows, avg_sim={avg:.3f}. top: {top}")

    return results


def hybrid_search_chunks(
    db_connection_string: str | None,
    query_embedding: List[float],
    query_text: str,
    limit: int = 8,
    filters: Optional[Dict[str, Any]] = None,
    vector_weight: float = 0.5,
    keyword_weight: float = 0.5,
) -> List[Dict[str, Any]]:
    """Hybrid search: vector cosine + BM25 tsvector with RRF fusion."""
    normalized_filters = validate_and_normalize_filters(filters)

    if not db_connection_string or not _PSYCOPG2_AVAILABLE:
        logger.warning("No DB — falling back to vector-only")
        return search_similar_chunks(
            db_connection_string, query_embedding, query_text, limit, filters)

    try:
        from rax.rag.hybrid import hybrid_search

        logger.info(
            f"Hybrid search: query='{query_text[:60]}', vw={vector_weight}, kw={keyword_weight}, limit={limit}"
        )

        results = hybrid_search(
            db_connection_string=db_connection_string,
            query_embedding=query_embedding,
            query_text=query_text,
            limit=limit,
            filters=normalized_filters,
            vector_weight=vector_weight,
            keyword_weight=keyword_weight,
        )

        logger.info(f"Hybrid search returned {len(results)} results")
        return results

    except Exception as e:
        logger.warning(f"Hybrid search failed, falling back to vector-only: {e}")
        return search_similar_chunks(
            db_connection_string, query_embedding, query_text, limit, filters)


def local_search_fallback(
    query_text: str, limit: int,
    filters: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Naive search in local tschanks.json when DB is unavailable."""
    try:
        base_dir = os.path.dirname(__file__)
        candidates = [
            os.path.join(base_dir, "tschanks.json"),
            os.path.join(base_dir, os.pardir, "tschanks.json"),
        ]
        local_file = next((p for p in candidates if os.path.exists(p)), None)
        if not local_file:
            return []

        with open(local_file, 'r', encoding='utf-8') as f:
            data = json.load(f)

        chunks = data.get('chunks', [])
        metadata = data.get('metadata', {})
        normalized_filters = validate_and_normalize_filters(filters)

        if normalized_filters:
            filtered = []
            for c in chunks:
                projekt_name = metadata.get("projektname") or metadata.get("projekt_name")
                bieter_name = metadata.get("bietername")
                doc_name = metadata.get("document_name", "")

                match = True
                if "projekt_name" in normalized_filters and projekt_name != normalized_filters["projekt_name"]:
                    match = False
                if "bieter_name" in normalized_filters and bieter_name != normalized_filters["bieter_name"]:
                    match = False
                if "document_name" in normalized_filters and doc_name != normalized_filters["document_name"]:
                    match = False
                if match:
                    filtered.append(c)
            chunks = filtered

        q = query_text.lower()
        scored = []
        for c in chunks:
            text = (c.get('content') or '').lower()
            score = 0.0
            if q in text:
                score += 0.7
            overlap = len(set(q.split()) & set(text.split()))
            score += min(0.3, overlap * 0.05)
            scored.append((score, c))

        scored.sort(key=lambda x: -x[0])
        return [
            {
                'chunk_id': c.get('chunk_id'),
                'heading': c.get('heading'),
                'heading_level': c.get('heading_level'),
                'content': c.get('content', ''),
                'similarity': float(s),
            }
            for s, c in scored[:limit]
        ]
    except Exception as e:
        logger.error(f"Local fallback search failed: {e}")
        return []
