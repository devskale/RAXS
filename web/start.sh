#!/usr/bin/env zsh
# Start the website on this computer. Needs the QMD index, the embedding proxy and the model server (see QMD/README.md).
cd "${0:A:h}"
export QMD_OPENAI_BASE_URL="${QMD_OPENAI_BASE_URL:-http://localhost:7995/v1}"
export QMD_OPENAI_CHAT="${QMD_OPENAI_CHAT:-nvidia/Qwen4-35B-A3B-NVFP4}"
export QMD_EMBED_URI="${QMD_EMBED_URI:-http://localhost:7996/v1#nvidia/Nemotron-3.5-Embed-1B-BF16}"
exec uv run --no-dev python server.py
