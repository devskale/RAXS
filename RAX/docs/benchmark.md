# Benchmark Methodology

## Overview

RAX includes a generic benchmark runner (`tests/run_benchmark.py`) supporting both **LLM-as-judge** (semantic evaluation) and **keyword matching** (legacy).

For this public repository, benchmarks target **public Austrian legal texts** (e.g., BVergG 2018) and **synthetic/anonymized sample procedures** only — see `tests/example_legal_benchmark.json`.

## Evaluation Methods

### LLM-as-Judge (recommended)

Each question provides an `expected` answer in plain German. After retrieval and synthesis, the judge LLM evaluates whether the actual answer semantically matches the expected fact:

- Handles OCR typos (`Beforderung` ≈ `Beförderung`)
- Handles valid paraphrases (`nicht vorhanden` ≈ `keine Information`)
- Returns structured JSON `{"pass": true/false, "reason": "..."}` parsed via `json-repair`

### Keyword Matching (legacy)

Questions define a `keywords` list; a question passes if every keyword group appears in the answer (case-insensitive).

## Running Benchmarks

```bash
# Run sample Austrian legal benchmark in judge mode
uv run python tests/run_benchmark.py tests/example_legal_benchmark.json --judge

# Keyword mode (no judge LLM)
uv run python tests/run_benchmark.py tests/example_legal_benchmark.json

# Retrieval-only check (no synthesis)
uv run python tests/run_benchmark.py tests/example_legal_benchmark.json --no-synth

# Save detailed JSON report
uv run python tests/run_benchmark.py tests/example_legal_benchmark.json --judge --json results.json
```

## Question File Format

```json
{
  "description": "Public Austrian procurement law benchmark (BVergG 2018)",
  "project": "bvergg_2018",
  "scope": "projekt",
  "questions": [
    {
      "id": 1,
      "question": "Wie lange beträgt die Stillhaltefrist bei elektronischer Übermittlung im Oberschwellenbereich?",
      "expected": "10 Tage ab Absendung der Mitteilung der Zuschlagsentscheidung auf elektronischem Weg.",
      "category": "fristen"
    }
  ]
}
```

Fields:
- `project` (required): corpus/project name filter
- `bieter_name` (optional): filter to a single anonymized entity
- `scope` (optional): `"projekt"` for top-level legal/tender documents
- `expected` (required for `--judge`): expected factual answer
- `keywords` (optional, legacy): keyword groups
- `category`: grouping label for summary output

## Negative (Unanswerable) Questions

Benchmarks should always include questions whose answers are **not present** in the indexed corpus to verify honest abstention ("nicht enthalten" / "keine Information") without hallucination.

## Retrieval Settings Summary

| Parameter | Default | Rationale |
|---|---|---|
| `vector_weight` | `0.4` | Semantic recall for paraphrases |
| `keyword_weight` | `0.6` | Exact matching for § citations, thresholds, and legal terms |
| `search_limit` | `5` | Top-5 chunks after RRF |
| Context stripping | Enabled | Prevents synthesis LLM from echoing contextualization meta-text |
| Legal glossary | Enabled | Prevents Austrian procurement concept confusion |

## Historical Pipeline Findings (Generalized)

Across iterative evaluations on German procurement corpora:
1. **Vector-only baseline** (~71% accuracy) missed exact numbers, paragraph citations, and domain compounds.
2. **Adding German `tsvector` BM25 + RRF (`kw=0.6`)** closed almost all exact-fact retrieval gaps.
3. **Stripping contextualization prefixes before synthesis** prevented the LLM from summarizing meta-descriptions instead of extracting exact facts.
4. **Adding negative questions + legal glossary + LLM-as-judge** caught hallucinations and concept confusions (e.g., *Haftpflicht* vs. *Sozialversicherung*) reliably.
