# AGENTS.md — RAX

> Hybrid RAG workbench for Austrian legal texts (e.g., BVergG 2018, RIS) and anonymized procurement documents.
> Public repo: **never commit real bidder data, non-public tender documents, credentials, or internal hostnames.**

## Quick Reference

```bash
# Setup
cp .env.example .env.local       # configure local DB + OpenAI-compatible LLM/embed endpoint
uv sync                          # install dependencies

# CLI
uv run rax status                           # overview of indexed collections
uv run rax status "bvergg_2018"             # detailed per-project status
uv run rax reindex "bvergg_2018"            # delete + full reindex
uv run rax contextualize "bvergg_2018"      # prepend LLM context to chunks
uv run rax delete "bvergg_2018"             # remove collection from DB
uv run rax vacuum                           # VACUUM ANALYZE

# RAG query
uv run python ragask.py -q "Schwellenwerte Oberschwellenbereich" -f "bvergg_2018"
uv run python ragask.py -q "Betriebshaftpflichtversicherung" --show 200

# Benchmarks
uv run python tests/run_benchmark.py tests/example_legal_benchmark.json --judge
```

## Architecture

```
                  ┌──────────────────────────────────────────┐
                  │              IndexManager                 │
                  │  index / reindex / update / delete / bg  │
                  └──────┬──────────────────────┬────────────┘
                         │                      │
            ┌────────────▼──────────┐  ┌────────▼─────────┐
            │  tschanker.py         │  │  embadder.py      │
            │  chunk_document()     │  │  EmbeddingGenerator│
            │  ├─ markdown headings │  │  ├─ embed         │
            │  ├─ re-split ≥800 tok │  │  ├─ store (pg)    │
            │  └─ filter (TOC/min)  │  │  └─ search        │
            └───────────────────────┘  └──────────────────┘
                         │                      │
              ┌──────────▼──────────────────────▼──────────┐
              │         PostgreSQL + pgvector              │
              │  document_embeddings                        │
              │  ├─ embedding vector HNSW index            │
              │  ├─ content_tsvector (German BM25)          │
              │  └─ metadata (project, scope, heading…)    │
              └─────────────────────────────────────────────┘
                         │
              ┌──────────▼──────────────────────────────────┐
              │  hybrid.py — search pipeline                │
              │  ├─ vector (pgvector cosine)                │
              │  ├─ BM25 (websearch_to_tsquery, OR mode)    │
              │  ├─ RRF fusion                              │
              │  ├─ query expansion (lex/vec/hyde via LLM)  │
              │  └─ synthesis (LLM + legal glossary)        │
              └─────────────────────────────────────────────┘
```

## Package Structure

```
rax/
├── chunk/
│   └── tschanker.py      # heading-aware markdown chunker (max 800 tokens)
├── embed/
│   ├── embadder.py       # EmbeddingGenerator — embed, store, search
│   ├── filters.py        # metadata/scope filter normalization
│   ├── search.py         # vector & local similarity search
│   └── storage.py        # pgvector schema, HNSW & tsvector persistence
├── index/
│   └── manager.py        # IndexManager — index/reindex/update/delete/bg
├── rag/
│   ├── hybrid.py         # hybrid_search() + expanded_hybrid_search() (RRF)
│   ├── expansion.py      # expand_query() — lex/vec/hyde variants
│   ├── contextual.py     # generate_chunk_context() — German chunk context
│   └── synthesis.py      # RAGSynthesizer — grounded LLM answer + glossary
├── llm.py                # OpenAI-compatible httpx client (env-configured)
├── cli.py                # CLI entry point (`rax`)
├── config.py             # config.yaml + .env.local resolver
└── rate_limit.py         # sliding-window rate limiter

config/
└── legal_glossary.yaml   # Austrian procurement legal terms injected into synthesis
```

## Environment

Configure in `.env.local` (gitignored; see `.env.example`):

```bash
RAX_DB_HOST=localhost
RAX_DB_PORT=5432
RAX_DB_USER=rax
RAX_DB_NAME=rax
RAX_DB_PASSWORD=changeme

RAX_LLM_BASE_URL=http://localhost:11434/v1
RAX_LLM_API_KEY=
RAX_LLM_MODEL=gemma3:4b
RAX_EMBED_MODEL=jina/jina-embeddings-v2-base-de:latest
```

## Notes

- Keep all corpora in this public repo restricted to public Austrian legal texts (e.g., RIS / BVergG 2018) and anonymized/synthetic tender texts.
- Never hardcode passwords, API keys, internal hostnames, or real company data.
- `ofs` integration in `tschanker.py` / `manager.py` is optional for custom document stores; standalone local Markdown/RIS ingestion is next on the roadmap (see `TODO.md`).
