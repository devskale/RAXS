# Indexing

## IndexManager

Central interface for index lifecycle operations:

```python
from rax.index.manager import IndexManager
mgr = IndexManager()
```

### Status

```python
mgr.status_summary()          # overview of indexed collections
mgr.status("bvergg_2018")     # detailed: indexed vs pending files
mgr.contextualization_stats() # per-project: {total, contextualized, raw}
```

### Index operations

```python
mgr.index_project("bvergg_2018")     # index new files only (skips already-indexed)
mgr.index_all()                      # all projects

mgr.reindex_project("bvergg_2018")   # delete + full reindex
mgr.reindex_all()

mgr.update_project("bvergg_2018")    # index only new files
mgr.update_all()
```

### Delete

```python
mgr.delete_project("bvergg_2018")                   # remove entire project from DB
mgr.delete_bidder("sample_tender", "Bidder A")      # remove one anonymized entity
mgr.delete_document("bvergg_2018", "BVergG_2018.pdf")  # remove one document
```

### Background execution & maintenance

```python
job = mgr.index_all_bg()
job.is_alive()
job.join()

mgr.fix_context("bvergg_2018")  # re-contextualize raw chunks (contextualized=FALSE)
mgr.fix_context_failed()        # retry failed contextualizations
mgr.refresh_tsvector()          # fill NULL content_tsvector columns
mgr.vacuum()                    # VACUUM ANALYZE
```

## Chunking Pipeline

`chunk_document(identifier, output_path)` processes a document:

1. **Parse**: Read markdown/PDF content
2. **Split**: Markdown heading-based splitting via `langchain_text_splitters` (H1–H6)
3. **Contextualize**: Optional LLM-generated 50–100 token German context prefix
4. **Backward-merge**: Chunks <40 tokens merge into the previous chunk
5. **Re-split**: Chunks >800 tokens split via `RecursiveCharacterTextSplitter`
6. **Filter**: TOC chunks (`Inhaltsverzeichnis`) and chunks <20 tokens are dropped

## Contextualization

Each chunk can receive an LLM-generated German context prefix before embedding (Anthropic Contextual Retrieval):

```
Raw chunk:      "(1) Die Stillhaltefrist beträgt bei Übermittlung auf elektronischem Weg zehn Tage."
Contextualized: "BVergG 2018, § 144 — Regelung zur Stillhaltefrist nach Bekanntgabe der Zuschlagsentscheidung.\n
                 (1) Die Stillhaltefrist beträgt bei Übermittlung auf elektronischem Weg zehn Tage."
```

### OCR correction side effect

On scanned PDFs, contextualization provides an emergent benefit: the LLM reads OCR-mangled text (e.g., `Geschäftszahl` → `Geschatzahl!`) and writes the correctly spelled term into the context prefix. Because PostgreSQL `tsvector` indexes prefix + body, BM25 recovers matches that raw OCR text would miss.

## Rate Limiting

`rax/rate_limit.py` provides a thread-safe sliding-window limiter (`RateLimiter`) to protect external APIs from 429 bursts:
- `tu_wait(n=1)` reserves slots before API calls
- `tu_wait(n=2)` / `tu_wait(n=3)` pre-reserve paired/triple slots (contextualize + embed, or embed + synthesize + judge)

## Environment

Configure in `.env.local` (see `.env.example`):

| Variable | Purpose |
|---|---|
| `RAX_DB_HOST`, `RAX_DB_PORT`, `RAX_DB_USER`, `RAX_DB_NAME`, `RAX_DB_PASSWORD` | PostgreSQL + pgvector connection |
| `RAX_LLM_BASE_URL` | OpenAI-compatible endpoint (default: `http://localhost:11434/v1`) |
| `RAX_LLM_API_KEY` | API key (optional for local Ollama) |
| `RAX_LLM_MODEL` | Default synthesis/contextualization model |
| `RAX_EMBED_MODEL` | Default embedding model |
