# Search

## Hybrid Search (vector + BM25)

Two parallel retrieval strategies fused via Reciprocal Rank Fusion (RRF):

| Strategy | Index | Measures | Good for |
|---|---|---|---|
| **Vector** | pgvector cosine | Semantic similarity | Conceptual queries, paraphrases |
| **BM25** | `tsvector('german')` | Term frequency, German stemming | Exact legal terms, § references, thresholds, numbers |

Fusion via RRF: `score = vw × 1/(k + vector_rank) + kw × 1/(k + keyword_rank)` where `k=60`.

Default weights: `vector_weight=0.4, keyword_weight=0.6`. The BM25 boost is critical for legal and factual queries — paragraph numbers, EUR thresholds, and exact Austrian legal terminology (e.g., *Bestbieterprinzip*, *Stillhaltefrist*) rely on exact term matching rather than pure semantic similarity.

### Usage

```python
from rax.embed.embadder import EmbeddingGenerator

gen = EmbeddingGenerator()  # DB auto-resolved from .env.local
results = gen.hybrid_search_chunks(
    "Stillhaltefrist Zuschlagsentscheidung Oberschwellenbereich",
    limit=5,
    filters={"scope": "projekt", "projekt_name": "bvergg_2018"},
    vector_weight=0.4,
    keyword_weight=0.6,
)
# Each result: {heading, content, similarity, text_similarity, hybrid_score,
#               projekt_name, bieter_name, document_name, document_type, ...}
```

## Filters

Filters restrict which chunks are searched:

| Filter | SQL | Use case |
|---|---|---|
| `scope="projekt"` | `bieter_name IS NULL` | Only project/statute-level docs |
| `scope="bieter"` | `bieter_name IS NOT NULL` | Only anonymized submission docs |
| `document_type="ausschreibung"` | `document_type = 'ausschreibung'` | Tender condition documents |
| `projekt_name="bvergg_2018"` | `projekt_name = 'bvergg_2018'` | Single corpus / collection |
| `bieter_name="Bidder A"` | `bieter_name = 'Bidder A'` | Single anonymized entity |
| `bieter_name=None` | → `scope="projekt"` | Convenience alias |

### CLI

```bash
uv run python ragask.py -q "Stillhaltefrist Oberschwellenbereich"             # all collections
uv run python ragask.py -q "Schwellenwerte" -f "bvergg_2018"                  # single corpus
uv run python ragask.py -q "ISO Zertifizierung" -f "sample_tender@BidderA"    # anonymized entity
```

## Query Expansion

`expand_query()` generates three variants of the user's query:

| Variant | Purpose | Example for "Angebotsfrist" |
|---|---|---|
| `lex` | Synonyms and related terms | `"Angebotsfrist Frist Einreichung Abgabetermin"` |
| `vec` | Natural language rephrase | `"Bis wann müssen Angebote eingereicht werden?"` |
| `hyde` | Hypothetical answer passage | `"Die Angebotsfrist beträgt im offenen Verfahren mindestens..."` |

Each variant runs through search independently and results are merged via a second RRF pass, bridging vocabulary gaps between user phrasing and statutory/legal wording.

## Synthesis

`RAGSynthesizer._synthesize_answer()` sends retrieved chunks to the configured OpenAI-compatible LLM with a grounded German system prompt.

### Legal Glossary

The system prompt injects Austrian procurement terms from `config/legal_glossary.yaml` to prevent common confusions:

| Confusion | Glossary distinguishes |
|---|---|
| Haftpflicht ≠ Sozialversicherung | Liability insurance ≠ health/pension insurance |
| Unbedenklichkeit ≠ Versicherung | ÖGK/tax clearance ≠ liability policy |
| Strafregister ≠ Insolvenzdatei | Personal criminal record ≠ insolvency registry |
| KSV Rating ≤ 399 | Lower score indicates better creditworthiness |

Post-synthesis, `_glossary_check()` flags suspected concept confusions in `glossary_warnings`.

### Context prefix stripping

Contextualization prepends short LLM summaries (e.g., `"Dieser Abschnitt regelt..."`) to chunks to improve retrieval. Before synthesis, `_strip_context_prefix()` strips that meta-prefix so the synthesis LLM extracts exact facts, paragraph numbers, and figures rather than paraphrasing the summary.

## REST API

```bash
uv run python serve_rag.py    # starts on http://localhost:8000
```

**POST `/rag/search`**
```json
{
  "query": "Stillhaltefrist Oberschwellenbereich",
  "limit": 5,
  "filter": "bvergg_2018"
}
```
