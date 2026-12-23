# kontext.qmd — QMD + TU Wien API

## What we have

- QMD index: 1 AAB doc (28 chunks), Qwen3-Embedding-0.6B GGUF
- TU Wien API: gemma-4-26b + qwen3-embedding-4b (via uniinfer + credgoo)
- Rate limit: 28 calls/min shared

## The CPU problem

QMD's three local GGUF models are built for GPU:

| Component | Local model | Speed on CPU | GPU speed |
|---|---|---|---|
| Embedding | embeddinggemma-300M / Qwen3-0.6B | 5-10s | <1s |
| Expansion | qmd-query-expansion-1.7B | loops or 30s+ | ~1s |
| Reranking | qwen3-reranker-0.6b | **158s** | ~2s |

## Options

### Option A: External wrapper (Python, uses TU Wien)
- QMD does indexing + BM25 + vector search (local, fast)
- Python wrapper calls TU Wien for expansion + reranking
- No changes to QMD code
- Uses credgoo + uniinfer (already proven in RAX)

### Option B: Add TU provider to QMD (TypeScript)
- New `LlmProvider` implementation in `qmd/src/llm.ts`
- Calls TU Wien OpenAI-compatible API
- Keeps QMD's pipeline intact, just swaps backend
- More work but cleaner long-term

### Option C: Fine-tune expansion model for German
- Use QMD's `finetune/` pipeline
- Train on RAX's 89 benchmark questions
- Still needs GPU for training, model runs better on CPU
- Long-term play, not Step 1

### Option D: Skip LLM entirely, BM25 + vector fusion only
- `search` (BM25) + `vsearch` (vector) manually combined
- No expansion, no reranking
- Works now, no LLM needed
- Quality depends on how well user phrases queries

## Decision needed

Which option for the next step?
- **A** is fastest to working system (Python wrapper)
- **B** is cleanest (native QMD)
- **D** is simplest (no LLM at all)
