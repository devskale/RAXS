# RAXS — Vision, Ideen & Experimentierplan

> **Kernidee:** **Super rasche Durchsuchbarkeit für österreichische Rechtstexte** (RIS / BVergG 2018, Landesrecht, Judikatur, EU-Vergaberecht) **kombiniert mit eigenen Abteilungsbibliotheken** (interne Richtlinien, Muster-AAB, Checklisten) — und perspektivisch gekoppelt mit **formaler Verifikation** (`devskale/AustrianLegalLean`).

---

## 1. Das Zielbild: Zwei Schichten + Zwei Geschwindigkeitsstufen

### Zwei-Schichten-Korpus
1. **Schicht 1 — Gemeinsame Rechtsbasis (öffentlich, RIS OGD API v2.6):**
   - Bundesrecht konsolidiert (`BrKons`: BVergG 2018, BVergGKonz, SchwellenwerteVO, AVG, ABGB, UGB, BAO …)
   - Landesrecht konsolidiert (`LrKons`: alle 9 Landes-Vergaberechtsschutzgesetze, z. B. WVRG 2020)
   - Österreichische Vergabe-Judikatur (`BVwG`, `LVwG`, `VwGH`, `VfGH`, `OGH`) — besonders **Rechtssätze** (kompakte Kernaussagen pro Norm)
   - Optional ergänzbar: **EUR-Lex / CELLAR API** (EU-Vergaberichtlinien, EU-Schwellenwerte, EuGH) & **Parlament.gv.at** (ErlRV / Gesetzesmaterialien)
2. **Schicht 2 — Eigene Abteilungsbibliotheken (Plug-in Collections):**
   - Jede Abteilung (z. B. *Einkauf*, *Bau*, *Recht*, *IT*) ergänzt eigene Dokumente (interne Dienstanweisungen, Muster-AAB, Prüfchecklisten, lizenzierte ÖNORMEN — **im öffentlichen `RAXS`-Repo nur 100 % fiktive/anonymisierte Muster!**).
   - **Killer-Use-Case:** Eine Frage wie *„Dürfen wir 45.000 € direkt vergeben?“* liefert in einem Schritt sowohl die **gesetzliche Grenze** (BVergG / SchwellenwerteVO) als auch die **strengere interne Hausregel** (z. B. *„ab 20.000 € drei Vergleichsangebote einholen“*).

### Zwei-Stufen-Geschwindigkeit (< 200 ms Feeling)
- **Stufe 1 — Instant Search (~100–200 ms):** Query-Embed auf SSH-DGX (`~20 ms`) → Hybrid Search (`~20 ms`) → Fast Neural Reranker (`~50–80 ms`) → 1-Hop §-Querverweis-Lookup (`< 5 ms`). Sofortige Trefferliste ohne LLM-Wartezeit.
- **Stufe 2 — Optionale Streaming-Antwort:** Erst parallel oder auf Klick generiert das DGX-LLM eine begründete deutsche Antwort mit exakten §-Zitaten, `legal_glossary.yaml` und Konflikthinweis (*Gesetz vs. strengere Hausregel*).

---

## 2. Drei kombinierbare Welten (lose gekoppelt, kein Code-Monolith)

| Welt | Rolle | Repo / Herkunft | Stärke |
|---|---|---|---|
| **QMD** | Schnelles Gedächtnis & Agent-Suche | Upstream [`tobi/qmd`](https://github.com/tobi/qmd) v2.9+ (unverändert) | Zero-DB (1 SQLite-Datei), Collections, Source Fingerprints, Query-Cache, Remote OpenAI Embeddings (`remote-openai:<sha256>`), fertiger MCP-Server |
| **RAX** | Professionelle Legal-RAG-Pipeline | `RAXS/RAX/` (Python + DGX) | Deutsches BM25 / `BGE-M3` Sparse (Komposita!), Neural Reranking, §-Querverweis-Graph, Stichtags-SQL, Rechtsglossar, Synthese, Multi-User-ACLs |
| **Lean 4** | Deterministische Prüf- & Beweis-Engine | `devskale/AustrianLegalLean` (eigenes Repo) | **0 % Halluzination** bei harten Rechtsregeln (Schwellenwerte, Verfahrensarten, 4-Gesetze-Querverweise) + verifiziertes Benchmark-Orakel |

**Kopplungsprinzip:**
- Repos bleiben **getrennt** (kein Lean + Bun + Python Build-Monolith).
- Verbindung über **(1) gemeinsames RIS-Korpus-Format (`corpus/`)** und **(2) MCP-/CLI-Tool-Ebene** (`search` via QMD/RAX + `verify` via Lean).

---

## 3. Zusatzfeatures durch eigenes Aufbereiten (statt roher API-Text)

### Deterministisch beim Ingest (0 LLM-Kosten)
1. **1 saubere Markdown-Datei pro `§` mit YAML-Frontmatter** (`norm`, `section`, `title`, `breadcrumb`, `effective_from`, `effective_to`, `ris_url`, `references`) — funktioniert 1:1 in QMD **und** RAX.
2. **Vorwärts- & Rückwärts-Querverweis-Graph (`references_graph.json`):** 1-Hop-Nachladen von Ausnahmen & automatischer Link zu den Legaldefinitionen in `§ 2 BVergG`.
3. **Gesetz ↔ Judikatur verknüpfen:** BVwG-/LVwG-/VwGH-Rechtssätze direkt per RIS-Norm-Metadaten an den jeweiligen `§` hängen.
4. **Stichtags- & Novellen-Diffs:** Historische Rechtslage abfragbar + Änderungserkennung bei neuen Schwellenwerten.
5. **Strukturierte Fakten-/Schwellenwert-Tabellen:** Deterministische Antworten für Fristen und EUR-Grenzen.

### Einmalig offline auf der SSH-DGX
6. **Praxis-Sprache & Komposita-Brücke:** Pro `§` einmalig Alltagsfragen, Komposita-Zerlegung (`Betriebshaftpflichtversicherung` → `Haftpflicht, Versicherung, Deckung`) und 2-Zeilen-Klartext für Nicht-Juristen erzeugen.
7. **Abteilungs-Overlay (*Gesetz vs. Hausregel*):** Interne Richtlinien mit betroffenen `§` verknüpfen → automatische Warnung, sobald sich im RIS ein zugrundeliegender Paragraf oder Schwellenwert ändert.

---

## 4. Use-Case-Entscheidungsmatrix (QMD vs. RAX)

| Use Case | Bevorzugte Engine |
|---|---|
| **1. Power-User & AI-Agenten (MCP, < 50k Chunks, lokal/DGX)** | **QMD v2.9+** (schnellster Start, Zero-Ops, Cache) |
| **2. Multi-User-Abteilungs-Webportal mit ACLs** | **RAX** (Postgres `pgvector`+`pg_search` oder Qdrant) |
| **3. Juristische Tiefenprüfung (Querverweise, Stichtag, Synthese)** | **RAX** (+ `AustrianLegalLean` als `verify`-Tool) |
| **4. Gesamtes RIS + große Judikatur (> 100k Chunks)** | **RAX** (Qdrant oder Postgres HNSW + Tantivy BM25) |

---

## 5. Experimentierplan (Step 0 → Entscheidung nach Zahlen)

1. **Step 0 — Gemeinsame Basis (Engine-neutral):**
   - `corpus_builder/ris_ingest.py`: RIS OGD v2.6 → `corpus/bvergg_2018/` (`1 Datei/§` + `references_graph.json`)
   - `sample_libraries/abt_einkauf_muster/`: 2 fiktive Muster-Abteilungsdokumente (*Gesetz vs. Hausregel*)
   - `benchmarks/bvergg_30q.json`: 30 Testfragen (Fakten, deutsche Komposita, Querverweise, Abteilungsregeln, negative Fragen)
2. **Step 1 — DGX-Inference anbinden:**
   - SSH-DGX prüfen (`nvidia-smi`, VRAM) und SOTA-Embedding (`Qwen3-Embedding-4B/8B` oder `BGE-M3`) + Reranker (`Qwen3-Reranker-4B` oder `bge-reranker-v2-m3`) bereitstellen.
3. **Step 2 — Kopf-an-Kopf-Benchmark auf demselben `corpus/`:**
   - **Test A:** Upstream **QMD v2.9+** direkt auf `corpus/` + `sample_libraries/` + DGX
   - **Test B:** **RAX** (sanitized + Bugfixes + Reranker) auf demselben `corpus/` + `sample_libraries/` + DGX
   - Messgrößen: `Recall@5`, `MRR`, `nDCG@10`, Latenz (ms), Abstention auf negativen Fragen, Abteilungsregel-Erkennung.
4. **Step 3 — Entscheidung & Ausbau:**
   - Auf Basis echter Messwerte entscheiden: QMD außen herum aufpimpen, RAX v2 als Haupt-Engine ausbauen, oder beide als 2-Ebenen-System (+ `AustrianLegalLean` als `verify`-Orakel) kombinieren.
