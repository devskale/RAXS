"""Centralized configuration for RAX.

Single source of truth for all credentials, endpoints, and model settings.
Reads from config.yaml + environment variables. No hardcoded keys.

Credential resolution order (for each key):
  1. Environment variable (RAX_LLM_API_KEY, RAX_DB_PASSWORD, etc.)
  2. .env.local file (gitignored)
  3. Optional credgoo fallback (if installed)
"""

from __future__ import annotations

import os
import logging
from pathlib import Path
from typing import Any

import yaml

logger = logging.getLogger(__name__)

# Suppress credgoo's noisy "Service not found" log
logging.getLogger('credgoo').setLevel(logging.CRITICAL)

_config: dict[str, Any] | None = None
_config_path: Path | None = None

# Root dir = directory containing config.yaml (= repo root, 2 levels above rax/config.py)
ROOT_DIR = Path(__file__).resolve().parent.parent


def _load_yaml() -> dict[str, Any]:
    """Load config.yaml from repo root."""
    global _config, _config_path
    if _config is not None:
        return _config

    _config_path = ROOT_DIR / "config.yaml"
    if not _config_path.exists():
        logger.warning(f"No config.yaml at {_config_path}")
        return {}

    with open(_config_path, encoding="utf-8") as f:
        _config = yaml.safe_load(f) or {}
    return _config


def reload(path: Path | None = None) -> dict[str, Any]:
    """Force reload config from disk."""
    global _config
    _config = None
    if path:
        global _config_path
        _config_path = path
    return _load_yaml()


def get(key: str, default: Any = None) -> Any:
    """Get a dotted key from config. E.g. get('embedding.default_model')."""
    cfg = _load_yaml()
    parts = key.split(".")
    node = cfg
    for part in parts:
        if not isinstance(node, dict):
            return default
        node = node.get(part)
    return node if node is not None else default


# ---------------------------------------------------------------------------
# Credentials
# ---------------------------------------------------------------------------

_dotenv_loaded = False


def _load_dotenv() -> None:
    """Load .env.local into os.environ (once)."""
    global _dotenv_loaded
    if _dotenv_loaded:
        return
    _dotenv_loaded = True

    env_path = ROOT_DIR / ".env.local"
    if not env_path.exists():
        return
    with open(env_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" in line:
                k, _, v = line.partition("=")
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k and v and k not in os.environ:
                    os.environ[k] = v


def _resolve_credential(env_var: str, credgoo_keys: list[str] | None = None) -> str | None:
    """Resolve a credential: env var → .env.local → credgoo fallback chain."""
    _load_dotenv()

    # 1. Explicit environment variable
    val = os.environ.get(env_var)
    if val:
        return val

    # 2. credgoo fallback chain
    if credgoo_keys:
        try:
            from credgoo import get_api_key
            for key_name in credgoo_keys:
                try:
                    val = get_api_key(key_name)
                    if val:
                        return val
                except Exception:
                    continue
        except ImportError:
            pass

    return None


def get_db_connection_string() -> str:
    """Build PostgreSQL connection string from RAX_DB_* env vars."""
    _load_dotenv()

    host = os.environ.get("RAX_DB_HOST")
    port = os.environ.get("RAX_DB_PORT", "5432")
    user = os.environ.get("RAX_DB_USER", "rax")
    dbname = os.environ.get("RAX_DB_NAME", "rax")
    password = os.environ.get("RAX_DB_PASSWORD")

    # Credgoo fallback
    if not password:
        password = _resolve_credential(
            env_var="RAX_DB_PASSWORD",
            credgoo_keys=get("credentials.db.credgoo_keys", ["rax-db"]),
        )

    if not host or not password:
        raise ValueError(
            "No DB connection found. Set RAX_DB_HOST + RAX_DB_PASSWORD in .env.local"
        )

    import urllib.parse
    return (
        f"postgresql://{user}:{urllib.parse.quote_plus(password)}"
        f"@{host}:{port}/{dbname}"
    )


def get_llm_api_key(provider: str = "tu") -> str | None:
    """Get LLM API key for a provider. Returns None if unavailable."""
    env_var = f"RAX_{provider.upper()}_KEY"
    credgoo_keys = get(f"credentials.llm.{provider}.credgoo_keys", [provider])
    return _resolve_credential(env_var, credgoo_keys)


# Internal provider name → credential lookup name
_CRED_PROVIDER_MAP = {
    "tu_wien": "tu",
    "ollama": "amp1",
}


def get_embedding_api_key(provider: str | None = None) -> str | None:
    """Get embedding API key. Provider resolved from config if not given."""
    if provider is None:
        provider = get("embedding.default_provider", "tu_wien")
    cred_name = _CRED_PROVIDER_MAP.get(provider, provider)
    return get_llm_api_key(cred_name)


def get_embedding_base_url(provider: str | None = None) -> str | None:
    """Get custom base URL for embedding provider (e.g. Ollama). Returns None for standard providers."""
    if provider is None:
        provider = get("embedding.default_provider", "tu_wien")
    if provider == "ollama":
        return get("embedding.ollama.host", "http://localhost:11434")
    return None
