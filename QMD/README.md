# QMD-Track

Upstream [`tobi/qmd`](https://github.com/tobi/qmd), gepinnt in `package.json` auf Commit `efce8a2` (v2.9.0 plus
unveröffentlichte Fixes: Suchen hängen nicht mehr, während der Index geschrieben wird). **Kein Fork.** Mit dem nächsten Release zurück auf npm.
Eigene Logik liegt davor (`corpus_builder/`) oder dahinter (dieser Ordner).

```bash
./QMD/setup.sh                                   # QMD installieren, Collections anlegen, indexieren
python3 QMD/ask.py "Direktvergabe"               # Quellen, mit LLM-Endpoint auch Antwort
python3 benchmarks/eval_retrieval.py --engine qmd --mode keywords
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

Messen: `python3 benchmarks/eval_retrieval.py --engine qmd --mode ask`

- `qmd_client.py`: dünner Wrapper um das QMD-CLI
- `ask.py`: Retrieval + Antwort; Env `QMD_OPENAI_BASE_URL`, `QMD_OPENAI_CHAT`, optional `QMD_OPENAI_KEY`
- `amounts.py`: geltende Schwellenwerte per Regel aus den RIS-Anmerkungen (im Gesetzestext stehen noch die Beträge von 2018)
- `plan.py`: zerlegt einen Fall vor der Suche in Rechtsfragen und erkennt Sektorentätigkeiten (Sprachmodell, fällt sichtbar auf die einfache Suche zurück)
- `rules.py`: Auftragswert aus Laufzeit, Optionen, Umsatzsteuer oder Stückpreis, dann Ober-/Unterschwellenbereich und Direktvergabe, ohne Sprachmodell
- `land.py`: Landesgesetze zur Nachprüfung (Städte, Gemeinden, Länder). Das Bundesland erkennt eine Regel am Ortsnamen; ist keines genannt, werden alle neun verglichen.
  Eigener Index `land.sqlite`, damit Landesrecht nie Treffer im BVergG verdrängt: `setup_land.sh`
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
python3 benchmarks/eval_retrieval.py --suite glossary_questions --mode vec
```

## Embeddings (Modus `vec`, Standard in `ask.py`)

Modell: `nvidia/Nemotron-3.5-Embed-1B-BF16` (OpenMDW 1.1) auf einem GPU-Server mit vLLM.

```bash
# GPU-Server (nur localhost)
docker run -d --name raxs-embed-n35 --restart unless-stopped --gpus all --ipc=host -v "$HOME/raxs-embed/hf:/hf" -e HF_HOME=/hf \
  -p 127.0.0.1:7998:8000 vllm/vllm-openai:nightly-aarch64 nvidia/Nemotron-3.5-Embed-1B-BF16 \
  --dtype bfloat16 --gpu-memory-utilization 0.07 --max-model-len 8192 --max-num-seqs 16 \
  --chat-template-content-format openai

# Lokal
ssh -f -N -L 7998:127.0.0.1:7998 <gpu-host>
python3 QMD/embed_proxy.py &
QMD_EMBED_URI="http://localhost:7996/v1#nvidia/Nemotron-3.5-Embed-1B-BF16" ./QMD/setup.sh
python3 QMD/ask.py --mode vec "Wie lange ist die Stillhaltefrist?"
```

Für ausformulierte Antworten einen beliebigen OpenAI-kompatiblen Chat-Endpoint angeben, z. B. ein per vLLM laufendes Qwen:

```bash
ssh -f -N -L 7995:127.0.0.1:8000 <gpu-host>
export QMD_OPENAI_BASE_URL=http://localhost:7995/v1 QMD_OPENAI_CHAT=nvidia/Qwen4-35B-A3B-NVFP4
python3 QMD/ask.py --mode vec "Wie lange ist die Stillhaltefrist?"
```

`embed_proxy.py` ist nötig, weil QMD die Präfixe `query:`/`passage:` nicht setzt. Ohne sie fiel Recall@5
in unserem Test von 0,87 auf 0,33.
