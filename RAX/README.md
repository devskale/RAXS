# RAX

Hybrid RAG pipeline for **Austrian legal texts** (e.g., RIS / BVergG 2018) and **anonymized procurement procedure documents**.

> **Public Data Only:** Never index or commit real bidder submissions or non-public tender files in this repository. Use public Austrian legal texts and anonymized/synthetic sample procedures only.

## Features

- **Heading-aware Markdown chunking** (`rax/chunk/tschanker.py`, max 800 tokens, orphan merging, TOC filtering)
- **PostgreSQL + pgvector storage** (`rax/embed/storage.py`, HNSW vector index + German `tsvector` full-text index)
- **Hybrid search with RRF** (`rax/rag/hybrid.py` — cosine vector similarity + German `websearch_to_tsquery` BM25)
- **Query expansion** (`rax/rag/expansion.py` — `lex`, `vec`, and `hyde` variants)
- **Contextual chunk enrichment** (`rax/rag/contextual.py` — German Anthropic-style chunk context prepending)
- **Grounded synthesis + legal glossary** (`rax/rag/synthesis.py` + `config/legal_glossary.yaml`)
- **Benchmark harness** (`tests/run_benchmark.py` — LLM-as-judge and keyword evaluation)
- **CLI & FastAPI Web UI** (`rax`, `ragask.py`, `vekty.py`, `serve_rag.py`)

## Quickstart

1. Start PostgreSQL with `pgvector` and an OpenAI-compatible LLM/embedding server (e.g., Ollama).
2. Configure environment variables:

```bash
cp .env.example .env.local
# Edit .env.local with your local DB and LLM settings
```

3. Install dependencies:

```bash
uv sync
```

4. Query or run the Web UI:

```bash
uv run rax status
uv run python ragask.py -q "Welche Schwellenwerte gelten im Oberschwellenbereich?" -f "bvergg_2018"
uv run python serve_rag.py  # http://localhost:8000
```

## Documentation

- [docs/README.md](docs/README.md) — Documentation index
- [docs/architecture.md](docs/architecture.md) — System architecture
- [docs/indexing.md](docs/indexing.md) — Chunking, indexing & contextualization
- [docs/search.md](docs/search.md) — Hybrid search, scopes & query expansion
- [docs/benchmark.md](docs/benchmark.md) — Benchmark methodology & runner
- [docs/limitations.md](docs/limitations.md) — Known limitations & improvement areas
