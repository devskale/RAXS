"""Thin OpenAI-compatible client for chat completions and embeddings.

Configure via environment variables (or .env.local):
  - RAX_LLM_BASE_URL    (default: http://localhost:11434/v1)
  - RAX_LLM_API_KEY     (optional for local servers like Ollama)
  - RAX_LLM_MODEL       (default chat model)
  - RAX_LLM_JUDGE_MODEL (optional higher-quality model for evaluation)
  - RAX_EMBED_MODEL     (default embedding model)
"""
from __future__ import annotations

import logging
import os
import time
from typing import Any

import httpx

logger = logging.getLogger(__name__)

# ── Config (from env or local defaults) ─────────────────────────────

BASE_URL = os.environ.get("RAX_LLM_BASE_URL", "http://localhost:11434/v1")
API_KEY = os.environ.get("RAX_LLM_API_KEY", "")

# Default models (override via env vars or config.yaml)
DEFAULT_LLM = os.environ.get("RAX_LLM_MODEL", "gemma3:4b")
DEFAULT_LLM_QUALITY = os.environ.get("RAX_LLM_JUDGE_MODEL", DEFAULT_LLM)
DEFAULT_EMBED = os.environ.get("RAX_EMBED_MODEL", "jina/jina-embeddings-v2-base-de:latest")
DEFAULT_EMBED_TU = DEFAULT_EMBED
DEFAULT_EMBED_OLLAMA = DEFAULT_EMBED


def _client() -> httpx.Client:
    headers = {"Content-Type": "application/json"}
    if API_KEY:
        headers["Authorization"] = f"Bearer {API_KEY}"
    return httpx.Client(
        base_url=BASE_URL,
        headers=headers,
        timeout=httpx.Timeout(300.0, connect=30.0),
    )


# ── Embeddings ──────────────────────────────────────────────────────

def embed(text: str, model: str = DEFAULT_EMBED_TU) -> list[float]:
    """Generate embedding via /v1/embeddings.

    Returns list of floats (dimensions depend on model).
    """
    with _client() as client:
        t0 = time.time()
        resp = client.post("/embeddings", json={"input": [text], "model": model})
        latency_ms = int((time.time() - t0) * 1000)

        if resp.status_code != 200:
            raise RuntimeError(f"Embedding API error {resp.status_code}: {resp.text[:500]}")

        data = resp.json()
        embedding = data["data"][0]["embedding"]
        logger.info(f"embed: dims={len(embedding)} len={len(text)} {latency_ms}ms model={model}")
        return embedding


# ── Chat completions ────────────────────────────────────────────────

def chat(
    messages: list[dict[str, str]],
    model: str = DEFAULT_LLM,
    temperature: float = 0.0,
    max_tokens: int = 4096,
) -> str:
    """Chat completion via /v1/chat/completions.

    Args:
        messages: [{"role": "system"|"user"|"assistant", "content": "..."}]
        model: provider@modelid
        temperature: sampling temperature
        max_tokens: max output tokens

    Returns:
        Assistant content string.
    """
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }

    with _client() as client:
        t0 = time.time()
        resp = client.post("/chat/completions", json=payload)
        latency_ms = int((time.time() - t0) * 1000)

        if resp.status_code != 200:
            raise RuntimeError(f"Chat API error {resp.status_code}: {resp.text[:500]}")

        data = resp.json()
        content = data["choices"][0]["message"]["content"] or ""
        usage = data.get("usage", {})
        finish = data["choices"][0].get("finish_reason", "?")
        logger.info(f"chat: model={model} tokens={usage} finish={finish} {latency_ms}ms")
        return content


def chat_json(
    messages: list[dict[str, str]],
    model: str = DEFAULT_LLM,
    temperature: float = 0.0,
    max_tokens: int = 4096,
) -> Any:
    """Chat completion parsed as JSON (via json-repair)."""
    raw = chat(messages, model=model, temperature=temperature, max_tokens=max_tokens)
    if not raw or not raw.strip():
        raise ValueError("Empty response from LLM")

    # Strip markdown fences
    text = raw.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1].rsplit("```", 1)[0].strip()

    import json_repair
    return json_repair.loads(text)
