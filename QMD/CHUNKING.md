# kontext.qmd — Chunking Analysis

## Current Implementation

QMD uses a **scored-breakpoint regex chunker** (TypeScript, `store.ts`):

| Parameter | Value |
|---|---|
| Target chunk size | 900 tokens (~3600 chars) |
| Overlap | 15% = 135 tokens (~540 chars) |
| Break window | 200 tokens (~800 chars) |
| Strategy | `"auto"` (AST + regex) or `"regex"` |

### Algorithm

1. **Scan break points** — All candidate split positions scored by type:
   - `# Heading` (100) → `##` (90) → `###` / `` ```code``` `` (80) → `####`–`######` (70→50)
   - `---` horizontal rule (60) → blank line `\n\n` (20) → list item (5) → newline (1)
2. **Protect code fences** — Never split inside `` ``` `` blocks
3. **Find best cutoff** — For each ~3600-char boundary, search back ~800 chars for the highest-quality break point, using squared distance decay (heading far back still beats a nearby newline)
4. **Overlap** — Next chunk starts 540 chars before the cut point
5. **Token re-split** — If actual tokenization shows a chunk exceeds 900 tokens, recursively re-split it

### In practice (kontext.qmd index)

```
14 docs → 64 chunks
Embedding: tu@qwen3-embedding-4b (2560D)
```

| Document | Chars | Chunks | Avg chunk | Min–Max |
|---|---|---|---|---|
| AAB (tender) | 56,862 | 28 | 2,031 | 1,164–2,295 |
| Steuerkonto | 14,853 | 7 | 2,122 | 1,328–2,290 |
| KSV Auskunft | 14,469 | 8 | 1,809 | 735–2,278 |
| Firmenbuchauszug | 11,742 | 6 | 1,957 | 750–2,295 |
| Versicherung | 8,490 | 4 | 2,123 | 1,749–2,295 |
| Small docs (<5K) | — | 1 each | — | 424–2,378 |

---

## Observed Issues

### 1. Chunks are smaller than the 900-token target

Actual chunks average ~2,000 chars ≈ **500–670 tokens**, well under the 900-token budget.

**Cause:** The `avgCharsPerToken = 3` estimate is conservative for German text. German compounds + markdown formatting push the real ratio to ~3.5–4 chars/token. The 3600-char target (900 × 4) overshoots, producing chunks at ~3600 chars / 5–6 tokens each.

**Impact:** Smaller chunks mean more embedding calls and potentially less context per retrieval hit.

### 2. Table garbage in chunks

Chunks 1–4 of the AAB document are the table of contents — pure navigation noise (markdown table rows with page numbers). They contain no retrievable content but get full embeddings.

**Fix:** Strip TOC tables before chunking, or detect and skip navigation sections.

### 3. Mid-word splits in tables

Firmenbuchauszug chunk 0 ends mid-word in a table cell (`"...Urkunden- samm"`), chunk 1 starts with `"ECHTSFORM..."`). The 15% overlap doesn't help because the overlap region is also inside the table.

**Cause:** Breakpoint scoring treats `\n` in table cells the same as paragraph breaks. Tables should be treated as atomic units or split at row boundaries.

### 4. Tiny tail chunks

Last chunks of some docs are very small: Firmenbuchauszug chunk 5 = 750 chars, KSV chunks = 735 chars. These barely contain enough context for meaningful retrieval.

**Fix:** Merge tail chunks below a minimum threshold (e.g., 1000 chars) into the previous chunk.

### 5. YAML frontmatter embedded in chunks

The `---title: ... extractor: docling ...---` preamble is included in chunk 0 of every doc. This metadata is not content and wastes embedding dimensions.

**Status:** `store.ts` strips YAML frontmatter before indexing into FTS, but the chunker may see the raw content including frontmatter. Needs verification.

### 6. No semantic coherence

The chunker splits on character boundaries with heading preference, but doesn't understand that `§ 5.4.1 Mitarbeiteranzahl` and `§ 5.4.2 Nachweis der technischen Leistungsfähigkeit` are related subsections that should stay together or at least be linked.

---

## Comparison: QMD vs RAX Chunking

| | **QMD (kontext.qmd)** | **RAX** |
|---|---|---|
| **Strategy** | Regex/token-based, scored breakpoints | `MarkdownHeaderTextSplitter` (LangChain) |
| **Chunk size** | 900 tokens (~2000 chars actual) | 2000 tokens |
| **Overlap** | 15% (135 tokens) | Not specified |
| **Heading awareness** | Preferred breakpoints, not hard boundaries | Hard boundaries — splits only at headings |
| **Hierarchy preservation** | ❌ Loses parent heading context | ✅ Each chunk knows its heading path |
| **Table handling** | Splits mid-table | Falls through to RecursiveCharacterTextSplitter |
| **Code fence protection** | ✅ Never splits inside code blocks | ❌ |
| **Works on unstructured text** | ✅ Any text | ❌ Requires markdown headings |
| **Configurability** | Chunk size, overlap, window, decay factor | Chunk size only |
| **Dependencies** | None (pure regex + optional tree-sitter) | LangChain |

### What QMD does better

1. **Universal applicability** — Works on any text, not just well-structured markdown. Handles tables, code, plain text equally.
2. **Code fence awareness** — Never splits inside code blocks. RAX has no such protection.
3. **Configurable scoring** — Break point weights, decay factor, window size all tunable.
4. **No external dependencies** — Pure regex + optional tree-sitter. RAX requires LangChain.

### What RAX does better

1. **Semantic boundaries** — Splits at heading boundaries, preserving the document's logical structure.
2. **Heading context** — Each chunk carries its heading hierarchy (`## 5 → ### 5.4 → ### 5.4.1`), giving the embedding model more semantic context.
3. **Larger chunks** — 2000 tokens captures more context per chunk, better for complex legal queries where the answer spans multiple sentences.
4. **Contextual embeddings** — Prepends LLM-generated context to each chunk before embedding (Anthropic technique), fixing the "orphan chunk" problem.

---

## Which is More Generalizable?

**QMD is more generalizable.** It makes zero assumptions about document structure. Any text → chunks. The scored-breakpoint system with distance decay is portable across languages, formats, and domains. It works on code, prose, tables, and mixed content without configuration.

**RAX is better for structured markdown.** When the input is well-structured markdown with a clear heading hierarchy (like Austrian procurement documents), heading-based splitting preserves semantics that QMD loses.

---

## Recommendation: Hybrid Approach

**Best of both worlds:** Use heading-aware splitting first, then apply QMD's scored breakpoints for oversized sections.

```
MarkdownHeaderTextSplitter (heading hierarchy)
    → For sections > chunk limit:
        QMD scored-breakpoint chunker (smart sub-split)
    → For sections < min threshold:
        Merge with adjacent section
```

This preserves heading context (RAX's strength) while handling edge cases gracefully (QMD's strength).

### Specific improvements for kontext.qmd

1. **Fix char→token ratio** — Use `avgCharsPerToken = 3.5` for German markdown, or better yet, tokenize first when a local tokenizer is available.
2. **Skip TOC tables** — Detect and skip navigation sections (markdown tables with page numbers) before chunking.
3. **Merge tail chunks** — If the last chunk of a doc is <1000 chars, merge it into the previous chunk.
4. **Strip YAML frontmatter** — Ensure `---...---` blocks are removed before chunking (not just before FTS indexing).
5. **Add heading context to chunks** — Prepend the nearest parent heading to each chunk text before embedding (simplified contextual embedding).
