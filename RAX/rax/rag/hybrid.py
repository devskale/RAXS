"""
Hybrid search: vector similarity + BM25 keyword matching via tsvector (German).

Architecture:
    Search Query
        │
        ├─► Vector Search (pgvector cosine) ──┐
        │                                      ├─► RRF Fusion ──► Results
        └─► BM25 Keyword (tsvector german) ───┘

Uses PostgreSQL tsvector with 'german' config for proper stemming.
Fusion via Reciprocal Rank Fusion (RRF): score = Σ weight/(k + rank_i)
"""
from __future__ import annotations

import logging
from typing import List, Dict, Any, Optional

try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
    _PSYCOPG2_AVAILABLE = True
except Exception:
    _PSYCOPG2_AVAILABLE = False

logger = logging.getLogger(__name__)

# RRF constant (standard value from Cormack et al.)
RRF_K = 60

# PostgreSQL text search config — German stemming
TS_CONFIG = "german"


def hybrid_search(
    db_connection_string: str,
    query_embedding: List[float],
    query_text: str,
    limit: int = 8,
    filters: Optional[Dict[str, Any]] = None,
    vector_weight: float = 0.5,
    keyword_weight: float = 0.5,
    candidate_multiplier: int = 3,
) -> List[Dict[str, Any]]:
    """
    Hybrid search: vector similarity + BM25 keyword via tsvector.

    Uses a single SQL query with CTEs:
      1. vector_hits: top N by cosine distance (pgvector)
      2. keyword_hits: top N by ts_rank_cd (PostgreSQL BM25)
      3. fused: RRF merge of both hit sets

    Requires `content_tsvector` column (populated with to_tsvector('german', heading || ' ' || content)).
    """
    if not _PSYCOPG2_AVAILABLE:
        raise RuntimeError("psycopg2 required for hybrid search")

    # Normalize weights
    total_w = vector_weight + keyword_weight
    if total_w > 0:
        vector_weight /= total_w
        keyword_weight /= total_w

    fetch_limit = limit * candidate_multiplier
    embedding_str = '[' + ','.join(map(str, query_embedding)) + ']'

    # Build filter fragments
    filter_clauses: List[str] = []
    filter_params: List[Any] = []

    if filters:
        for col in ["projekt_name", "bieter_name", "document_name", "document_type"]:
            if col in filters:
                filter_clauses.append(f"{col} = %s")
                filter_params.append(filters[col])
        # scope filter: 'projekt' = bieter_name IS NULL, 'bieter' = IS NOT NULL
        scope = filters.get("scope")
        if scope == "projekt":
            filter_clauses.append("bieter_name IS NULL")
        elif scope == "bieter":
            filter_clauses.append("bieter_name IS NOT NULL")

    where_sql = ("WHERE " + " AND ".join(filter_clauses)) if filter_clauses else ""
    # keyword CTE needs WHERE even when no filters (tsvector match is first condition)
    kw_where = ("WHERE " + " AND ".join(filter_clauses) + " AND") if filter_clauses else "WHERE"

    sql = f"""
    WITH vector_hits AS (
        SELECT
            id,
            ROW_NUMBER() OVER (ORDER BY embedding <=> %s::vector) AS vector_rank,
            1 - (embedding <=> %s::vector) AS similarity
        FROM document_embeddings
        {where_sql}
        ORDER BY embedding <=> %s::vector
        LIMIT %s
    ),
    keyword_hits AS (
        SELECT
            id,
            ROW_NUMBER() OVER (ORDER BY ts_rank_cd(content_tsvector, websearch_to_tsquery('{TS_CONFIG}', %s)) DESC) AS keyword_rank,
            ts_rank_cd(content_tsvector, websearch_to_tsquery('{TS_CONFIG}', %s)) AS text_similarity
        FROM document_embeddings
        {kw_where} content_tsvector @@ websearch_to_tsquery('{TS_CONFIG}', %s)
        LIMIT %s
    ),
    fused AS (
        SELECT
            e.id,
            e.chunk_id,
            e.projekt_name,
            e.bieter_name,
            e.document_name,
            e.document_type,
            e.parser_name,
            e.heading,
            e.heading_level,
            e.content,
            e.metadata,
            COALESCE(v.similarity, 0) AS similarity,
            COALESCE(k.text_similarity, 0) AS text_similarity,
            COALESCE(v.vector_rank, 9999) AS vector_rank,
            COALESCE(k.keyword_rank, 9999) AS keyword_rank,
            (
                %s * (1.0 / ({RRF_K} + COALESCE(v.vector_rank, 9999))) +
                %s * (1.0 / ({RRF_K} + COALESCE(k.keyword_rank, 9999)))
            ) AS hybrid_score
        FROM document_embeddings e
        LEFT JOIN vector_hits v ON e.id = v.id
        LEFT JOIN keyword_hits k ON e.id = k.id
        WHERE v.id IS NOT NULL OR k.id IS NOT NULL
    )
    SELECT * FROM fused
    ORDER BY hybrid_score DESC
    LIMIT %s;
    """

    # Params order:
    # vector_hits: emb, emb, <filter_params>, emb, fetch_limit
    # keyword_hits: query, query, <filter_params>, query, fetch_limit
    # fused: vector_weight, keyword_weight, limit
    params = (
        [embedding_str, embedding_str]
        + filter_params
        + [embedding_str, fetch_limit]
        + [query_text, query_text]
        + filter_params
        + [query_text, fetch_limit]
        + [vector_weight, keyword_weight, limit]
    )

    try:
        with psycopg2.connect(db_connection_string) as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(sql, params)
                results = cur.fetchall()

        output = []
        for row in results:
            d = dict(row)
            d["content_preview"] = (d.get("content", "")[:200] + "...") if len(d.get("content", "")) > 200 else d.get("content", "")
            output.append(d)

        if output:
            top = output[0]
            logger.info(
                f"Hybrid search: {len(output)} results, "
                f"top: hybrid={top.get('hybrid_score', 0):.4f} "
                f"vec={top.get('similarity', 0):.3f} bm25={top.get('text_similarity', 0):.3f} "
                f"heading={top.get('heading', '?')[:40]}"
            )

        return output

    except Exception as e:
        logger.warning(f"Hybrid search failed: {e}")
        raise


def expanded_hybrid_search(
    db_connection_string: str,
    query: str,
    limit: int = 8,
    filters: Optional[Dict[str, Any]] = None,
    vector_weight: float = 0.5,
    keyword_weight: float = 0.5,
) -> List[Dict[str, Any]]:
    """
    Full pipeline: query expansion → 3 parallel hybrid searches → RRF merge.

    1. Expand query into lex/vec/hyde variants
    2. For each variant, run hybrid_search (vector + BM25)
    3. Merge all results with a second round of RRF

    This gives up to 3×2 = 6 ranked lists fused together.
    """
    from rax.rag.expansion import expand_query
    from rax.embed.embadder import EmbeddingGenerator

    variants = expand_query(query)

    # Generate embeddings for vec and hyde variants
    gen = EmbeddingGenerator(db_connection_string)
    vec_embedding = gen._generate_embedding(variants["vec"])
    hyde_embedding = gen._generate_embedding(variants["hyde"])

    all_results: Dict[int, Dict[str, Any]] = {}  # id → merged result

    search_configs = [
        # (label, query_text, embedding, weight)
        ("vec", query, vec_embedding, 0.3),
        ("hyde", variants["hyde"], hyde_embedding, 0.3),
    ]

    # lex variant: BM25-only with OR mode (terms from expansion should be alternatives)
    lex_results = _bm25_only_search(
        db_connection_string, variants["lex"], limit=limit * 2,
        filters=filters, or_mode=True
    )
    for rank, row in enumerate(lex_results, 1):
        rid = row["id"]
        rrf_score = 0.4 / (RRF_K + rank)
        if rid in all_results:
            all_results[rid]["hybrid_score"] += rrf_score
            all_results[rid]["source_lex"] = True
        else:
            all_results[rid] = {**row, "hybrid_score": rrf_score, "source_lex": True}

    # vec and hyde: full hybrid search
    for label, query_text, embedding, weight in search_configs:
        results = hybrid_search(
            db_connection_string=db_connection_string,
            query_embedding=embedding,
            query_text=query_text,
            limit=limit * 2,
            filters=filters,
            vector_weight=vector_weight,
            keyword_weight=keyword_weight,
        )
        for rank, row in enumerate(results, 1):
            rid = row["id"]
            rrf_score = weight / (RRF_K + rank)
            if rid in all_results:
                all_results[rid]["hybrid_score"] += rrf_score
            else:
                all_results[rid] = {**row, "hybrid_score": rrf_score}

    # Final sort by accumulated RRF score
    merged = sorted(all_results.values(), key=lambda x: x.get("hybrid_score", 0), reverse=True)

    if merged:
        top = merged[0]
        logger.info(
            f"Expanded hybrid: {len(merged)} unique results, "
            f"top score={top.get('hybrid_score', 0):.4f} "
            f"heading={top.get('heading', '?')[:40]}"
        )

    return merged[:limit]


def _bm25_only_search(
    db_connection_string: str,
    query_text: str,
    limit: int = 16,
    filters: Optional[Dict[str, Any]] = None,
    or_mode: bool = False,
) -> List[Dict[str, Any]]:
    """BM25-only search using tsvector, no vector component.

    or_mode: If True, join terms with OR for broad lex matching.
    """
    if not _PSYCOPG2_AVAILABLE:
        return []

    filter_clauses: List[str] = []
    filter_params: List[Any] = []
    if filters:
        for col in ["projekt_name", "bieter_name", "document_name", "document_type"]:
            if col in filters:
                filter_clauses.append(f"{col} = %s")
                filter_params.append(filters[col])
    where_sql = ("WHERE " + " AND ".join(filter_clauses)) if filter_clauses else ""
    kw_where = ("WHERE " + " AND ".join(filter_clauses) + " AND") if filter_clauses else "WHERE"

    # For lex/OR mode: join individual terms with ' OR '
    effective_query = (" OR ".join(query_text.split())) if or_mode else query_text

    sql = f"""
    SELECT id, chunk_id, projekt_name, bieter_name, document_name, document_type,
           parser_name, heading, heading_level, content, metadata,
           ts_rank_cd(content_tsvector, websearch_to_tsquery('{TS_CONFIG}', %s)) AS text_similarity
    FROM document_embeddings
    {kw_where} content_tsvector @@ websearch_to_tsquery('{TS_CONFIG}', %s)
    ORDER BY text_similarity DESC
    LIMIT %s
    """

    try:
        with psycopg2.connect(db_connection_string) as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(sql, [effective_query] + filter_params + [effective_query, limit])
                return [dict(r) for r in cur.fetchall()]
    except Exception as e:
        logger.warning(f"BM25-only search failed: {e}")
        return []
