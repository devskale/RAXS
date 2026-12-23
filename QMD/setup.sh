#!/bin/sh
# Installs pinned upstream QMD and (re)builds the project-local index.
# With QMD_EMBED_URI set, documents are also embedded through that endpoint (see README).
set -eu
cd "$(dirname "$0")"
[ -x node_modules/.bin/qmd ] || npm ci
export INDEX_PATH="$PWD/index.sqlite" QMD_CONFIG_DIR="$PWD/.qmd-config"
mkdir -p "$QMD_CONFIG_DIR"
for dir in ../corpus/bvergg_2018 ../corpus/bvergg_2018_abs ../sample_libraries/abt_einkauf_muster; do
  name=$(basename "$dir")
  [ -d "$dir" ] || { echo "missing: $dir (see corpus_builder/README.md)" >&2; exit 1; }
  ./node_modules/.bin/qmd collection show "$name" >/dev/null 2>&1 || ./node_modules/.bin/qmd collection add "$dir" --name "$name"
done
./node_modules/.bin/qmd update
if [ -n "${QMD_EMBED_URI:-}" ]; then
  python3 - "$QMD_CONFIG_DIR/index.yml" "$QMD_EMBED_URI" <<'PY'
import json, pathlib, re, sys
path, uri = pathlib.Path(sys.argv[1]), sys.argv[2]
text, n = re.subn(r"(?m)^  embed: .*$", lambda _: "  embed: " + json.dumps(uri), path.read_text())
if n != 1:
    text = re.sub(r"(?m)^models:\n", "", text).rstrip("\n") + "\nmodels:\n  embed: " + json.dumps(uri) + "\n"
path.write_text(text)
PY
  ./node_modules/.bin/qmd embed
fi
