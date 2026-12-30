# Corpus Builder (Step 0 — Gemeinsame Basis)

Erzeugt aus der offiziellen österreichischen **RIS OGD API v2.6** (`data.bka.gv.at/ris/api/v2.6/Bundesrecht`) ein **Engine-neutrales Markdown-Format** (**1 Datei pro `§`** mit YAML-Frontmatter + deterministischem `references_graph.json`), das sowohl **QMD v2.9+** als auch **RAX** direkt einlesen können.

## Schnellstart (keine externen Python-Dependencies nötig)

**Standard:** fertiger Datensatz aus [lean4austrianlaw](https://devskale.github.io/lean4austrianlaw/reports/gesetze/index.json) (Sekunden statt Minuten):

```bash
uv run python corpus_builder/lean_import.py          # BVergG 2018 -> corpus/bvergg_2018
uv run python corpus_builder/lean_import.py --split --out corpus/bvergg_2018_abs   # ein Dokument je Absatz, für die Suche
uv run python corpus_builder/lean_import.py --list   # weitere Gesetze
uv run python corpus_builder/check_current.py       # Korpus gegen die heute geltende RIS-Fassung prüfen
```

`lean_import.py` schreibt auch `versions.json` mit allen früheren Fassungen. Danach prüft es, ob die Regeln in `QMD/` noch alle Schwellenwerte und Grenzen im Gesetzestext finden, und bricht sonst mit einer Meldung ab. Ohne `versions.json` beantwortet `QMD/` keine Fragen, der direkte RIS-Abruf unten erzeugt sie nicht.
Mit `uv run` sind die Zertifikate dabei. Meldet ein anderes Python auf dem Mac einen Zertifikatsfehler: `SSL_CERT_FILE=$(python3 -m certifi)` voranstellen.

**Konzessionen und Verteidigung:** `uv run python corpus_builder/lean_import.py --acts` holt das BVergGKonz 2018 und das BVergGVS 2012 mit allen früheren Fassungen, danach `QMD/setup_acts.sh`.
Sie haben einen eigenen Index. `QMD/acts.py` erkennt, ob eine Frage dazugehört, und legt dann nur Bestimmungen dieses Gesetzes vor, mit dessen eigenen Beträgen. Ohne diesen Import verweist RAXS bei solchen Fragen nur auf das andere Gesetz.

**Landesrecht:** `uv run python corpus_builder/land_ingest.py` holt die neun Landesgesetze zum Vergaberechtsschutz und ihre Gebührenverordnungen
(Liste in `config/bundeslaender.json`) nach `corpus/land`. `--check` vergleicht mit dem heutigen Stand im RIS.

**Erläuterungen:** `uv run python corpus_builder/notes_ingest.py` holt die Erläuterungen zu den Regierungsvorlagen 2018 und 2026 nach `corpus/notes`, zerlegt in Abschnitte mit den Paragrafen, die sie erklären.
Danach `QMD/setup_notes.sh`. Sie sind kein Gesetzestext, und das Parlament kann die Vorlage danach geändert haben.

**Gerichtsentscheidungen:** `uv run python corpus_builder/case_ingest.py` holt die Rechtssätze zum BVergG 2018 nach `corpus/cases` (495 am 23.12.2026). Wortgleiche
Wiederholungen werden zusammengefasst. Vom Bundesverwaltungsgericht gibt es nur Volltexte (rund 1.330), sie sind nicht enthalten. Erneut starten aktualisiert.
Dazu kommen einzelne Entscheidungen des EuGH, die das RIS nicht führt: `config/eugh_decisions.json` nennt Entscheidung und Randnummern, `eu_cases.py` holt den Wortlaut
vom Amt für Veröffentlichungen der EU. Danach `QMD/setup_cases.sh` starten.

Quelle: Rechtsinformationssystem des Bundes (RIS), Bundeskanzleramt, CC BY 4.0; rechtlich nicht verbindlich.
Der Datensatz enthält keine Ziffern-/Litera-Nummern. Wer sie braucht, nutzt den direkten RIS-Abruf:

```bash
# 1. Kleiner Rauchtest (erste 15 Paragrafen des BVergG 2018)
uv run python corpus_builder/ris_ingest.py --law "BVergG 2018" --out corpus/bvergg_2018 --limit 15

# 2. Komplettes konsolidiertes BVergG 2018 (BKA Fair-Use: 2.1s Pause, am besten abends/Wochenende)
uv run python corpus_builder/ris_ingest.py --law "BVergG 2018" --out corpus/bvergg_2018

# 3. Schwellenwerteverordnung (Stichtag optional)
uv run python corpus_builder/ris_ingest.py --law "Schwellenwerteverordnung" --out corpus/schwellenwerte_vo --as-of 2026-12-18
```

## Ausgabe pro Gesetz

- `0001_par_1_Regelungsgegenstand.md`, … — 1 sauberes Markdown mit YAML-Frontmatter (`doc_id`, `law`, `section`, `breadcrumb`, `effective_from`, `effective_to`, `ris_url`, `references`, `compound_hints`)
- `references_graph.json` — deterministischer Vorwärts- und Rückwärts-Querverweis-Graph (`§ → §§` + Backlinks)
- `manifest.json` — Dateiliste + SHA-256-Fingerprints für inkrementelle Updates

## Verwendung in QMD & RAX

- **QMD v2.9+:** `qmd collection add corpus/bvergg_2018 --name bvergg_2018` + `qmd collection add sample_libraries/abt_einkauf_muster --name abt_einkauf`
- **RAX:** Direkter Markdown-Ingest aus `corpus/bvergg_2018/` und `sample_libraries/abt_einkauf_muster/` (ohne `ofs`).
