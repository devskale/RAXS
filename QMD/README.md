# QMD-Track

Upstream [`tobi/qmd`](https://github.com/tobi/qmd), gepinnt in `package.json` auf Commit `efce8a2` (v2.9.0 plus
unveröffentlichte Fixes: Suchen hängen nicht mehr, während der Index geschrieben wird). **Kein Fork.** Mit dem nächsten Release zurück auf npm.
Eigene Logik liegt davor (`corpus_builder/`) oder dahinter (dieser Ordner).

```bash
./QMD/setup.sh                                   # QMD installieren, Collections anlegen, indexieren
uv run python QMD/ask.py "Direktvergabe"               # Quellen, mit LLM-Endpoint auch Antwort
uv run python benchmarks/eval_retrieval.py --engine qmd --mode keywords
```

`setup.sh` setzt voraus, dass beide Korpora existieren:

```bash
python3 corpus_builder/lean_import.py                                    # ganze Paragrafen
python3 corpus_builder/lean_import.py --split --out corpus/bvergg_2018_abs  # einzelne Absätze
```

## So sucht `ask.py`

1. Glossar übersetzt Praxisbegriffe in den Gesetzeswortlaut.
2. Gesucht wird in einzelnen Absätzen, das Sprachmodell bekommt den ganzen Paragrafen.
3. Nennt die Frage keine Sektoren, werden Regeln für Sektorenauftraggeber nachgereiht. Die Antwort weist darauf hin.

Messen: `uv run python benchmarks/eval_retrieval.py --engine qmd --mode ask`

- `qmd_client.py`: dünner Wrapper um das QMD-CLI
- `ask.py`: Retrieval + Antwort
- `gateway.py`: einziger Weg zu den Modellen, siehe [Sprachmodelle](#sprachmodelle)
- `claims.py`: ein zweites Modell hält jede Aussage mit Fundstelle gegen den Wortlaut; Widersprüche führen zu einer neuen Fassung
- `amounts.py`: geltende Schwellenwerte per Regel aus den RIS-Anmerkungen (im Gesetzestext stehen noch die Beträge von 2018)
- `period.py`: welche Tage eine Frage meint. Für ein Verfahren gilt das Recht am Tag seiner Einleitung; „2026“ ohne Monat ergibt zwei Fälle, vor dem 21.8.2018 galt das BVergG 2006
  Frühere Fassungen stehen in `versions.json` (aus `lean_import.py`), die Schwellenwerteverordnungen in `config/threshold_regulations.json`
- `plan.py`: zerlegt einen Fall vor der Suche in Rechtsfragen und erkennt Sektorentätigkeiten (Sprachmodell, fällt sichtbar auf die einfache Suche zurück)
- `rules.py`: Auftragswert aus Laufzeit, Optionen, Umsatzsteuer oder Stückpreis, dann Ober-/Unterschwellenbereich und Direktvergabe, ohne Sprachmodell.
  Eine Spanne wird an beiden Enden entschieden. Ist ein Betrag im Gesetz nicht mehr lesbar, entscheidet keine Regel, und die Antwort sagt das
- `special.py`: Sonderfälle vor den Beträgen: Gilt das Gesetz für diesen Käufer und diesen Vertrag (§§ 4, 9, 10)? Gibt es einen anderen Weg ohne Bekanntmachung (§§ 35 bis 37, 44, 155)?
  Das Sprachmodell ordnet die Frage dem Katalog `config/special_cases.json` zu, der Wortlaut der Ziffer kommt aus dem Gesetz. Übergeht die Antwort eine vorgelegte Bestimmung, wird sie neu geschrieben.
  Hängt ein Sonderfall an einem einzigen Umstand, entscheidet das Modell vorab mit Ja oder Nein, und die Antwort muss dem folgen. Das gilt nur, wenn es sich sicher ist.
  Der Katalog enthält nicht jede Ausnahme des Gesetzes und ist nicht juristisch geprüft
- `quick.py`: Sofortantwort auf reine Betragsfragen („Darf die Gemeinde Laptops um 90 000 Euro direkt vergeben?“): `rules.py` entscheidet, der Text ist fest, das Sprachmodell
  ordnet nur die Frage ein (ein Buchstabe; die Wahl muss in beiden Reihenfolgen der Optionen dieselbe sein). Im Zweifel, bei Wörtern aus `not_plain` (`config/question_words.json`) und bei
  „Direktvergabe nicht zulässig“ antwortet `ask.py` ausführlich, denn dann kann eine Ausnahme den Kauf doch erlauben
- `land.py`: Landesgesetze zur Nachprüfung (Städte, Gemeinden, Länder). Das Bundesland erkennt eine Regel am Ortsnamen; ist keines genannt, werden alle neun verglichen.
  Eigener Index `land.sqlite`, damit Landesrecht nie Treffer im BVergG verdrängt: `setup_land.sh`
- `cases.py`: Rechtssätze von VwGH, VfGH, OGH und Landesverwaltungsgerichten, dazu einzelne Entscheidungen des EuGH. Eigener Index `cases.sqlite` (`setup_cases.sh`). Rechtssätze zu bereits gefundenen
  Paragrafen und solche der Höchstgerichte stehen weiter vorne. Regeln melden erfundene Geschäftszahlen und Urteile, die älter sind als die heutige Fassung
  des angewendeten Paragrafen. Beträge und Fristen kommen nur aus dem Gesetz.
- `readings.py`: Auslegungen offener Stellen aus lean4austrianlaw, mit Entscheidungen und anderen Gesetzen (z. B. KommStG). Eigener Index `readings.sqlite` (`setup_readings.sh`).
  Nicht juristisch geprüft: Gesetz und Rechtssätze gehen vor, und jede Antwort, die eine verwendet, bekommt per Regel einen Hinweis.
- `lean.py`: Datum von Eignungsnachweisen, entschieden vom Programm aus lean4austrianlaw, siehe [Lean](#lean-datum-von-nachweisen)
- `words.py`: lädt die Wortlisten aus `config/question_words.json` und `config/bundeslaender.json`
- `citations.py`: liest Verweise wie „§§ 4 Abs. 1, 5 bis 10“
- `CHUNKING.md`, `COMPARISON.md`, `OPTIONS.md`: historische Analysen zu einem gepatchten QMD v2.5.2

`search` (BM25) läuft ohne Modelle, verlangt aber jedes Wort der Anfrage und findet bei ganzen Fragen meist nichts.
`keywords` sucht deshalb jedes Schlüsselwort einzeln und führt die Treffer zusammen. `vsearch` und `query` laden zusätzlich
lokale GGUF-Modelle für die Query-Expansion.

## Suchglossar

`config/search_glossary.json` übersetzt Praxisbegriffe, die im Gesetz nicht vorkommen (Bestbieterprinzip, Inhouse,
Eignungsleihe …), in den Gesetzeswortlaut. Es wirkt in `keywords`, `vec` und im Prompt von `ask.py`.
Neue Begriffe einfach dort eintragen, ohne §-Nummern. Vergleich ohne Glossar: `SEARCH_GLOSSARY=off`.

```bash
uv run python benchmarks/eval_retrieval.py --suite glossary_questions --mode vec
```

## Embeddings (Modus `vec`, Standard in `ask.py`)

Modell: `nvidia/Nemotron-3.5-Embed-1B-BF16` (OpenMDW 1.1) über `/v1/embeddings` des Gateways. Führt das Gateway es unter einem anderen
Namen, kommt der in `EMBED_UPSTREAM_MODEL`; `QMD_EMBED_URI` bleibt gleich, weil QMD den Index an diesen Namen bindet.

```bash
export EMBED_UPSTREAM_MODEL=<anbieter>@nvidia/Nemotron-3.5-Embed-1B-BF16
export QMD_EMBED_URI="http://localhost:7996/v1#nvidia/Nemotron-3.5-Embed-1B-BF16"
uv run python QMD/embed_proxy.py &
./QMD/setup.sh
uv run python QMD/ask.py --mode vec "Wie lange ist die Stillhaltefrist?"
```

`embed_proxy.py` ist nötig, weil QMD die Präfixe `query:`/`passage:` nicht setzt. Ohne sie fiel Recall@5
in unserem Test von 0,87 auf 0,33.

## Lean: Datum von Nachweisen

„Ist der Firmenbuchauszug vom 14.1.2026 noch verwendbar?“ entscheidet das Programm `legal-demo` aus [lean4austrianlaw](https://github.com/devskale/lean4austrianlaw), wenn `QMD_LEAN` den Befehl dafür nennt,
lokal oder über SSH:

```bash
export QMD_LEAN="ssh -o BatchMode=yes -o ConnectTimeout=5 <rechner> code/lean4austrianlaw-pruefung/legal-demo"
```

1. Das Sprachmodell liest nur die Tatsachen aus der Frage: Art des Nachweises, Verfahren, Tage, Höchstalter.
2. Regeln vergleichen sie mit dem Wortlaut der Frage. Ein Tag, der dort nicht steht oder ausgelassen wurde, eine unpassende Nachweisart oder ein anderes Höchstalter: Dann wird Lean nicht verwendet.
3. Lean rechnet. Sein Satz steht unverändert über der Antwort, darunter die Fundstellen und die Tatsachen, von denen er ausgeht. Das Sprachmodell schreibt nur die Erklärung.

- An Lean gehen nur Tage und Kennungen, nie die Frage.
- Ohne `QMD_LEAN`, bei fehlenden Angaben, mehreren Nachweisen oder Sektorenauftraggebern antwortet RAXS wie bisher, mit `timespans.py`. Ist das Programm nicht erreichbar, auch; die Webseite und `ask.py` sagen das.
- Fehlt der Tag der Einleitung, wird mit der alten und der neuen Fassung des § 79 gerechnet. Unterscheiden sich die Ergebnisse, wird Lean nicht verwendet.
- Zählt am Monatsende die Rechenweise, nennt Lean das Ergebnis offen; `timespans.py` rechnet dort vom Stichtag zurück.
- Die Erklärung kann trotzdem Fehler enthalten. Die Regeln sind nicht juristisch geprüft.

## Sprachmodelle

```bash
export QMD_OPENAI_BASE_URL=https://<gateway>/v1 QMD_OPENAI_KEY=<Schlüssel>
```

Beides ist unnötig, wenn llminvoke Gateway und Schlüssel schon aus seinem eigenen Schlüsselspeicher kennt.

- **Aufrufe:** [llminvoke](https://github.com/devskale/python-openutils/tree/main/packages/llminvoke) wiederholt bei Fehlern, wechselt auf ein Ersatzmodell,
  verwirft Endlosschleifen und kennt je Modell den Schalter fürs Denken und die vom Hersteller empfohlenen Einstellungen.
- **Welches Modell was macht:** `config/models.yml`. `QMD_OPENAI_CHAT=<anbieter>@<modell>` ersetzt nur das Modell für die Antworten.
- **Länge:** Kürze verlangt der Prompt. Eine abgeschnittene Antwort wird nie verwendet, sondern noch einmal angefordert.
- **Last:** Höchstens vier Anfragen gleichzeitig und 150 je Minute, über alle Programme auf diesem Rechner zusammen. Weniger mit `QMD_MAX_REQUESTS`.
