#!/usr/bin/env bash
# Runs the website and the embedding proxy as systemd user services. Run it again after every update of the code.
# Needs the corpora and indexes (QMD/setup.sh, setup_land.sh, setup_cases.sh) and ~/.config/raxs/service.env, see README.md.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
CONFIG="${XDG_CONFIG_HOME:-$HOME/.config}"
ENV_FILE="$CONFIG/raxs/service.env"
UNITS="$CONFIG/systemd/user"
[ -f "$ENV_FILE" ] || { echo "missing: $ENV_FILE (see web/README.md)" >&2; exit 1; }
[ -f "$ROOT/QMD/index.sqlite" ] || { echo "missing: QMD/index.sqlite (run QMD/setup.sh)" >&2; exit 1; }
chmod 600 "$ENV_FILE"
(cd "$ROOT/web" && uv sync --no-dev --quiet)
mkdir -p "$UNITS"
for name in raxs-embed raxs-web; do
  sed "s|__ROOT__|$ROOT|g" "$ROOT/web/service/$name.unit" > "$UNITS/$name.service"
done
systemctl --user daemon-reload
systemctl --user enable raxs-embed raxs-web
systemctl --user restart raxs-embed raxs-web

set -a; . "$ENV_FILE"; set +a
url="http://${RAXS_WEB_HOST:-127.0.0.1}:${RAXS_WEB_PORT:-8090}/api/health"
for _ in $(seq 30); do
  if curl -fsS -m 5 -K - "$url" <<< "header = \"Authorization: Bearer ${RAXS_WEB_PASSWORD:-}\""; then echo; exit 0; fi
  sleep 1
done 2>/dev/null
echo "no answer from $url: journalctl --user-unit=raxs-web" >&2
exit 1
