#!/usr/bin/env zsh
# Start the website on this computer. Needs the QMD index, the embedding proxy and the gateway (see QMD/README.md).
cd "${0:A:h}"
: "${QMD_OPENAI_BASE_URL:?set it to the gateway, see QMD/README.md}"
export QMD_EMBED_URI="${QMD_EMBED_URI:-http://localhost:7996/v1#nvidia/Nemotron-3.5-Embed-1B-BF16}"
exec uv run --no-dev python server.py
