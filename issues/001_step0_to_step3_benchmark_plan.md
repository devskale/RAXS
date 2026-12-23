# [Plan] Step 0 → Step 3: RIS-Korpus, DGX-Inference & Kopf-an-Kopf-Benchmark (QMD v2.9+ vs. RAX)

> **Typ:** Roadmap / Handoff-Issue (selbstständig ausführbar für den nächsten Coder / die nächste Session in `~/code/RAXS`)  
> **Repo:** `devskale/RAXS` (**PUBLIC** — strikte Daten-Policy beachten!)  
> **Ziel:** Super rasche Durchsuchbarkeit (< 200 ms Instant Retrieval) für **österreichische Rechtstexte** (RIS OGD API v2.6) + **eigene Abteilungsbibliotheken**, objektiv gemessen im Kopf-an-Kopf-Vergleich **Upstream `tobi/qmd v2.9+`** vs. **modernisiertes `RAX`**, perspektivisch kombiniert mit **`devskale/AustrianLegalLean`**.

---

## ⚠️ Verbindliche Leitplanken (vor dem ersten Commit prüfen)

- **Public-Repo-Policy:** Niemals echte Bieterdaten, echte Vergabeunterlagen, KSV-/Firmenbuch-/Steuerdaten, lizenzierte ÖNORMEN, API-Keys, Passwörter oder interne Hostnamen committen. Nur öffentliches Recht (RIS / EUR-Lex / Parlament) und 100 % fiktive/anonymisierte Musterdokumente.
- **RIS Fair-Use (BKA):** `corpus_builder/ris_ingest.py` strikt seriell und mit `>= 2.0s` Pause (max. 0,5 req/s) betreiben; größere Gesamtabrufe abends (20–05 Uhr) oder am Wochenende laufen lassen.
- **Kein QMD-Fork:** `tobi/qmd` bleibt unverändertes Upstream (v2.9+). Eigene Logik lebt nur davor (Corpus Builder) oder dahinter (Python Legal-Layer).
- **Modell-Lizenzen beachten:** Für spätere kommerzielle Übertragbarkeit (`kontext.one`) bevorzugt **Apache 2.0 / MIT** (`Qwen3-Embedding`, `Qwen3-Reranker`, `BGE-M3`, `bge-reranker-v2-m3`); `jina-embeddings-v3` / `jina-reranker-v3` sind CC BY-NC 4.0 (nur für nicht-kommerzielle Vergleichsläufe).

---

## Aktueller Stand (bereits fertig in `~/code/RAXS`)

- [x] Public Repo `devskale/RAXS` angelegt und sanitiertes `RAX/` gepusht (`ec081c2`)
- [x] `hmmmmm/RAX` aus `devskale/brewings` entfernt & `brewings/README.md` aktualisiert (`fa7ba9c`)
- [x] Vollständige Architektur-Vision gespeichert: [`VISION.md`](../VISION.md)
- [x] Code-Review (11 Bugs) & SOTA-2026-Analyse geschrieben:
  - [`RAX/docs/review_2026-12.md`](../RAX/docs/review_2026-12.md)
  - [`RAX/docs/sota_comparison_2026.md`](../RAX/docs/sota_comparison_2026.md)
- [x] Step-0-Artefakte lokal erstellt (**noch nicht committet/gepusht**):
  - [`corpus_builder/ris_ingest.py`](../corpus_builder/ris_ingest.py) + [`corpus_builder/README.md`](../corpus_builder/README.md)
  - [`sample_libraries/abt_einkauf_muster/`](../sample_libraries/abt_einkauf_muster/) (2 fiktive Muster-Richtlinien: *Gesetz vs. strengere Hausregel*)
  - [`benchmarks/bvergg_30q.json`](../benchmarks/bvergg_30q.json) (30 Testfragen über 5 Kategorien)

---

## Phase 0 — Housekeeping & Step 0 verifizieren

**Ziel:** Lokale Step-0-Dateien committen, RIS-Ingest live testen und das erste vollständige BVergG-2018-Korpus erzeugen.

### Aufgaben
- [ ] **0.1 Git-Sync & GitHub-Issue anlegen** (in `~/code/RAXS`):
  ```bash
  git status
  git add README.md .gitignore VISION.md corpus_builder/ sample_libraries/ benchmarks/ RAX/docs/ issues/
  git commit -m "Add VISION, RAX review/SOTA reports, Step 0 RIS corpus builder, sample dept library & 30Q benchmark"
  git push origin main
  gh issue create --repo devskale/RAXS \
    --title "Plan: Step 0 → Step 3 — RIS-Korpus, DGX-Inference & QMD vs. RAX Benchmark" \
    --body-file issues/001_step0_to_step3_benchmark_plan.md
  ```
- [ ] **0.2 `devskale/AustrianLegalLean` prüfen:**
  - Via `gh repo view devskale/AustrianLegalLean` (und ggf. lokal klonen) nachsehen, wie dort archivierte RIS-Texte & die 4 Bundesgesetze strukturiert sind → falls kompatibel, gemeinsames RIS-Metadaten-Schema abstimmen.
- [ ] **0.3 RIS-Ingest Smoketest & Korpus-Aufbau:**
  ```bash
  # Smoketest (15 §§, dauert ~35s)
  python3 corpus_builder/ris_ingest.py --law "BVergG 2018" --out corpus/bvergg_2018 --limit 15
  # Prüfen: sauberes YAML-Frontmatter, lesbarer Text, gültiges references_graph.json
  ```
  - Falls RIS-JSON-Feldnamen (`BrKons.ArtikelParagraphAnlage`, `Dokumentliste.ContentReference`, HTML-Struktur) vom erwarteten Schema abweichen → `ris_ingest.py` direkt gegen die Live-Response anpassen und Unit-Test auf 1 gespeicherter Beispiel-Response ergänzen.
  - Danach vollständiges **BVergG 2018** (`corpus/bvergg_2018/`) + **Schwellenwerteverordnung** (`corpus/schwellenwerte_vo/`) abrufen (bleiben via `.gitignore` lokal in `corpus/`).

### Akzeptanzkriterien Phase 0
- `corpus/bvergg_2018/` enthält alle Paragrafen des geltenden BVergG 2018 als saubere `.md`-Dateien (1 Datei pro `§`, kein HTML-Müll, gültiges Frontmatter).
- `references_graph.json` enthält plausible Vorwärts- & Rückwärts-Verweise (z. B. `§ 144` ↔ `§ 143`, `§ 78` ↔ `§ 83`).

---

## Phase 1 — SSH-DGX Inference bereitstellen & Latenz messen

**Ziel:** Schnelle, reproduzierbare SOTA-Embeddings + Neural Reranker (und optional Synthesis/Judge-LLM) auf der SSH-DGX über SSH-Tunnel verfügbar machen.

### Aufgaben
- [ ] **1.1 DGX-Hardware & Dienste prüfen:**
  - SSH-Alias vom User erfragen, `nvidia-smi`, freien VRAM, Docker/Ollama/vLLM-Status prüfen.
- [ ] **1.2 Embedding + Reranker Server starten (Empfehlung: `Infinity`):**
  - Bevorzugt 1 Container (`michaelfeil/infinity`) mit OpenAI-kompatiblem `/v1/embeddings` **und** `/v1/rerank` (alternativ `vLLM` / `TEI` / `Ollama`):
    - **Embedding-Kandidaten (Apache 2.0 / MIT):**
      1. `Qwen/Qwen3-Embedding-4B` *(oder `8B` / `0.6B`)*
      2. `BAAI/bge-m3` *(Dense + Learned Sparse)*
    - **Reranker-Kandidaten (Apache 2.0):**
      1. `BAAI/bge-reranker-v2-m3` *(schnelle Baseline)*
      2. `Qwen/Qwen3-Reranker-4B` *(High-Accuracy)*
    - **Chat / Judge LLM:** `Qwen3-32B` oder `Qwen3-30B-A3B` (oder vorhandenes DGX-LLM).
- [ ] **1.3 SSH-Port-Forwarding & Latenz-Smoketest:**
  - Messen und dokumentieren: Query-Embed-Latenz (Ziel `< 30 ms`), Batch-32-Embed-Durchsatz, Rerank Top-25-Latenz (Ziel `< 80 ms`).

### Akzeptanzkriterien Phase 1
- Lokaler Endpunkt (z. B. `http://localhost:7997/v1/embeddings` & `/v1/rerank` über SSH-Tunnel) antwortet stabil und schnell.
- Keine Credentials oder DGX-Hostnamen im Repo (nur `.env.local`).

---

## Phase 2 — Track A: Upstream `tobi/qmd v2.9+` testen & messen

**Ziel:** Unmodifiziertes Upstream `tobi/qmd` (v2.9+) direkt auf dem gemeinsamen `corpus/` + `sample_libraries/abt_einkauf_muster/` gegen die DGX benchmarken.

### Aufgaben
- [x] **2.1 Upstream `tobi/qmd` installieren/einrichten** (unter `RAXS/QMD/` nur Config + Eval-Skript, **kein Fork**!).
- [ ] **2.2 Collections & Remote-Embeddings konfigurieren:**
  - `models.embed` auf DGX OpenAI-Endpoint (`http://localhost:7997/v1#<model-id>`) setzen (ohne lokale GGUF-Downloads).
  - Collections anlegen:
    - `bvergg_2018` (`corpus/bvergg_2018`) mit `qmd context` (*„Österreichisches Bundesvergabegesetz 2018 konsolidiert“*)
    - `abt_einkauf_muster` (`sample_libraries/abt_einkauf_muster`) mit `qmd context` (*„Interne Muster-Richtlinien Abteilung Einkauf — strenger als Gesetz“*)
- [x] **2.3 Neutralen Retrieval-Evaluator (`benchmarks/eval_retrieval.py`) bauen:**
  - Berechnet engine-unabhängig: **`Recall@5`**, **`MRR@5`**, **`nDCG@10`**, **p50/p95 Latenz (ms)**, **Abstention** auf negativen Fragen (Q27–Q30) und **2-Schichten-Treffer** auf Q23–Q26 (`abteilung_vs_gesetz`).
- [ ] **2.4 QMD-Läufe auf `benchmarks/bvergg_30q.json` ausführen:**
  - `Q1`: QMD v2.9+ pure (BM25 + DGX `Qwen3-Embedding`, ohne externen Reranker)
  - `Q2`: QMD v2.9+ + dünner Python-Wrapper mit DGX-Reranker (Top-25 → Top-5) + 1-Hop `references_graph.json`
  - Optional: `qmd mcp` Smoketest (Agent fragt beide Collections live ab).

### Akzeptanzkriterien Phase 2
- Messwerte (`Recall@5`, `MRR`, `nDCG@10`, Latenz p50/p95) für `Q1` und `Q2` als JSON in `benchmarks/results/` gespeichert.

---

## Phase 3 — Track B: `RAX` reparieren, entkoppeln & auf SOTA heben

**Ziel:** Die in [`RAX/docs/review_2026-12.md`](../RAX/docs/review_2026-12.md) dokumentierten Bugs beheben, `ofs` entkoppeln und `RAX` auf demselben `corpus/` + `benchmarks/bvergg_30q.json` messen.

### Aufgaben
- [ ] **3.1 Kritische Bugs aus `review_2026-12.md` beheben:**
  - `rax/index/manager.py`: Double-Contextualization-Bug, `tempfile.mktemp`-Leak, fehlende `ausschreibung`-Zählung in `status()`, Duplikat `fix_context_failed()` bereinigen, `ofs`-Top-Level-Import optional machen.
  - `rax/chunk/tschanker.py`: Tiefsten Header + vollständigen `breadcrumb` als `heading` verwenden, Backward-Merge nicht über `§`-Grenzen kleben.
  - `rax/embed/storage.py`: `UNIQUE`-Constraint um `bieter_name`/`library` erweitern, HNSW-Index (bzw. `halfvec`-HNSW für >2000D) + GIN-Index anlegen, `raw_content` und `context_prefix` trennen.
  - `rax/rag/hybrid.py`: OR-Fallback / echtes BM25 statt reinem AND-`websearch_to_tsquery`, `scope`-Filter in `_bm25_only_search()` fixen, `0.0` statt Phantom-Score `1/(60+9999)`.
  - `rax/llm.py` & `rax/rate_limit.py`: Batch-Embeddings (`embed_batch()`), Rate-Limiter konfigurierbar/deaktivierbar für DGX, `/rerank`-Client ergänzen.
  - `ragask.py` (3-Part-Filter-Mismatch), `serve_rag.py` (Fallback-Crash & ungenutztes `templates/dashboard.html`), `tests/run_benchmark.py` (undefinierter `logger`, Default-Benchmark `bvergg_30q.json`).
- [ ] **3.2 Engine-neutraler Ingest & Storage-Adapter:**
  - Direkter Loader für `corpus/**/*.md` + `sample_libraries/**/*.md` (liest YAML-Frontmatter + `references_graph.json`, **ohne `ofs`**).
  - Schlankes `DocumentStore`-Interface — Storage-Backend nach User-Entscheidung anbinden (**Qdrant** für Dense + `BGE-M3 Sparse`, oder **PostgreSQL `pgvector` + ParadeDB `pg_search`**, oder **LanceDB**).
- [ ] **3.3 SOTA-Experimente `E0` → `E3` auf `benchmarks/bvergg_30q.json` fahren:**
  - `E0`: RAX-Baseline (`jina-v2-base-de`, kein Reranker)
  - `E1`: + DGX `Qwen3-Embedding` + DGX Neural Reranker (`Qwen3-Reranker` / `bge-reranker-v2-m3`)
  - `E2`: + `BGE-M3` Learned Sparse bzw. echtes Tantivy-BM25 (Komposita-Test!)
  - `E3`: + 1-Hop §-Querverweis-Expansion (`references_graph.json`) + Streaming-Synthese mit `legal_glossary.yaml` + Konflikthinweis *Gesetz vs. Abteilungsrichtlinie*.

### Akzeptanzkriterien Phase 3
- Alle 11 Review-Bugs geschlossen (`pytest` grün).
- Vergleichbare JSON-Ergebnisse für `E0`–`E3` auf `benchmarks/bvergg_30q.json`.

---

## Phase 4 — Auswertung, Entscheidung & optionaler Ausbau

- [ ] **4.1 Kopf-an-Kopf-Report schreiben (`benchmarks/results_qmd_vs_rax.md`):**
  - Direkte Tabelle `Q1/Q2` vs. `E0/E1/E2/E3` nach Kategorie (`fakten_fristen`, `komposita_begriffe`, `querverweise`, `abteilung_vs_gesetz`, `negativ`) + Latenz (ms).
- [ ] **4.2 Architekturentscheidung treffen:**
  - QMD v2.9+ als schnellen Motor mit dünnem Python-Legal-Layer behalten **oder** RAX v2 als Haupt-Engine ausbauen **oder** 2-Ebenen-Kombination.
- [ ] **4.3 Optional (Phase 5 — Ausbau):**
  - **RIS-Judikatur (`BVwG` / `LVwG` / `VwGH` Rechtssätze):** per Norm-Feld direkt an BVergG-`§` verknüpfen.
  - **`devskale/AustrianLegalLean` andocken:** als deterministisches `verify`-Tool (Schwellenwerte & Querverweise mit 0 % Halluzination) + automatisches Benchmark-Orakel.
  - **DGX-Offline-Enrichment:** pro `§` einmalig Alltagsfragen, Komposita-Zerlegung und 2-Zeilen-Klartext erzeugen.

---

## Offene Entscheidungen vom User (zu Beginn der nächsten Session kurz klären)

1. **SSH-DGX:** Welcher SSH-Host/Alias, wie viel VRAM, und ist **Docker (`Infinity` + `vLLM`)** oder **Ollama** dort bevorzugt?
2. **Track-B Storage (RAX):** Welcher Store für Phase 3: **Qdrant** (Dense + `BGE-M3 Sparse`), **PostgreSQL `pgvector` + `pg_search`** (nah an `kontext.one`) oder **LanceDB** (zero-daemon)?
3. **Primärer Use Case:** Prio #1 eher **Power-User/MCP-Agenten (< 50k Chunks)** oder **Multi-User-Abteilungs-Webportal mit ACLs**?
