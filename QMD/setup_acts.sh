#!/bin/sh
# (Re)builds the separate index for the BVergGKonz 2018 and the BVergGVS 2012, one collection per law, one document per Absatz.
# Needs corpus/bverggkonz_2018_abs and corpus/bverggvs_2012_abs (corpus_builder/lean_import.py --acts) and QMD_EMBED_URI (see README).
set -eu
cd "$(dirname "$0")"
: "${QMD_EMBED_URI:?set QMD_EMBED_URI, see README.md}"
export INDEX_PATH="$PWD/acts.sqlite" QMD_CONFIG_DIR="$PWD/.qmd-acts"
mkdir -p "$QMD_CONFIG_DIR"
for name in bverggkonz_2018_abs bverggvs_2012_abs; do
  [ -d "../corpus/$name" ] || { echo "missing: corpus/$name (see corpus_builder/README.md)" >&2; exit 1; }
  ./node_modules/.bin/qmd collection show "$name" >/dev/null 2>&1 || ./node_modules/.bin/qmd collection add "../corpus/$name" --name "$name"
done
# QMD writes its small default model into the config, replace it
sed "s|^  embed: .*|  embed: \"$QMD_EMBED_URI\"|" "$QMD_CONFIG_DIR/index.yml" > "$QMD_CONFIG_DIR/index.tmp"
mv "$QMD_CONFIG_DIR/index.tmp" "$QMD_CONFIG_DIR/index.yml"
grep -qF "$QMD_EMBED_URI" "$QMD_CONFIG_DIR/index.yml" || { echo "embedding model not set in index.yml" >&2; exit 1; }
./node_modules/.bin/qmd update
./node_modules/.bin/qmd embed
