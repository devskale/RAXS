# TODO / Roadmap

## Ingestion (Public Austrian Legal Texts)
- [ ] Add standalone local Markdown / PDF / RIS XML ingestion (decouple `tschanker.py` & `manager.py` from optional external `ofs` package)
- [ ] Fetch & index public Austrian procurement statutes from RIS (BVergG 2018, BVergGKonz 2018, BVergGVS 2012, Schwellenwerteverordnung)
- [ ] Add anonymized/synthetic tender procedure corpus for reproducible end-to-end tests

## Retrieval & SOTA Upgrades
- [ ] **Cross-encoder / Neural Reranking** after RRF fusion (e.g. `bge-reranker-v2-m3`, `jina-reranker-v2/v3`, `qwen3-reranker`)
- [ ] **Embedding benchmarks** comparing `jina-embeddings-v2-base-de`, `jina-embeddings-v3`, `bge-m3`, and `qwen3-embedding` on Austrian legal text
- [ ] **Hierarchical / Parent-Child Chunking** preserving § / Abschnitt / Absatz breadcrumbs for Austrian statutes
- [ ] **Table-aware chunking** for threshold tables (Schwellenwerte) and anonymized price sheets
- [ ] **Multi-signal RRF weight tuning** against public legal benchmark suites

## Prompts & Evaluation
- [ ] Unify all prompts (contextualization, expansion, synthesis, judge) in German
- [ ] Expand `tests/example_legal_benchmark.json` into a comprehensive BVergG 2018 evaluation suite (including negative/unanswerable questions and cross-paragraph legal reasoning)
- [ ] Add MCP server interface for agentic multi-hop retrieval
