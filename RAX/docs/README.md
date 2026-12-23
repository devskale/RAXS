# RAX Documentation

### [architecture.md](architecture.md)
System architecture: data flow from ingestion → chunk → embed → store → search → synthesize. Package structure, DB schema, document type classification, key design decisions.

### [search.md](search.md)
Retrieval pipeline: hybrid search (vector + BM25 + RRF fusion), filter system and routing, query expansion (lex/vec/hyde), synthesis with legal glossary, context prefix stripping, REST API (`serve_rag.py`).

### [indexing.md](indexing.md)
Index management: `IndexManager` API, chunking pipeline (parse → split → contextualize → merge → filter), contextualization details and OCR correction side effect, rate limiting strategy, environment variables.

### [benchmark.md](benchmark.md)
Evaluation methodology: LLM-as-judge vs. keyword matching, question file format, negative (unanswerable) questions, OCR assessment, and lessons learned from RAG benchmarking.

### [limitations.md](limitations.md)
Known issues and engineering lessons: duplicate content, cross-document/multi-hop queries, contextualization cost/benefit, table parsing, negation queries, and judge non-determinism.

### [review_2026-12.md](review_2026-12.md)
Full code review (11 concrete bugs), architecture audit, and modernization plan.

### [sota_comparison_2026.md](sota_comparison_2026.md)
Head-to-head comparison of RAX against late-2026 SOTA for Austrian Legal RAG (embeddings, neural rerankers, sparse/BM25, parent-child + §-graph, DGX experiment matrix).
