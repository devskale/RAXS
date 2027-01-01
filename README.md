# RAXS

Public RAG workbench for **fast search across Austrian legal texts** (RIS OGD API v2.6 — e.g., BVergG 2018, SchwellenwerteVO, AVG, Judikatur) combined with **pluggable department libraries** (*Abteilungsbibliotheken* — e.g., anonymized procurement guidelines, checklists, sample AABs).

> **Data Policy:** This repository is strictly public. Only public Austrian legal texts, synthetic examples, and fully anonymized procedure/department texts belong here — **no real bidder data, no real tender submissions, and no credentials**.

## Repository Layout

```
RAXS/
├── VISION.md                   # Full architecture vision: Ö-Recht + Abteilungsbibliotheken + QMD/RAX/lean4austrianlaw
├── corpus_builder/             # Step 0: Engine-neutral RIS OGD v2.6 -> 1 Markdown/§ + §-reference graph
│   ├── lean_import.py          # Default: BVergG 2018 with former wordings from lean4austrianlaw, then checks that all limits are readable; --acts: concessions and defence
│   ├── ris_ingest.py           # Alternative: straight from the RIS (no versions.json, so not enough for QMD/)
│   ├── check_current.py        # Is the local law still the one in force?
│   ├── land_ingest.py          # Procurement review laws and fees of the nine states
│   ├── case_ingest.py          # Court holdings (Rechtssätze) on the BVergG 2018
│   └── README.md
├── sample_libraries/           # Synthetic/anonymized department libraries for 2-layer testing
│   └── abt_einkauf_muster/     # Fictional guidelines (Law vs. stricter internal house rules)
├── benchmarks/                 # Engine-neutral evaluation suites (QMD vs. RAX)
│   ├── bvergg_30q.json         # 30Q suite: facts, German compounds, cross-refs, dept vs. law, negative
│   ├── eval_retrieval.py       # Recall@5, MRR@5, nDCG@10, latency, abstention
│   ├── check_findable.py       # Is every section indexed, and on which rank is it found? No language model
│   ├── eval_answers.py         # Are the generated answers correct? Exact solutions from answers_*.json
│   └── eval_broad.py           # Gap search: one answer per question, judged against the law text
├── web/                        # Local website, JSON API and MCP server on the same core
├── config/                     # Word lists, editable without programming
│   ├── models.yml              # Which language model does what
│   ├── search_glossary.json    # Everyday procurement terms -> statute wording (used by search and prompt)
│   ├── question_words.json     # Words by which the rules recognise contract type, authority and topic
│   ├── acts.json               # The two other federal laws: how a question is recognised, which sections always come along
│   ├── threshold_regulations.json # Regulations that replaced amounts of the law for a time
│   └── bundeslaender.json      # Place names and review laws per state
├── QMD/                        # Pinned upstream QMD (no fork) + thin Python layer
└── RAX/                        # Python Hybrid RAG baseline + docs/review & SOTA reports
```

Needs Python 3.12+ and [uv](https://docs.astral.sh/uv/) (`RAX/` also Postgres). Whatever talks to a model runs with `uv run`. Tests need the law, which is not in the repository: first `uv run python corpus_builder/lean_import.py` and the same with `--acts` (seconds), then `python3 -m unittest discover` in `corpus_builder/`, `uv run python -m unittest discover` in `QMD/` and `web/`; GitHub Actions runs them on every push.

## Step 0 — Build the Shared Corpus (for both QMD and RAX)

```bash
# Default: published lean4austrianlaw dataset (RIS, CC BY 4.0), takes seconds
uv run python corpus_builder/lean_import.py
uv run python corpus_builder/lean_import.py --split --out corpus/bvergg_2018_abs   # one file per Absatz, used for search
uv run python corpus_builder/lean_import.py --acts && QMD/setup_acts.sh            # BVergGKonz 2018 (concessions) and BVergGVS 2012 (defence), own index

# State laws on procurement review (cities, municipalities, states), ~12 min the first time
uv run python corpus_builder/land_ingest.py && QMD/setup_land.sh     # --check compares with the RIS
uv run python corpus_builder/case_ingest.py && QMD/setup_cases.sh    # about 20 minutes, court holdings
uv run python corpus_builder/readings_import.py && QMD/setup_readings.sh   # seconds, interpretations by lean4austrianlaw (Apache-2.0), not reviewed by a lawyer
uv run python corpus_builder/notes_ingest.py && QMD/setup_notes.sh   # minutes, the government's explanatory notes of 2018 and 2026 from the RIS, not law

# Alternative: fetch directly from RIS (BKA fair-use: 2.1s/req, ~15 min)
uv run python corpus_builder/ris_ingest.py --law "BVergG 2018" --out corpus/bvergg_2018
```

This creates `corpus/bvergg_2018/*.md` (1 structured Markdown file with YAML frontmatter per `§`), `references_graph.json`, `versions.json` (former wordings, `lean_import.py` only) and `manifest.json` — ready to be indexed identically by **QMD v2.9+** and **RAX**.

## Experiment Tracks

| Track | Engine | Storage | Focus / Role | Status |
|---|---|---|---|---|
| **Step 0 (`corpus_builder/` + `benchmarks/`)** | Shared RIS + synthetic dept corpus | Engine-neutral Markdown + JSON | Single source of truth for fair A/B tests | Ready |
| [`QMD/`](QMD/) *(Step 1)* | Upstream [`tobi/qmd`](https://github.com/tobi/qmd) v2.9+ | SQLite (`FTS5` + `sqlite-vec`) | Zero-infra instant search, Collections, DGX remote embeddings, Cache & MCP | Runs: Nemotron embeddings, Absatz search, answers |
| [`RAX/`](RAX/) | Python Hybrid RAG | Postgres (`pgvector`+`pg_search`) / Qdrant *(TBD)* | German BM25/Sparse, DGX reranker, §-graph, legal glossary, synthesis & ACLs | Baseline + Review done |
| [`devskale/lean4austrianlaw`](https://github.com/devskale/lean4austrianlaw) *(external)* | Lean 4 formal proofs | Separate repo | Deterministic `verify` layer for thresholds & 4-law cross-references | In use as a data source; called live for the date of certificates, see [below](#sister-project-lean4austrianlaw) |

## Sister Project: lean4austrianlaw

[lean4austrianlaw](https://github.com/devskale/lean4austrianlaw) ([website](https://devskale.github.io/lean4austrianlaw/docs/site/)) formalises selected provisions of the same law in Lean 4 and ties every statement to the archived RIS text. RAXS finds the relevant provisions and answers questions in plain language; lean4austrianlaw calculates the legal result for the few provisions it models and proves properties of those rules.

RAXS takes from it:

| What | Used for | Imported by |
|---|---|---|
| BVergG 2018 with former wordings (JSON) | Default law corpus, wording in force on a given day | `corpus_builder/lean_import.py` |
| BVergGKonz 2018 and BVergGVS 2012 with former wordings (JSON) | Questions on concessions and on defence, answered without any amount or rule of the BVergG 2018 (`QMD/acts.py`) | `corpus_builder/lean_import.py --acts` |
| Interpretations of open wording ([review-bogen.md](https://github.com/devskale/lean4austrianlaw/blob/main/docs/review-bogen.md)) | Extra sources, always marked as not reviewed by a lawyer | `corpus_builder/readings_import.py` |
| Explanatory notes to the government bills of 2018 and 2026 ([RIS](https://www.ris.bka.gv.at/RegV/)) | Extra sources on the sections found, always marked as not being law | `corpus_builder/notes_ingest.py` |
| Statements and cases | Test questions for search and answers | `benchmarks/lean_statements.json`, `benchmarks/answers_lean.json` |

RAXS can also call the program itself: with `QMD_LEAN` set, it decides whether a certificate is usable by its date, and its sentence stands above the answer unchanged (`QMD/lean.py`, see [QMD/README.md](QMD/README.md#lean-datum-von-nachweisen)). Without the variable RAXS answers without Lean. The amount rules (`QMD/rules.py`) are separate Python code. Agreement between the two projects shows that they read the law the same way, not that the reading is legally correct.

## Reports & Docs

- [issues/001_step0_to_step3_benchmark_plan.md](issues/001_step0_to_step3_benchmark_plan.md) — **Active Handoff Plan / Issue:** Step 0 → Step 3 (RIS corpus, DGX inference, QMD vs. RAX benchmark, `lean4austrianlaw` integration)
- [VISION.md](VISION.md) — Full product & architecture vision (2-layer search, 3 combined worlds, 7 enrichment features, roadmap)
- [RAX/docs/review_2026-12.md](RAX/docs/review_2026-12.md) — Full code & architecture review of `RAX` (11 bugs + modernization plan)
- [RAX/docs/sota_comparison_2026.md](RAX/docs/sota_comparison_2026.md) — Head-to-head comparison of `RAX` vs. late-2026 SOTA (embeddings, rerankers, RIS, DGX experiment matrix `E0`–`E3`)
- [RAX/docs/README.md](RAX/docs/README.md) — `RAX` documentation index

## License

Code and documentation are licensed under the [Apache License 2.0](LICENSE). Exceptions are the legal texts and court decisions (RIS data: CC BY 4.0, source: Rechtsinformationssystem des Bundes). Details and third-party sources: [NOTICE](NOTICE).
