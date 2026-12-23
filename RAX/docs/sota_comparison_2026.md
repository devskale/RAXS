# RAX vs. SOTA (Stand Ende 2026) — Legal RAG für Österreich

> **Fragestellung:** Wie steht `RAX` (v0.3/0.4) im direkten Vergleich zum aktuellen State of the Art (2025/2026) für **deutsches/österreichisches Legal RAG** (RIS, BVergG 2018, Judikatur, anonymisierte Vergabeverfahren) — insbesondere mit verfügbarer **SSH-DGX**?

---

## 1. Kurz-Scorecard: RAX vs. SOTA 2026

| Schicht | RAX (Ist-Stand) | SOTA Ende 2026 | Reifegrad RAX | Priorität |
|---|---|---|---|---|
| **1. Ingest & Struktur** | PDF→MD via OFS (OCR-Artefakte) | **RIS OGD API v2.6** (HTML/XML, 0 % OCR-Fehler, Geltungszeitraum) + Vision-PDF-Parser für Tabellen | **3 / 10** | 🔥 P0 |
| **2. Chunking** | Flacher Heading-Split (≤800 Tok, Header-1-Bug, Backward-Merge über §-Grenzen) | **Norm-hierarchisches Parent-Child** (Child = Abs./Z., Parent = ganzer `§` + Breadcrumb) + Tabellen-Sonderbehandlung | **3 / 10** | 🔥 P0 |
| **3. Embeddings** | `jina-embeddings-v2-base-de` (768D, 2024, 160M, nicht instruction-tuned) | **`Qwen3-Embedding-4B/8B`** (Apache 2.0, 32K, Matryoshka, instruction-aware, Top MTEB Multilingual/DE) oder **`BGE-M3`** (Dense+Sparse+ColBERT, MIT) | **4 / 10** | 🔥 P0 |
| **4. Lexical / Sparse** | Postgres `ts_rank_cd` + `websearch_to_tsquery` (AND-Default, kein echtes BM25, schwache Komposita) | **Echtes BM25** (Tantivy / ParadeDB `pg_search` / BM25s) + **Learned Sparse (`BGE-M3`)** für deutsche Komposita | **4 / 10** | 🔥 P1 |
| **5. Reranking** | **Nicht vorhanden** | **`Qwen3-Reranker-4B/8B`** (Apache 2.0, 32K, instruction-aware) oder **Listwise `jina-reranker-v3`** (~600M, bis 131K) oder **`bge-reranker-v2-m3`** | **0 / 10** | 🔥 P0 (größter Hebel) |
| **6. Kontextualisierung** | Anthropic-Style Prefix (in `content` gemischt + fragiles Regex-Stripping, Double-Ctx-Bug) | Deterministischer Norm-Breadcrumb (`Gesetz > Teil > §`) + optionales separates `context_prefix`-Feld (ohne Stripping-Hack) | **5 / 10** | ⚡ P1 |
| **7. Querverweise / Graph** | Flacher Chunk-Store (keine Verweis-Auflösung) | **Deterministischer §-Citation-Graph** (1-Hop-Expansion) + optional **LightRAG / HippoRAG** (PPR Multi-Hop) | **0 / 10** | 🔥 P1 |
| **8. Retrieval-Orchestrierung** | Statisch Single-Shot (`top_k=5`, `expansion.py` unverdrahtet) | **Agentic / Corrective RAG** (Query Decomposition → Hybrid+Rerank → `get_paragraph()` → Citation Auditor) | **2 / 10** | ⚡ P2 |
| **9. Synthesis & Grounding** | 2B-Workaround-Modell + 25-Begriffe-Glossar + einfache Post-Checks | **DGX 27B–70B** (`Qwen3-32B` / `Qwen3-30B-A3B`) + zwingende §-Inline-Zitate + **Verifier/Auditor-Check** | **5 / 10** | ⚡ P1 |
| **10. Evaluation** | 1× LLM-Judge Pass/Fail (~5 % Varianz), misst Retrieval & Gen vermischt | Getrennt: **Retrieval (`Recall@5`, `MRR`, `nDCG@10` à la GerDaLIR)** + **Generation (`Faithfulness`, `Citation Precision`, `Abstention`)** | **5 / 10** | ⚡ P1 |

**Gesamturteil:** RAX liegt aktuell bei ca. **35–40 % des Ende-2026-SOTA**. Die gute Basis (Hybrid-Denken, Glossar, negative Testfragen, Evaluation-Mindset) bleibt gültig — die fehlenden **60 %** sitzen fast komplett in **Reranking, modernen Embeddings, juristischem Parent-Child-Chunking, §-Querverweisen und sauberem BM25/Sparse**.

---

## 2. Deep Dive: Was ist Ende 2026 tatsächlich SOTA (DGX-tauglich, Open Weights)?

### A. Embeddings (Deutsch & Legal / `MTEB(deu)` inkl. GerDaLIR)

| Modell | Parameter | Lizenz | Kontext | Dimensionen | Besonderheit | Bewertung für `RAXS` |
|---|---|---|---|---|---|---|
| **`Qwen/Qwen3-Embedding-8B`** *(oder `4B`)* | 8B / 4B | **Apache 2.0** | **32K** | flexibel (Matryoshka 32–4096) | Instruction-aware (Query- vs. Passage-Prompt), Top-Platzierung MTEB Multilingual & Deutsch | **⭐ Hauptkandidat (Max. Qualität)** |
| **`BAAI/bge-m3`** | 0.57B | **MIT** | 8K | 1024D + Sparse + Multi-Vec | **3-in-1:** Dense + **Learned Sparse Weights** (stark bei deutschen Komposita) + ColBERT-Modus | **⭐ Hauptkandidat (Hybrid/Sparse)** |
| **`Qwen/Qwen3-Embedding-0.6B`** | 0.6B | **Apache 2.0** | 32K | flexibel bis 1024D | Sehr schnell, schlägt ältere 7B-Modelle auf Deutsch deutlich | **⭐ Schnelle DGX/Lokal-Baseline** |
| `jinaai/jina-embeddings-v3` | 0.57B | ⚠️ CC BY-NC 4.0 | 8K | 1024D (Matryoshka) | Task-LoRA-Adapter (`retrieval.query` / `retrieval.passage`) | Nur nicht-kommerziell! |
| `jinaai/jina-embeddings-v4` | ~3.8B | ⚠️ Lizenz prüfen | 32K | flexibel + Multi-Vec | **Multimodal** (Qwen2.5-VL-3B): embedded PDF-Seiten/Tabellen direkt visuell | Interessant für **Tabellen/Preisblätter** |
| *`jina-v2-base-de` (RAX alt)* | 0.16B | Apache 2.0 | 8K | 768D | 2024er Baseline, kein Instruction-Tuning | **Nur als Kontroll-Baseline behalten** |

> **Wichtiges Lizenz-Detail:** `Qwen3-Embedding` (Apache 2.0) und `BGE-M3` (MIT) sind uneingeschränkt kommerziell nutzbar (wichtig für späteren Transfer nach `kontext.one`), während `jina-embeddings-v3` unter **CC BY-NC 4.0** steht.

### B. Neural Reranking (RAX hat heute: 0)

Reranking nach RRF (z. B. Top-30 Kandidaten → Top-5) ist empirisch der **größte Qualitätshebel** in Legal RAG:

| Modell | Architektur | Größe | Lizenz | Kontext | Stärke |
|---|---|---|---|---|---|
| **`Qwen/Qwen3-Reranker-4B` / `8B`** | LLM Cross-Encoder | 4B / 8B | **Apache 2.0** | **32K** | Instruction-aware (z. B. *„Priorisiere einschlägige BVergG-Normen und Ausnahmen“*), Top-Tier multilingual |
| **`jinaai/jina-reranker-v3`** | **Listwise** (*Last but not Late Interaction*) | ~0.6B | ⚠️ CC BY-NC 4.0 | bis 131K | Bewertet alle Kandidaten **gemeinsam** in einem Forward-Pass (erkennt Redundanz/Ergänzung zwischen §-Absätzen) |
| **`BAAI/bge-reranker-v2-m3`** | Cross-Encoder | 568M | **Apache 2.0** | 8K | Bewährte, sehr schnelle Open-Source-Baseline auf Deutsch |
| **ColBERT (`GTE-ModernColBERT-v1` / `BGE-M3` Multi-Vec)** | Late Interaction (MaxSim) | ~0.3–0.6B | Apache/MIT | 8K | ~10ms Token-Level-Matching ohne vollen Cross-Encoder-Overhead |

### C. Legal-spezifische RAG-Muster (2025/2026)

1. **Warum reines GraphRAG für Gesetze oft Overkill ist — und was stattdessen gewinnt:**
   - Vollautomatisches LLM-GraphRAG (Microsoft GraphRAG) ist teuer beim Indexieren und halluziniert Entitäten.
   - **Österreichische Gesetze HABEN bereits einen exakten, deterministischen Graphen:**
     - **Hierarchie-Kanten:** `Gesetz → Teil → Hauptstück → Abschnitt → § → Abs → Z → lit`
     - **Verweis-Kanten:** *„gemäß § 78 Abs. 1 Z 4“*, *„iSd § 2 Z 15“*, *„§ 144 Abs. 2 gilt sinngemäß“* (per Regex beim RIS-Ingest mit ~98 % Präzision extrahierbar, 0 LLM-Kosten!).
   - **Ergebnis:** **Parent-Child + 1-Hop-§-Graph** liefert 90 % des Nutzens von *LegalGraphRAG* / *HippoRAG* bei einem Bruchteil der Komplexität.
2. **Agentic RAG (Researcher → Auditor):**
   - Statt starr 5 Chunks in ein LLM zu werfen:
     1. **Retrieve:** Hybrid (Dense + Sparse/BM25) → Neural Reranker (Top-30 → Top-6)
     2. **Graph-Expand:** Automatisch referenzierte Definitionen/Ausnahmen (1-Hop `§`-Verweise) nachladen
     3. **Synthesize:** Antwort mit exakten Norm-Zitaten (`§ 144 Abs. 1 BVergG 2018`)
     4. **Audit (optional):** Zweiter kurzer Check: *„Ist jede genannte Frist/Zahl/§-Angabe wörtlich im Kontext belegt?“*
3. **Contextual Retrieval (richtig eingesetzt):**
   - Bei **RIS-Gesetzen** ersetzt der strukturierte **Norm-Breadcrumb** (`BVergG 2018 | 2. Teil | 6. Abschnitt | § 144 Stillhaltefrist | Stand 2026-xx-xx`) 80 % der teuren LLM-Kontextualisierung deterministisch und fehlerfrei!
   - LLM-Kontextualisierung lohnt sich gezielt nur für **unstrukturierte / anonymisierte Verfahrenstexte** (z. B. AAB-Abschnitte, Beilagen, OCR-Dokumente) — und dann zwingend in einer eigenen Spalte (`context_prefix`), niemals in `raw_content` gemischt.

---

## 3. Konkreter DGX-Experimentierplan für `RAXS`

Um objektiv (mit Zahlen, nicht Bauchgefühl) zu prüfen, was sich wirklich lohnt, schlage ich **4 sauber messbare Experiment-Stufen** auf demselben öffentlichen **BVergG-2018-Korpus (RIS)** vor:

| Run | Setup | Was wird gemessen? |
|---|---|---|
| **E0 (RAX-Alt Baseline)** | Flaches 800-Tok-Chunking + `jina-v2-base-de` + Postgres `tsvector` + kein Reranker | Ausgangswert (`Recall@5`, `MRR`, `nDCG@10`, Judge-Pass-Rate, Latenz) |
| **E1 (SOTA-Modelle auf DGX)** | E0 + **`Qwen3-Embedding-4B/8B`** + **`Qwen3-Reranker-4B`** (oder `bge-reranker-v2-m3`) | Isolierter Gewinn durch 2026-Modelle + Reranker |
| **E2 (Hybrid Sparse / BM25)** | E1 + **`BGE-M3` (Dense + Sparse)** bzw. echtes **Tantivy-BM25** | Isolierter Gewinn bei deutschen Komposita & exakten §-Zitaten |
| **E3 (Legal Structure)** | E2 + **Norm-Parent-Child-Chunking** + **1-Hop §-Querverweis-Expansion** | Isolierter Gewinn bei Querverweis- & Ausnahme-Fragen (z. B. *„§ 78 iVm § 83“*) |

### Empfohlener Benchmark-Zuschnitt (40 Fragen auf BVergG 2018)
- **10× Exakte Fakten/Zahlen** (Schwellenwerte, Stillhaltefristen, Fristen in Tagen, Losregeln)
- **10× Deutsche Komposita & Begriffsabgrenzung** (Bestbieter vs. Billigstbieter, Bietergemeinschaft vs. Subunternehmer, Eignungs- vs. Zuschlagskriterien)
- **10× Querverweis-/Ausnahme-Fragen** (Antwort erfordert Haupt-§ **und** verwiesenen §)
- **10× Negative / Stichtags-Fragen** (nicht im BVergG geregelt oder aufgehobene Regel → ehrliche Ablehnung / `Abstention`)

---

## 4. Kurzes Urteil: Behalten vs. Ersetzen

- **Behalten aus RAX:**
  - `config/legal_glossary.yaml` (sehr wertvolle österreichische Fachbegriffe)
  - Benchmark-Idee (LLM-as-Judge + negative/unbeantwortbare Fragen)
  - Schlankes OpenAI-kompatibles `httpx`-Client-Muster (`rax/llm.py`, erweitert um Batch-Embeddings + `/rerank`)
- **Ersetzen / Neu bauen in `RAXS`:**
  - **Chunker:** Norm-bewusster Parent-Child-Chunker + RIS-Ingest statt `ofs` + `MarkdownHeaderTextSplitter`-Hacks
  - **Storage-Layer:** Sauberes `Store`-Interface (damit `pgvector+pg_search`, `Qdrant` und `LanceDB` per Config tauschbar sind)
  - **Retrieval:** Hybrid (echtes BM25/Sparse + SOTA Dense) + **Neural Reranker** + 1-Hop-§-Graph
  - **Eval:** Getrennte Retrieval-Metriken (`Recall@k`, `MRR`, `nDCG@10`) + Generation-Metriken (`Faithfulness`, `Citation Precision`)
