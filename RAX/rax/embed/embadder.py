"""EmbeddingGenerator — thin orchestrator that delegates to focused modules.

Public API (what external code uses):
    EmbeddingGenerator(embedding_model)  # db_connection_string auto-resolved
        .hybrid_search_chunks(query, limit, filters, vector_weight, keyword_weight)
        .search_similar_chunks(query, limit, filters)
        .process_chunk(chunk_data, metadata)
        .process_chunks_file(json_file_path, progress_callback)

    validate_and_normalize_filters(filters) -> dict
"""

from __future__ import annotations

import json
import os
import time
import logging
from typing import Any, Dict, List, Optional

try:
    import psycopg2
    _PSYCOPG2_AVAILABLE = True
except Exception:
    psycopg2 = None  # type: ignore
    _PSYCOPG2_AVAILABLE = False

from rax.config import get, get_db_connection_string
from rax import llm as _llm
from rax.embed.filters import validate_and_normalize_filters, create_filter_from_query
from rax.embed.search import (
    search_similar_chunks, hybrid_search_chunks, local_search_fallback,
)
from rax.embed.storage import (
    setup_database, store_embedding, delete_document_embeddings,
)

# Re-exports for backward compatibility
__all__ = [
    "EmbeddingGenerator",
    "validate_and_normalize_filters", "create_filter_from_query",
]

DEFAULT_EMBEDDING_MODEL = "jina/jina-embeddings-v2-base-de:latest"

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


class EmbeddingGenerator:
    """Generate embeddings, store in pgvector, search via hybrid/vector/local."""

    # Known models → dimensions
    MODEL_DIMS = {
        "jina/jina-embeddings-v2-base-de:latest": 768,
        "qwen3-embedding-4b": 2560,
        "nomic-embed-text-v2-moe:latest": 768,
        "bge-m3:latest": 1024,
        "embeddinggemma:latest": 768,
        "qwen3-embedding:0.6b": 1024,
    }

    def __init__(self, db_connection_string: Optional[str] = None, embedding_model: Optional[str] = None):
        self.db_connection_string = db_connection_string or get_db_connection_string()
        self.last_request_time = 0

        # Resolve model: config.yaml → env → default
        if embedding_model:
            self.embedding_model = embedding_model
        else:
            self.embedding_model = get("embedding.default_model", DEFAULT_EMBEDDING_MODEL)

        self.embedding_dimensions = self.MODEL_DIMS.get(self.embedding_model, 768)
        logger.info(f"Embedding model: {self.embedding_model} ({self.embedding_dimensions}D)")

        # Setup DB
        if self.db_connection_string and _PSYCOPG2_AVAILABLE:
            try:
                setup_database(self.db_connection_string, self.embedding_dimensions)
            except Exception as e:
                logger.warning(f"Database setup skipped: {e}")



    # ------------------------------------------------------------------
    # Embedding generation
    # ------------------------------------------------------------------

    def _generate_embedding(self, text: str, _skip_rate_limit: bool = False) -> List[float]:
        """Generate embedding via configured OpenAI-compatible endpoint with retry."""
        max_retries = 5
        base_delay = 3.0

        from rax.rate_limit import tu_wait

        for attempt in range(max_retries):
            try:
                if not _skip_rate_limit or attempt > 0:
                    tu_wait()
                    _skip_rate_limit = False

                return _llm.embed(text, model=self.embedding_model)

            except Exception as e:
                if attempt < max_retries - 1:
                    delay = base_delay * (2 ** attempt)
                    logger.warning(f"Embedding failed ({attempt + 1}/{max_retries}): {e}, retry in {delay:.1f}s")
                    time.sleep(delay)
                    continue
                else:
                    raise

        raise RuntimeError(f"Failed to generate embedding after {max_retries} attempts")

    # ------------------------------------------------------------------
    # Search — delegates to rax.embed.search
    # ------------------------------------------------------------------

    def hybrid_search_chunks(self, query_text: str, limit: int = 8,
                             filters: Optional[Dict[str, Any]] = None,
                             vector_weight: float = 0.5, keyword_weight: float = 0.5) -> List[Dict[str, Any]]:
        """Hybrid search: vector + BM25 with RRF fusion."""
        try:
            query_embedding = self._generate_embedding(query_text)
            return hybrid_search_chunks(
                self.db_connection_string, query_embedding, query_text,
                limit=limit, filters=filters,
                vector_weight=vector_weight, keyword_weight=keyword_weight,
            )
        except Exception as e:
            logger.warning(f"Hybrid search failed: {e}")
            return self.search_similar_chunks(query_text, limit, filters)

    def search_similar_chunks(self, query_text: str, limit: int = 5,
                              filters: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        """Vector similarity search."""
        try:
            query_embedding = self._generate_embedding(query_text)
            results = search_similar_chunks(
                self.db_connection_string, query_embedding, query_text,
                limit=limit, filters=filters, embed_dimensions=self.embedding_dimensions,
            )
            if results:
                return results
        except Exception as e:
            logger.warning(f"Vector search failed: {e}")

        return local_search_fallback(query_text, limit, filters)

    # ------------------------------------------------------------------
    # Chunk processing — delegates to rax.embed.storage
    # ------------------------------------------------------------------

    def process_chunk(self, chunk_data: Dict[str, Any], metadata: Optional[Dict[str, Any]] = None) -> bool:
        """Process a single chunk: embed + store."""
        try:
            content = chunk_data.get("content", "")
            if not content:
                logger.warning(f"Empty content for chunk {chunk_data.get('chunk_id', '?')}")
                return False

            embedding = self._generate_embedding(content)

            if metadata is None:
                metadata = {
                    "projektname": "unknown",
                    "bietername": None,
                    "document_name": "unknown",
                    "parser_name": "tschanker",
                }

            store_embedding(self.db_connection_string, chunk_data, embedding, metadata)
            return True
        except Exception as e:
            logger.error(f"Failed to process chunk {chunk_data.get('chunk_id', '?')}: {e}")
            return False

    def process_chunks_file(self, json_file_path: str, progress_callback=None) -> int:
        """Process all chunks from a JSON file. Deletes existing embeddings first."""
        logger.info(f"Processing chunks file: {json_file_path}")

        with open(json_file_path, 'r', encoding='utf-8') as f:
            data = json.load(f)

        metadata = data["metadata"]
        chunks = data["chunks"]

        projekt_name = metadata.get("projektname") or metadata.get("projekt_name")
        document_name = metadata["document_name"]
        bieter_name = metadata.get("bietername")

        delete_document_embeddings(self.db_connection_string, projekt_name, document_name, bieter_name)

        processed = 0
        for i, chunk in enumerate(chunks):
            try:
                if progress_callback:
                    progress_callback(i + 1, len(chunks))

                embedding = self._generate_embedding(chunk["content"])
                store_embedding(self.db_connection_string, chunk, embedding, metadata)
                processed += 1
            except Exception as e:
                logger.error(f"Failed chunk {chunk.get('chunk_id', '?')}: {e}")
                continue

        logger.info(f"Processed {processed}/{len(chunks)} chunks")
        return processed


# ------------------------------------------------------------------
# Backward compat re-export
# ------------------------------------------------------------------

def load_supabase_credentials(local_file_path: str = ".local") -> str:
    """Deprecated: use get_db_connection_string() from rax.config."""
    import warnings
    warnings.warn("load_supabase_credentials is deprecated, use get_db_connection_string()", DeprecationWarning, stacklevel=2)
    return get_db_connection_string()
