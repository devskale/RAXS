# RAXS

Public workspace for RAG experiments on **Austrian legal texts** (e.g., RIS / BVergG 2018) and **anonymized procurement documents**.

> **Data Policy:** This repository is strictly public. Only public Austrian legal texts, synthetic examples, and fully anonymized procedure texts belong here — **no real bidder data, no real tender submissions, and no credentials**.

## Experiments

| Directory | Description | Status |
|---|---|---|
| [`RAX/`](RAX/) | Hybrid RAG pipeline (PostgreSQL `pgvector` + German BM25 + RRF + contextual chunking + query expansion + legal glossary) | Active baseline |

## Principles

- Reproducible RAG experiments (chunking, embeddings, hybrid retrieval, reranking, evaluation)
- OpenAI-compatible LLM & embedding interfaces (local Ollama, vLLM, or cloud endpoints via `.env.local`)
- LLM-as-judge benchmarks over public Austrian legal corpora and anonymized sample procedures
