# QMD vs RAX — Comparison

## tl;dr

**QMD** is a general-purpose retrieval engine (Bun/TypeScript, local-first, designed for GGUF models). **RAX** is a domain-specific RAG pipeline (Python, cloud-first, built for Austrian procurement). kontext.qmd bridges them — QMD's engine + RAX's domain, via remote API.

## Side-by-side

| | **QMD** | **RAX** |
|---|---|---|
| **Language** | TypeScript (Bun) | Python |
| **Storage** | SQLite (FTS5 + sqlite-vec) | PostgreSQL (pgvector + tsvector) |
| **Embedding** | Configurable (was GGUF, now remote API) | TU Wien API (qwen3-embedding-4b, 2560D) |
| **Search** | BM25 (FTS5) + vector (sqlite-vec) + rerank | BM25 (PostgreSQL tsvector German) + vector (pgvector) |
| **Reranking** | LLM prompt-based (was GGUF reranker, now remote) | None — relies on RRF fusion only |
| **Expansion** | LLM generates lex/vec/hyde variants | Same pattern (lex/vec/hyde via LLM) |
| **Synthesis** | ❌ No answer generation | ✅ Full synthesis via tu@gemma-4-26b (525 lines) |
| **Chunking** | Regex-based (900 tokens, 15% overlap) | Heading-based (MarkdownHeaderTextSplitter, 2000 tokens) |
| **Contextual embeddings** | ❌ | ✅ Anthropic-style (prepend chunk context via LLM) |
| **German stemming** | ❌ FTS5 has no German stemmer | ✅ PostgreSQL `german` tsvector config |
| **Legal glossary** | ❌ | ✅ `legal_glossary.yaml` (20+ procurement terms) |
| **Rate limiting** | Serialized 2.5s/call (our addition) | Sliding window 28/60s, thread-safe |
| **Caching** | ✅ LLM cache + rerank cache in SQLite | ❌ No caching |
| **MCP server** | ✅ `qmd mcp` | ❌ |
| **Fine-tuning** | ✅ Full pipeline (unsloth, GGUF export) | ❌ |
| **CLI** | ✅ Full TUI (search, query, embed, bench) | ❌ Library only |
| **Collections** | ✅ Named collections with contexts | ❌ Project-based via OFS path |
| **Bidder docs** | ✅ Per-bidder collections | ✅ Integrated via OFS API |
| **Parser selection** | ✅ OFS selector (our addition) | ✅ Built into OFS |
| **DB dependency** | None (single SQLite file) | Supabase/PostgreSQL required |
| **Setup** | `bun + QMD_LLM_BACKEND=openai` | Python + Supabase + OFS + credgoo |
| **Size** | ~13,700 lines TypeScript | ~3,350 lines Python |

## What QMD does better

1. **Zero-infrastructure** — single SQLite file, no Postgres, no Supabase. Copy the file, you have the index.
2. **Caching** — LLM cache and rerank cache in SQLite. Same query twice = instant second time.
3. **MCP server** — expose search to AI agents via stdio. RAX has no agent interface.
4. **Fine-tuning pipeline** — train custom models on domain data. Ready for German procurement queries.
5. **CLI/TUI** — interactive search with scores, snippets, progress bars. RAX is library-only.
6. **Collection management** — named collections with contexts, independent indexing and search.
7. **Portability** — runs on any machine with Bun. No cloud dependency.

## What RAX does better

1. **Answer synthesis** — retrieves chunks *and* generates answers with citations. QMD only retrieves.
2. **Contextual embeddings** — prepends LLM-generated context to each chunk before embedding. Fixes "orphan chunk" problem (e.g., "18.12.2025" → "Angebotsfrist: 18.12.2025").
3. **German stemming** — PostgreSQL `german` tsvector properly stems compounds. FTS5 has no German support.
4. **Legal glossary** — 20+ procurement-specific term definitions injected into synthesis prompt. Prevents confusion (Sozialversicherung ≠ Haftpflicht).
5. **Query expansion** — domain-aware expansion using procurement terminology.
6. **Supabase/pgvector** — production-grade vector DB, concurrent access, SQL queries, dashboards.
7. **OFS integration** — native Python API for document access, no file copying needed.
8. **Thread-safe rate limiting** — sliding window, multi-slot reservation, proper concurrency.
9. **Heading-based chunking** — splits on markdown headings (preserves semantic boundaries). QMD uses regex/token limits.

## What kontext.qmd has from both

From **QMD**: retrieval engine, SQLite storage, caching, MCP server, CLI, collections, fine-tuning pipeline.
From **RAX**: remote API (TU Wien), OFS parser selection, benchmark questions, legal glossary knowledge.

## What kontext.qmd is missing (from RAX)

- Answer synthesis (the biggest gap)
- Contextual embeddings (orphan chunks lose meaning)
- German stemming in FTS5
- Legal glossary injection
- Native OFS integration (currently copies files)
- Production DB (Supabase)

## When to use which

| Scenario | Use |
|---|---|
| Quick search across procurement docs | **kontext.qmd** |
| "Does this bidder have a KSV rating?" | **kontext.qmd** (retrieval) |
| "Summarize this bidder's qualifications" | **RAX** (needs synthesis) |
| Cross-bidder comparison | **RAX** (needs synthesis + domain logic) |
| Automated audit (Kriterienprüfung) | **RAX** (full pipeline) |
| Embed in agent workflow | **kontext.qmd** (MCP server) |
| Offline/portable index | **kontext.qmd** |
| Production dashboard | **RAX** (Supabase) |
| Custom model training | **QMD** (finetune/) |

## The merge path

RAX's domain features are **additive** to QMD — they don't conflict:

```
QMD (retrieval engine)
  ├── + RAX's synthesis prompt → answer generation
  ├── + RAX's contextual embeddings → better chunk meaning
  ├── + RAX's legal glossary → fewer hallucinations
  ├── + RAX's German stemming config → better BM25
  └── + RAX's benchmark questions → evaluation + fine-tuning data
```

This is the plan: extend QMD with RAX's domain knowledge, not the reverse.
