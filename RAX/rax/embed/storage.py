"""Database schema, storage, and migrations for document_embeddings."""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

try:
    import psycopg2
    _PSYCOPG2_AVAILABLE = True
except Exception:
    psycopg2 = None  # type: ignore
    _PSYCOPG2_AVAILABLE = False

from rax.embed.filters import determine_document_type

logger = logging.getLogger(__name__)


def setup_database(db_connection_string: str, embedding_dimensions: int, reset: bool = False) -> None:
    """Create tables, indexes, and run migrations."""
    if not _PSYCOPG2_AVAILABLE:
        raise RuntimeError("psycopg2 not installed")

    with psycopg2.connect(db_connection_string) as conn:
        with conn.cursor() as cur:
            cur.execute("CREATE EXTENSION IF NOT EXISTS vector;")

            if reset:
                cur.execute("DROP TABLE IF EXISTS document_embeddings CASCADE;")
                logger.info("Dropped existing document_embeddings table")

            cur.execute(f"""
                CREATE TABLE IF NOT EXISTS document_embeddings (
                    id SERIAL PRIMARY KEY,
                    chunk_id INTEGER NOT NULL,
                    projekt_name VARCHAR(255) NOT NULL,
                    bieter_name VARCHAR(255),
                    document_name VARCHAR(255) NOT NULL,
                    document_type VARCHAR(50),
                    parser_name VARCHAR(100) NOT NULL,
                    heading TEXT,
                    heading_level INTEGER,
                    chunk_size INTEGER,
                    token_count INTEGER,
                    content TEXT NOT NULL,
                    metadata JSONB,
                    embedding vector({embedding_dimensions}),
                    content_tsvector TSVECTOR,
                    contextualized BOOLEAN DEFAULT FALSE,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(projekt_name, document_name, chunk_id)
                );
            """)

            _run_migrations(cur)

            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_embeddings_metadata 
                ON document_embeddings (projekt_name, bieter_name, document_name, parser_name);
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_embeddings_filters 
                ON document_embeddings (projekt_name, document_type, bieter_name);
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_embeddings_document 
                ON document_embeddings (document_name, document_type);
            """)

            conn.commit()
            logger.info("Database setup completed successfully")


def _run_migrations(cursor) -> None:
    """Add missing columns and resize embedding dimensions."""
    try:
        cursor.execute("""
            SELECT column_name FROM information_schema.columns 
            WHERE table_name = 'document_embeddings' AND column_name = 'document_type';
        """)
        if not cursor.fetchone():
            cursor.execute("ALTER TABLE document_embeddings ADD COLUMN document_type VARCHAR(50);")
            cursor.execute("""
                UPDATE document_embeddings SET document_type = CASE 
                    WHEN LOWER(document_name) LIKE '%ausschreibung%' OR LOWER(document_name) LIKE '%tender%' THEN 'ausschreibung'
                    WHEN LOWER(document_name) LIKE '%angebot%' OR LOWER(document_name) LIKE '%bid%' THEN 'bieter'
                    ELSE 'unknown'
                END WHERE document_type IS NULL;
            """)
            logger.info("Added document_type column")

        cursor.execute("""
            SELECT column_name FROM information_schema.columns 
            WHERE table_name = 'document_embeddings' AND column_name = 'contextualized';
        """)
        if not cursor.fetchone():
            cursor.execute("ALTER TABLE document_embeddings ADD COLUMN contextualized BOOLEAN DEFAULT FALSE;")
            logger.info("Added contextualized column")
    except Exception as e:
        logger.warning(f"Migration failed (non-critical): {e}")


def resize_embedding_column(db_connection_string: str, new_dims: int) -> None:
    """Resize the embedding column to new dimensions. Clears all data."""
    if not _PSYCOPG2_AVAILABLE:
        raise RuntimeError("psycopg2 not installed")
    with psycopg2.connect(db_connection_string) as conn:
        with conn.cursor() as cur:
            cur.execute("DROP INDEX IF EXISTS idx_embedding_cosine")
            cur.execute("DELETE FROM document_embeddings")
            cur.execute(f"ALTER TABLE document_embeddings ALTER COLUMN embedding TYPE vector({new_dims})")
            conn.commit()
            logger.info(f"Resized embedding column to {new_dims}D, cleared data")


def store_embedding(
    db_connection_string: str,
    chunk_data: Dict[str, Any],
    embedding: List[float],
    metadata: Dict[str, Any],
) -> None:
    """Store a single chunk embedding in the database (upsert)."""
    if not _PSYCOPG2_AVAILABLE:
        return
    try:
        document_type = determine_document_type(metadata)
        with psycopg2.connect(db_connection_string) as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    INSERT INTO document_embeddings (
                        chunk_id, projekt_name, bieter_name, document_name, 
                        document_type, parser_name, heading, heading_level, chunk_size, 
                        token_count, content, metadata, embedding, content_tsvector, contextualized
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        to_tsvector('german', COALESCE(%s, '') || ' ' || COALESCE(%s, '')), %s
                    )
                    ON CONFLICT (projekt_name, document_name, chunk_id) 
                    DO UPDATE SET
                        embedding = EXCLUDED.embedding,
                        content = EXCLUDED.content,
                        metadata = EXCLUDED.metadata,
                        document_type = EXCLUDED.document_type,
                        content_tsvector = EXCLUDED.content_tsvector,
                        contextualized = EXCLUDED.contextualized,
                        created_at = CURRENT_TIMESTAMP;
                """, (
                    chunk_data["chunk_id"],
                    metadata.get("projektname") or metadata.get("projekt_name"),
                    metadata.get("bietername") or None,
                    metadata["document_name"],
                    document_type,
                    metadata["parser_name"],
                    chunk_data["heading"],
                    chunk_data["heading_level"],
                    chunk_data["size"],
                    chunk_data["tokens"],
                    chunk_data["content"],
                    json.dumps(chunk_data["metadata"]),
                    embedding,
                    chunk_data["heading"],
                    chunk_data["content"],
                    chunk_data.get("contextualized", False),
                ))
                conn.commit()
    except Exception as e:
        logger.warning(f"Failed to store embedding: {e}")


def delete_document_embeddings(
    db_connection_string: str,
    projekt_name: str,
    document_name: str,
    bieter_name: Optional[str] = None,
) -> int:
    """Delete all embeddings for a document. Returns count deleted."""
    if not _PSYCOPG2_AVAILABLE:
        return 0
    with psycopg2.connect(db_connection_string) as conn:
        with conn.cursor() as cur:
            if bieter_name:
                cur.execute(
                    "SELECT COUNT(*) FROM document_embeddings WHERE projekt_name = %s AND document_name = %s AND bieter_name = %s",
                    (projekt_name, document_name, bieter_name))
                count = cur.fetchone()[0]
                cur.execute(
                    "DELETE FROM document_embeddings WHERE projekt_name = %s AND document_name = %s AND bieter_name = %s",
                    (projekt_name, document_name, bieter_name))
                logger.info(f"Deleted {count} embeddings for bidder doc '{bieter_name}/{document_name}'")
            else:
                cur.execute(
                    "SELECT COUNT(*) FROM document_embeddings WHERE projekt_name = %s AND document_name = %s AND bieter_name IS NULL",
                    (projekt_name, document_name))
                count = cur.fetchone()[0]
                cur.execute(
                    "DELETE FROM document_embeddings WHERE projekt_name = %s AND document_name = %s AND bieter_name IS NULL",
                    (projekt_name, document_name))
                logger.info(f"Deleted {count} embeddings for projekt doc '{document_name}'")
            conn.commit()
            return count
