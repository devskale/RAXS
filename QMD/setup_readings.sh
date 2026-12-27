#!/bin/sh
# (Re)builds the separate index for the interpretations. Needs corpus/readings (corpus_builder/readings_import.py)
# and QMD_EMBED_URI (see README).
set -eu
cd "$(dirname "$0")"
: "${QMD_EMBED_URI:?set QMD_EMBED_URI, see README.md}"
export INDEX_PATH="$PWD/readings.sqlite" QMD_CONFIG_DIR="$PWD/.qmd-readings"
mkdir -p "$QMD_CONFIG_DIR"
./node_modules/.bin/qmd collection show readings >/dev/null 2>&1 || ./node_modules/.bin/qmd collection add ../corpus/readings --name readings
# QMD writes its small default model into the config, replace it
sed "s|^  embed: .*|  embed: \"$QMD_EMBED_URI\"|" "$QMD_CONFIG_DIR/index.yml" > "$QMD_CONFIG_DIR/index.tmp"
mv "$QMD_CONFIG_DIR/index.tmp" "$QMD_CONFIG_DIR/index.yml"
grep -qF "$QMD_EMBED_URI" "$QMD_CONFIG_DIR/index.yml" || { echo "embedding model not set in index.yml" >&2; exit 1; }
./node_modules/.bin/qmd update
./node_modules/.bin/qmd embed
