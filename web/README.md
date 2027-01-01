# Vergaberecht fragen

Webseite, JSON-API und MCP für Fragen zum BVergG 2018, zum BVergGKonz 2018 (Konzessionen) und zum BVergGVS 2012 (Verteidigung und Sicherheit). Alle drei nutzen denselben Kern (`core.py`) und damit genau die Suche
aus `QMD/ask.py`, die in `benchmarks/` gemessen wird.

```sh
./start.sh          # http://127.0.0.1:8090, nur auf diesem Rechner erreichbar
```

| Frage stellen (`/`) | Gesetz ansehen (`/#gesetz`) |
|---|---|
| ![Eingabefeld mit Beispielfragen](screenshots/frage.png) | ![Aufbau des BVergG 2018 als Blasen](screenshots/gesetz.png) |

Voraussetzungen: QMD-Index, laufender `embed_proxy.py` und Zugang zum Gateway (`QMD_OPENAI_BASE_URL`, `QMD_OPENAI_KEY`), siehe `QMD/README.md`.

| Zugang | Adresse |
|---|---|
| Webseite | `/` |
| MCP (nur lesend): `search_law`, `get_section`, `get_references`, `ask_law` | `/mcp/` |
| JSON-API, beschrieben in OpenAPI | `/openapi.json` |
| Kurzbeschreibung für Agenten | `/llms.txt` |

Claude Code verbinden: `claude mcp add --transport http raxs http://127.0.0.1:8090/mcp/`

- **Suche für Programme:** `search_law` nimmt mit `on` den Tag, dessen Fassung gilt, und nennt je Paragraf die passenden Absätze (`absaetze`,
  beste zuerst) und die Bestimmungen, auf die er verweist (`refers_to`). Ohne `on` gilt der Tag aus der Frage, sonst heute.
- **Fallzerlegung:** Vor der Suche zerlegt das Sprachmodell den Fall in Rechtsfragen (`QMD/plan.py`). Fällt das aus, zeigt die Seite es an.
- **Vorprüfung:** Behandeln die Texte die Frage nicht, kommt sofort „Dazu habe ich keinen Text“ mit dem fehlenden Rechtsgebiet aus einer festen Liste (`QMD/coverage.py`, `config/missing_law.json`).
  API und MCP melden `covered` und `missing`; „Trotzdem suchen“ (`detailed`) umgeht sie.
- **Anderes Gesetz:** Geht es um eine Konzession oder um Verteidigung, antwortet RAXS nur nach dem BVergGKonz 2018 bzw. BVergGVS 2012 (`QMD/acts.py`). Betragsprüfung (`decision`) und Agentenmodus gibt es dort nicht;
  die Beträge kommen auch hier per Regel aus dem Gesetz. Gerichtsentscheidungen und Erläuterungen zu diesen beiden Gesetzen fehlen.
- **Beträge:** Schwellenwerte kommen per Regel aus den RIS-Anmerkungen (`QMD/amounts.py`), nicht vom Sprachmodell.
- **Betragsprüfung:** Nennt die Frage einen Auftragswert, entscheidet eine Regel (`QMD/rules.py`) über Ober- oder Unterschwellenbereich und
  Direktvergabe. Das Sprachmodell erklärt das Ergebnis nur. Was die Frage offen lässt, wird für jeden Fall angegeben.
- **Sofortantwort:** Reine Betragsfragen beantwortet ein fester Text nach Regel (`QMD/quick.py`), mit Knopf „Ausführlich beantworten“ (API und MCP: `detailed`).
- **Datum von Nachweisen:** Mit `QMD_LEAN` entscheidet das Programm aus lean4austrianlaw, ob ein Nachweis nach seinem Datum verwendbar ist (`QMD/lean.py`). Sein Satz steht unverändert über der Erklärung, mit den Tatsachen, von denen er ausgeht.
- **Sonderfälle:** Vor den Beträgen wird geprüft, ob eine Ausnahme vom Gesetz oder ein anderes Verfahren ohne Bekanntmachung in Frage kommt (`QMD/special.py`).
- **Aussagen:** Ein zweites Modell hält jede Aussage mit Fundstelle gegen den Wortlaut (`QMD/claims.py`). Widerspricht eine, wird die Antwort einmal neu geschrieben; was danach zweifelhaft bleibt, zeigt die Seite an.
- **Fundstellen:** Jede Fundstelle und jedes wörtliche Zitat der Antwort wird per Regel gegen die gelieferten Paragrafen geprüft.
  Bei Ziffern wird auch geprüft, ob der danebenstehende Betrag dort steht. Ob die Stelle richtig ausgelegt ist, prüft das nicht.
- **Landesrecht:** Geht es um die Nachprüfung bei Land, Stadt oder Gemeinde, kommen Fristen, Gebühren und Gericht aus dem Landesgesetz (`QMD/land.py`).
- **Gerichtsentscheidungen:** Passende Rechtssätze stehen bei den Quellen und öffnen sich im Leser, mit RIS-Link und Hinweis auf geänderte Paragrafen (`QMD/cases.py`).
- **Erläuterungen:** Zu den gefundenen Paragrafen kommen bis zu drei passende Stellen aus den Erläuterungen zu den Regierungsvorlagen 2018 und 2026 (`QMD/notes.py`). Quelle und Antwort sagen, dass sie kein Gesetzestext sind.
- **Auslegungen:** Lesarten offener Stellen aus lean4austrianlaw (`QMD/readings.py`). Kein Jurist hat sie geprüft; Quelle und Antwort sagen das, der Hinweis kommt per Regel dazu.
- **Gesetz ansehen (`/#gesetz`):** BVergG und Landesgesetze als zoombare Blasen (Mausrad, Ziehen) oder als Baum mit Filter (`static/map.js`, ohne Bibliothek).
- **Aktualität:** Einmal täglich wird der Korpus mit dem RIS verglichen (`corpus_builder/check_current.py`, `land_ingest.py --check`), Abweichungen meldet die Seite.
- **Datenschutz:** Fragen werden weder gespeichert noch protokolliert. Rückmeldungen landen nur nach Zustimmung in `web/data/` (gitignored).
- **Anderer Rechner:** `RAXS_WEB_HOST` funktioniert nur mit `RAXS_WEB_PASSWORD`; erlaubte Hostnamen in `RAXS_WEB_HOSTNAMES`.

## Als Dienst

`service/install.sh` richtet Webdienst und Embedding-Vorsatz als systemd-Dienste des Benutzers ein und wartet, bis die Seite antwortet. Nach jeder
Aktualisierung noch einmal aufrufen. Damit sie ohne Anmeldung laufen: `loginctl enable-linger`. Einstellungen in `~/.config/raxs/service.env`:

```sh
QMD_OPENAI_BASE_URL=https://<gateway>/v1
QMD_OPENAI_KEY=<Schlüssel>
EMBED_UPSTREAM_MODEL=<anbieter>@nvidia/Nemotron-3.5-Embed-1B-BF16
QMD_EMBED_URI=http://localhost:7996/v1#nvidia/Nemotron-3.5-Embed-1B-BF16
# optional, siehe QMD/README.md
QMD_LEAN=<Befehl, der legal-demo startet>
# für andere Rechner im internen Netz
RAXS_WEB_HOST=<Adresse>
RAXS_WEB_PORT=8090
RAXS_WEB_HOSTNAMES=<Name, unter dem sie zugreifen>
RAXS_WEB_PASSWORD=<Passwort>
```

Tests: `uv run python -m unittest discover`, after the import of the law (`uv run python corpus_builder/lean_import.py`, see the main README).
