# Laufenden Dienst aktualisieren und fehlende Korpora einspielen

> **Typ:** Betrieb, selbstständig ausführbar
> **Status:** offen, noch nichts ausgeführt
> **Ziel:** Der interne RAXS-Dienst läuft mit dem Stand von `main` und hat alle Korpora, die der Code nutzen kann.

Dieses Repo ist öffentlich: keine Hostnamen, Adressen, Schlüssel oder Passwörter in Commits, Issues oder Logs.

## Ist-Stand (gelesen am 2027-01-01)

- Der Dienst läuft auf `8486767`, 34 Commits hinter `497eba9`.
- Vorhanden: BVergG 2018 (`index.sqlite`) und Rechtssätze (`cases.sqlite`). Das BVergG ist laut täglichem RIS-Vergleich aktuell.
- Es fehlen vier Korpora samt Index:

| Korpus | Nutzen | Import | Index |
|---|---|---|---|
| Landesgesetze zur Nachprüfung | Fristen, Gebühren und Gericht bei Land, Stadt, Gemeinde | `land_ingest.py` (rund 12 min, RIS-Takt) | `setup_land.sh` |
| BVergGKonz 2018, BVergGVS 2012 | Konzessionen, Verteidigung und Sicherheit | `lean_import.py --acts` | `setup_acts.sh` |
| Auslegungen aus lean4austrianlaw | Lesarten offener Stellen, als ungeprüft gekennzeichnet | `readings_import.py` | `setup_readings.sh` |
| Erläuterungen 2018 und 2026 | Zusatzquelle, als „kein Gesetz“ gekennzeichnet | `notes_ingest.py` | `setup_notes.sh` |

## Was sich seit dem laufenden Stand geändert hat

`git pull` und `install.sh` allein reichen nicht:

- **Modellzugang:** Alle Modelle laufen jetzt über `QMD/gateway.py` (llminvoke, `config/models.yml`). `service.env` braucht `QMD_OPENAI_BASE_URL`, `QMD_OPENAI_KEY` und `EMBED_UPSTREAM_MODEL`, siehe `web/README.md`.
- **`QMD_OPENAI_CHAT`:** erwartet jetzt `anbieter@modell`. Den alten Wert ohne Anbieter entfernen oder umschreiben.
- **Mehrere Modelle je Frage:** Neben dem Antwortmodell werden ein kleines Modell und ein Entscheidungsmodell aufgerufen. Vorher prüfen, dass der Gateway alle Rollen aus `config/models.yml` bedient. Mit `QMD_MAX_REQUESTS` lässt sich die Last senken, der Modellserver wird auch von anderen benutzt.
- **Python:** Die Importskripte laufen über `uv run` im Projektverzeichnis (Python ab 3.12).
- **Zweite Instanz:** Auf demselben Checkout und derselben `.venv` läuft auch ein Demo-Dienst mit eigener Umgebungsdatei. `install.sh` kennt ihn nicht. Er braucht dieselben neuen Variablen und einen eigenen Neustart.

## Schritte

- [ ] 1. Sichern: laufenden Commit notieren, `service.env`, die Umgebungsdatei der Demo und `QMD/*.sqlite` kopieren.
- [ ] 2. In einem **zweiten Checkout** neben dem laufenden `main` holen, Abhängigkeiten installieren (`uv sync`, `npm ci` in `QMD/`) und die Tests in `QMD/`, `corpus_builder/` und `web/` laufen lassen. Der laufende Dienst bleibt unberührt.
- [ ] 3. Dort BVergG neu importieren, die vier fehlenden Korpora holen und alle Indizes bauen. RIS-Abrufe nacheinander, nie parallel; große Abrufe abends oder am Wochenende. Rechtssätze nur neu holen, wenn sich ihr Format geändert hat.
- [ ] 4. Dort auf einem anderen lokalen Port starten und die Abnahme unten durchgehen.
- [ ] 5. Erst danach umstellen: `service.env` anpassen, `git pull --ff-only` im laufenden Checkout, `corpus/` und Indizes übernehmen, `npm ci` in `QMD/`, `web/service/install.sh`. Danach den Demo-Dienst neu starten.
- [ ] 6. Abnahme am laufenden Dienst wiederholen, zweiten Checkout entfernen.

Port, Passwort und Netzzugang bleiben, wie sie sind. Keine Firewall-Änderung.

## Abnahme

- [ ] `/api/health`: `model` ist `true`, `ris_check.current` ist `true`.
- [ ] `/api/search`, `/api/section/{section}` mit und ohne `on` und `/api/ask` antworten wie bisher. Bestehende Programme lesen die Felder `section`, `title`, `breadcrumb`, `in_force_since`, `in_force_until`, `ris_url`, `paragraphs` und `citations`.
- [ ] Neu in `/api/search`: `on` vor der ältesten gespeicherten Fassung gibt 422. Prüfen, dass Aufrufer damit umgehen.
- [ ] Je eine Frage trifft das neue Korpus: Nachprüfung durch eine Stadt (Landesgesetz), Dienstleistungskonzession (BVergGKonz), Verteidigungsauftrag (BVergGVS), eine Frage mit Auslegung samt Kennzeichnung, eine mit Erläuterungen samt Kennzeichnung.
- [ ] `/api/outline?law=land` liefert alle neun Länder.
- [ ] Messung vorher und nachher mit `benchmarks/eval_retrieval.py --engine qmd --mode ask`: nicht schlechter als der laufende Stand.
- [ ] Antwortzeit von Suche und Antwort vorher und nachher notiert.
- [ ] Ohne oder mit falschem Passwort kommt weiter 401.

## Zurück

Gesicherten Commit auschecken, Umgebungsdateien und Indizes zurückkopieren, `npm ci`, `web/service/install.sh`, Demo-Dienst neu starten.

## Nicht Teil davon

- **`QMD_LEAN`** (Datum von Nachweisen durch das Programm aus lean4austrianlaw): braucht ein gebautes Lean-Programm auf dem Rechner. Ohne die Variable läuft RAXS wie bisher. Eigener Schritt danach.
- Webseite oder MCP von außen freigeben.
