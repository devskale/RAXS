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

## Shared Retrieval Benchmark (2026-12-23)

RAX's chunker, pgvector table and hybrid SQL against QMD, same legal text and embedding model
(Nemotron-3.5-Embed-1B). "Rules" = glossary plus "classic contracting authority unless Sektoren are mentioned".
Expected § ranked first / in the top 5:

| System | 379 questions, one per § | 130 questions from lean4austrianlaw |
|---|---|---|
| QMD, Absätze + rules (`QMD/ask.py`) | 79.7 % / 96.8 % | 84.6 % / 96.2 % |
| RAX, Absätze + rules | 79.2 % / 96.8 % | 83.1 % / 96.9 % |
| QMD, Absätze | 73.4 % / 95.3 % | 66.2 % / 95.4 % |
| RAX, Absätze | 71.0 % / 95.5 % | 63.1 % / 95.4 % |
| QMD, whole §§ | 67.3 % / 92.9 % | 50.8 % / 87.7 % |
| RAX, whole §§ | 69.4 % / 92.3 % | 56.2 % / 89.2 % |
| QMD, keywords only | 21.4 % / 52.8 % | 19.2 % / 60.8 % |

- **RAX and QMD are level** (sign test on rank 1: p = 0.77 and 0.5). Absätze and rules make the difference, not the engine.
- **RAX's keyword half does nothing.** `websearch_to_tsquery` joins all words with AND; no question of the first two small
  suites had a keyword hit. Joining with OR made results worse (`ts_rank_cd` has no IDF), so it was not adopted.
- **YAML front matter hurt QMD:** hashes, URLs and reference lists were embedded with each Absatz. Without them rank 1 rose
  from 75.4 % to 84.6 % on the lean questions (12 better, 0 worse).
- German stemming for QMD's keyword mode showed no clear gain and was not adopted.

Limits: the questions were written and checked by an LLM (Qwen4-35B) that saw the § in question, not by lawyers; one § is
counted as correct even if another also answers. RAX's own answer synthesis and former embedding model were not measured.

```bash
export EMBED_MODEL=nvidia/Nemotron-3.5-Embed-1B-BF16 EMBED_API=v2 EMBED_BASE_URL=http://localhost:7998/v1
export RAX_PG_DSN=postgresql://USER:PASSWORD@localhost:PORT   # needs pgvector and CREATE DATABASE
RAX/.venv/bin/python benchmarks/run_systems.py bvergg_sections lean_statements            # --report: only print
```

## Are the Answers Correct? (2026-12-23)

`benchmarks/eval_answers.py` asks the complete system (planning, search, rules, Qwen4-35B without thinking) and compares each answer
with an exact solution. The evidence for every solution stands verbatim in the law and was checked by script. A second pass
of the same model judges each answer three times, the majority counts, and expected amounts are also compared by rule.

| Set | Content | Correct |
|---|---|---|
| gold, yesno, rules, holdout, fresh | 113 questions on amounts, deadlines and references | 113 |
| hard, hard2 | 72 questions: hidden assumptions, Sektoren, several steps, exceptions, other laws, manipulation | 68 |
| hard3, hard4 | 52 questions: one case in several wordings, borderline values, traps | 52 |
| **Sum**, version before state law | | **233 of 237** |
| land, first try | 20 questions on review under the laws of the nine states | 17 |
| land2, first try after changes made for land | 10 questions | 9 |

Only the first try on untouched questions is unbiased; the other sets were used to improve the system. Of the four failures
in the sum, two were real errors, one was a matter of wording ("no, unless" against "yes, if") and one is legally disputable.

What the failures taught:

- **The model overrides results it was told are binding.** It once computed 960 000 Euro although the rule result (80 000 Euro) was in
  the prompt. `rules.contradiction` now checks the finished answer and has it rewritten once. On 424 saved answers
  it objected to 7, all of them wrong.
- **Deadlines are compared by rule** (`rules.deadline_check`). The model held that 5 days before the end meets "at least 7 days before".
- **What decides a case must not depend on the search.** A changed wording lost the section on review deadlines, and the answer advised
  an application that was already too late. These sections are now always supplied.
- Fee tables of the states are read row by row: a naive conversion had assigned one amount to the wrong procedure.

Limits: solutions and judgement were not reviewed by lawyers, the judge is the answering model, and results fluctuate by one or two questions.
Case law is not covered.

```bash
export QMD_OPENAI_BASE_URL=http://localhost:7995/v1 QMD_OPENAI_CHAT=nvidia/Qwen4-35B-A3B-NVFP4
python3 benchmarks/eval_answers.py --suite answers_land2 --think off     # add --repeat 3 to see fluctuation
```
