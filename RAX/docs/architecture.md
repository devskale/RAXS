# Architecture

## Data Flow

```
Document Corpus (Public Austrian Legal Texts / Anonymized Procedures)
├── bvergg_2018/
│   └── A/                          # Primary legal / procedure docs
│       └── BVergG_2018.pdf
└── sample_tender/
    ├── A/                          # Anonymized tender conditions
    │   └── AAB_anonymized.pdf
    └── B/                          # Optional anonymized sample submissions
        ├── Bidder_A/
        └── Bidder_B/
    │
    ▼
chunk_document()                    # tschanker.py
├── parse markdown / PDF
├── split by markdown headings (H1–H6)
├── contextualize (LLM generates 50–100 token German context prefix)
├── backward-merge (<40 tokens → merge into previous chunk)
├── re-split oversized chunks (>800 tokens)
└── filter (TOC chunks, <20 tokens)
    │
    ▼
EmbeddingGenerator                  # embadder.py
├── embed via OpenAI-compatible /v1/embeddings endpoint
├── determine_document_type (A/ → ausschreibung/dokument, B/ → bieter)
└── store in PostgreSQL
    │
    ▼
PostgreSQL + pgvector
document_embeddings table:
├── embedding vector(N)             # pgvector cosine similarity (HNSW)
├── content_tsvector                # to_tsvector('german', heading || ' ' || content)
├── contextualized BOOLEAN          # TRUE = LLM context prepended
├── document_type VARCHAR           # 'ausschreibung', 'bieter', 'dokument'
└── metadata (project, scope, heading, parser…)
    │
    ▼
hybrid_search()                     # hybrid.py
├── vector_hits CTE (pgvector cosine, top N)
├── keyword_hits CTE (ts_rank_cd BM25, German stemming, top N)
├── RRF fusion (k=60)
└── scope filters (projekt/bidder/document_type)
    │
    ▼
strip_context_prefix()              # synthesis.py
└── removes LLM-generated meta-description before synthesis
    │
    ▼
_synthesize_answer()                # synthesis.py
├── inject legal glossary into system prompt
└── LLM generates grounded German answer from retrieved chunks
    │
    ▼
_glossary_check()                   # synthesis.py
└── flags legal/document type confusions in the answer
```

## Package Structure

```
rax/
├── chunk/
│   └── tschanker.py      # chunk_document() — parse, split, contextualize, filter
├── embed/
│   ├── embadder.py       # EmbeddingGenerator — embed, store, search
│   ├── filters.py        # metadata/scope filter normalization
│   ├── search.py         # vector & local similarity search
│   └── storage.py        # pgvector schema & persistence
├── index/
│   └── manager.py        # IndexManager — index/reindex/update/delete/background/fix_context
├── rag/
│   ├── hybrid.py         # hybrid_search() — vector + BM25 + RRF fusion
│   ├── expansion.py      # expand_query() — lex/vec/hyde query variants
│   ├── contextual.py     # generate_chunk_context() — LLM context per chunk
│   └── synthesis.py      # RAGSynthesizer — LLM answer + glossary + context stripping
├── llm.py                # OpenAI-compatible httpx client (env-configured)
├── cli.py                # CLI entry point (`rax`)
├── config.py             # config.yaml + .env.local resolver
└── rate_limit.py         # centralized sliding-window rate limiter

config/
└── legal_glossary.yaml   # 25 Austrian procurement legal terms (injected into synthesis)

tests/
├── run_benchmark.py              # generic runner (--judge, --no-synth, --json)
├── test_search_modes.py          # vector / BM25 / hybrid side-by-side test
└── example_legal_benchmark.json  # public Austrian BVergG 2018 sample benchmark
```

## Document Type Classification

| Directory | `bietername` in metadata | `document_type` |
|---|---|---|
| `A/` (project / statute level) | `""` (empty) | `ausschreibung` if AAB/Rahmenvertrag, else `dokument` |
| `B/<entity>/` (anonymized submissions) | `"Bidder A"` | `bieter` |

## Database Schema

```sql
CREATE TABLE document_embeddings (
    id SERIAL PRIMARY KEY,
    chunk_id INTEGER NOT NULL,
    projekt_name VARCHAR(255) NOT NULL,
    bieter_name VARCHAR(255),              -- NULL for A/ (project/statute) docs
    document_name VARCHAR(255) NOT NULL,
    document_type VARCHAR(50),             -- 'ausschreibung', 'bieter', 'dokument'
    parser_name VARCHAR(100),
    heading TEXT,
    heading_level INTEGER,
    chunk_size INTEGER,
    token_count INTEGER,
    content TEXT NOT NULL,
    metadata JSONB,
    embedding vector(768),                 -- dimension matches configured embedding model
    content_tsvector TSVECTOR,             -- to_tsvector('german', heading || ' ' || content)
    contextualized BOOLEAN DEFAULT FALSE,  -- TRUE = LLM context prepended
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(projekt_name, document_name, chunk_id)
);

CREATE INDEX idx_embeddings_filters ON document_embeddings (projekt_name, document_type, bieter_name);
CREATE INDEX idx_embeddings_document ON document_embeddings (document_name, document_type);
```

## Key Decisions

| Decision | Choice | Why |
|---|---|---|
| Embedding API | OpenAI-compatible `/v1/embeddings` | Decoupled from vendor SDKs; works with Ollama, vLLM, cloud APIs |
| Default embedding | `jina/jina-embeddings-v2-base-de:latest` | 768D, German-optimized, fast, HNSW-indexable |
| Vector DB | PostgreSQL `pgvector` | Self-hosted, single SQL engine for vector + FTS |
| BM25 | PostgreSQL `tsvector('german', ...)` | Native German stemming without extra infrastructure |
| Search fusion | RRF (`k=60`) | Robust rank fusion across incompatible score scales |
| Rate limiting | Centralized sliding window | Prevents 429 bursts across concurrent indexing/eval tasks |
| Evaluation | LLM-as-judge | Semantic matching, OCR-tolerant, handles paraphrasing |
| Legal glossary | YAML config injected at synthesis | Prevents Austrian procurement concept confusion |
