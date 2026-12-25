#!/usr/bin/env python3
"""Local adapter: QMD's /v1/embeddings -> vLLM's /v2/embed with query/document roles.

QMD sends raw text without the "query: " / "passage: " prefixes that Nemotron needs. It always sends
documents as "title\\nbody", while `vec:` queries are single-line by grammar. The newline therefore
identifies the role (formatDocForEmbedding in QMD, dist/llm.js: check it after every QMD update), and vLLM applies the checkpoint's own prefix.

  EMBED_UPSTREAM=http://localhost:7998 python3 QMD/embed_proxy.py     # listens on 127.0.0.1:7996
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

UPSTREAM = os.environ.get("EMBED_UPSTREAM", "http://localhost:7998").rstrip("/")
PORT = int(os.environ.get("EMBED_PROXY_PORT", "7996"))


def embed(model: str, texts: list[str], role: str) -> list[list[float]]:
    body = {"model": model, "input_type": role, "embedding_types": ["float"], "truncate": "NONE",
            "inputs": [{"content": [{"type": "text", "text": t}]} for t in texts]}
    req = urllib.request.Request(f"{UPSTREAM}/v2/embed", json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)["embeddings"]["float"]


class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        if self.path != "/v1/embeddings":
            return self.reply(404, {"error": "not found"})
        try:
            req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            texts, model = req["input"], req["model"]
            vectors: list[list[float] | None] = [None] * len(texts)
            for role in ("query", "document"):
                idx = [i for i, t in enumerate(texts) if ("\n" in t) == (role == "document")]
                if idx:
                    for i, v in zip(idx, embed(model, [texts[i] for i in idx], role), strict=True):
                        vectors[i] = v
        except urllib.error.URLError as e:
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

    def log_message(self, *args) -> None:
        pass


if __name__ == "__main__":
    print(f"127.0.0.1:{PORT} -> {UPSTREAM}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
