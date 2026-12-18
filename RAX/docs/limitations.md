# Known Limitations & Engineering Lessons

## Duplicate content across collections
Indexing overlapping documents across multiple collections wastes embedding budget and dilutes ranking (identical chunks compete with themselves).
**Fix**: Content-hash deduplication at index time.

## No multi-hop / cross-document comparison
Single-shot retrieval struggles with comparative or aggregation questions (e.g., comparing clauses across statutes or aggregating counts across anonymized submissions).
**Fix**: Multi-hop / agentic retrieval (retrieve → extract → re-query → synthesize) or structured extraction.

## Contextualization: modest retrieval gain vs. indexing cost
On dense well-structured documents, most retrieval gains come from BM25 + query expansion rather than chunk contextualization alone. Contextualization doubles LLM/API calls during indexing, though it remains useful for orphan chunks (short paragraphs without self-contained headings) and OCR spelling normalization.

## No incremental file-hash update detection
`index_project()` checks whether a filename already has chunks, so re-parsed or updated versions of the same document require an explicit reindex.
**Fix**: Store content SHA-256 in metadata and reindex only changed files.

## Complex tables parse poorly
PDF tables (e.g., threshold tables, fee schedules, anonymized price sheets) lose row/column alignment during standard PDF-to-Markdown parsing.
**Fix**: Table-aware parsing and chunking that preserves headers per row/slice.

## Negation queries
Queries asking what is *missing* or *excluded* ("Welche Nachweise fehlen?") cannot be solved reliably by similarity search alone because both vector and BM25 search retrieve documents mentioning the queried term positively.
**Fix**: Query rewriting to metadata filters or explicit document-inventory checks.

## LLM-as-judge non-determinism
Even at `temperature=0.0`, LLM judges exhibit ~5% variance on borderline answers across runs.
**Fix**: Multi-run majority voting or stricter structured rubrics.

## No cross-encoder reranker yet
RRF fuses vector and BM25 ranks without inspecting full query-chunk interaction. Adding a neural reranker (`bge-reranker-v2-m3`, `jina-reranker-v2/v3`, `qwen3-reranker`) after RRF is a high-priority SOTA upgrade.

## No access control
All queries share one table without per-user ACLs — intended as a local/single-tenant research workbench.
