#!/usr/bin/env python3
"""Local adapter: QMD's /v1/embeddings -> the same path of the gateway, with the prefixes and the key added.

QMD sends raw text without the "query: " / "passage: " prefixes that Nemotron needs. It always sends
documents as "title\\nbody", while `vec:` queries are single-line by grammar. The newline therefore
identifies the role (formatDocForEmbedding in QMD, dist/llm.js: check it after every QMD update).

Env: as in gateway.py, plus EMBED_UPSTREAM_MODEL if the gateway knows the model under another name than QMD_EMBED_URI.
Listens on 127.0.0.1:7996.
"""
from __future__ import annotations

import contextlib
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from gateway import embeddings
from openai import OpenAIError

UPSTREAM_MODEL = os.environ.get("EMBED_UPSTREAM_MODEL")
PORT = int(os.environ.get("EMBED_PROXY_PORT", "7996"))


class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        if self.path != "/v1/embeddings":
            return self.reply(404, {"error": "not found"})
        try:
            req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            texts, model = req["input"], req["model"]
            vectors: list[list[float] | None] = [None] * len(texts)
            for role in ("query", "passage"):
                idx = [i for i, t in enumerate(texts) if ("\n" in t) == (role == "passage")]
                if idx:
                    for i, v in zip(idx, embeddings(UPSTREAM_MODEL or model, [texts[i] for i in idx], role), strict=True):
                        vectors[i] = v
        except (OpenAIError, OSError) as e:
            print(f"upstream: {type(e).__name__} {str(e)[:300]}", file=sys.stderr, flush=True)  # QMD hides the reason
            return self.reply(502, {"error": f"upstream: {e}"})
        except (KeyError, TypeError, ValueError) as e:
            return self.reply(400, {"error": f"bad request or upstream response: {e}"})
        self.reply(200, {"object": "list", "model": model,
                         "data": [{"object": "embedding", "index": i, "embedding": v} for i, v in enumerate(vectors)]})

    def reply(self, status: int, obj: dict) -> None:
        data = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def handle(self) -> None:
        with contextlib.suppress(ConnectionError):  # QMD gave up waiting
            super().handle()

    def log_message(self, *args) -> None:
        pass


if __name__ == "__main__":
    print(f"127.0.0.1:{PORT} -> gateway", flush=True)
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
